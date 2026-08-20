"""Accuracy-measurement harness — run:  python -m eval.run_eval [--no-judge]

Runs every labeled case through the REAL engine in-process (full heuristic →
pgvector → tier-3 cascade), then the clarification gate, and reports:

  • Intent classification: accuracy, per-class precision/recall/F1, macro/weighted
    avg, confusion matrix.
  • Clarification gate (ask / don't-ask): accuracy, precision/recall/F1, Cohen's kappa.
  • Question quality (LLM-as-judge, 0-1): mean score + % passing.

Formulas:  precision = TP/(TP+FP) · recall = TP/(TP+FN) · F1 = 2·P·R/(P+R)
           macro-F1 = mean(per-class F1) · accuracy = correct/total.

Requires the engine env (DB reachable + API keys). Seed tier-2 first
(`python -m scripts.seed`) for the full cascade; otherwise tier-3 carries more load.
Writes eval/report.md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path

from sklearn.metrics import (
    accuracy_score,
    classification_report,
    cohen_kappa_score,
    confusion_matrix,
    precision_recall_fscore_support,
)

from n0_pipeline.prompt_engine.clarify import nodes
from n0_pipeline.infra.db import AsyncSessionLocal, dispose_db, init_db
from n0_pipeline.contracts.engine import EngineRequest, Intent
from n0_pipeline.prompt_engine.engine import PromptEnginePipeline
from eval.judge import judge_questions

_DATASET = Path(__file__).resolve().parent / "dataset.jsonl"
_REPORT = Path(__file__).resolve().parent / "report.md"
_INTENT_LABELS = [i.value for i in Intent]


def _load_cases() -> list[dict]:
    with _DATASET.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


async def _run_case(pipeline: PromptEnginePipeline, session, case: dict, judge: bool) -> dict:
    req = EngineRequest(
        user_input=case["prompt"],
        has_existing_app=bool(case.get("has_existing_app", False)),
    )
    t = time.perf_counter()
    pred_intent, signals, pred_ask, q_scores = "ERROR", {}, None, []
    try:
        resp = await pipeline.run(req, session, request_id=case["id"], started_at=t, now=t)
        pred_intent = resp.classification.intent.value if resp.classification else "UNKNOWN"
        signals = resp.design_signals.model_dump(mode="json") if resp.design_signals else {}
    except Exception as exc:  # noqa: BLE001 — record, don't abort the run
        print(f"  ! {case['id']} pipeline error: {exc}")

    gate_business, gate_concrete, gate_required = None, None, []
    if pred_intent == Intent.BUILD.value:
        analysis = await nodes.analyze({"prompt": case["prompt"], "design_signals": signals})
        pred_ask = bool(analysis["should_ask"])
        # Capture the deciding factors so gate misses are explainable in the report.
        gate_business = signals.get("business_type")
        gate_concrete = nodes._concrete_count(signals)
        gate_required = analysis.get("required_missing") or []
        if judge and pred_ask:
            plan = await nodes.plan_questions({**analysis, "prompt": case["prompt"],
                                               "design_signals": signals})
            q_scores = await judge_questions(case["prompt"], plan.get("questions", []))

    return {**case, "pred_intent": pred_intent, "pred_ask": pred_ask, "q_scores": q_scores,
            "gate_business": gate_business, "gate_concrete": gate_concrete,
            "gate_required": gate_required}


def _fmt_section(title: str) -> str:
    return f"\n## {title}\n"


def _report(rows: list[dict]) -> str:
    out: list[str] = ["# Prompt Engine — Agent Accuracy Report\n",
                      f"Cases: {len(rows)}\n"]

    # ── Intent classification ───────────────────────────────────────────────────
    y_true = [r["expected_intent"] for r in rows]
    y_pred = [r["pred_intent"] for r in rows]
    intent_acc = accuracy_score(y_true, y_pred)
    rep = classification_report(
        y_true, y_pred, labels=_INTENT_LABELS, zero_division=0, output_dict=True
    )
    out.append(_fmt_section("Intent classification"))
    out.append(f"- **Accuracy:** {intent_acc:.3f}")
    out.append(f"- **Macro-F1:** {rep['macro avg']['f1-score']:.3f}  ·  "
               f"**Weighted-F1:** {rep['weighted avg']['f1-score']:.3f}\n")
    out.append("| intent | precision | recall | f1 | support |")
    out.append("|---|---|---|---|---|")
    for label in _INTENT_LABELS:
        s = rep.get(label)
        if s and s["support"]:
            out.append(f"| {label} | {s['precision']:.2f} | {s['recall']:.2f} | "
                       f"{s['f1-score']:.2f} | {int(s['support'])} |")
    present = [l for l in _INTENT_LABELS if rep.get(l, {}).get("support")]
    cm = confusion_matrix(y_true, y_pred, labels=present)
    out.append("\nConfusion matrix (rows = expected, cols = predicted):\n")
    out.append("| | " + " | ".join(present) + " |")
    out.append("|" + "---|" * (len(present) + 1))
    for label, row in zip(present, cm):
        out.append(f"| **{label}** | " + " | ".join(str(v) for v in row) + " |")

    # ── Clarification gate ──────────────────────────────────────────────────────
    gate_rows = [r for r in rows
                 if r["expected_intent"] == Intent.BUILD.value
                 and r.get("expected_should_ask") is not None
                 and r.get("pred_ask") is not None]
    out.append(_fmt_section("Clarification gate (ask / don't-ask)"))
    if gate_rows:
        gt = [bool(r["expected_should_ask"]) for r in gate_rows]
        gp = [bool(r["pred_ask"]) for r in gate_rows]
        p, rc, f1, _ = precision_recall_fscore_support(
            gt, gp, average="binary", pos_label=True, zero_division=0
        )
        out.append(f"- BUILD cases scored: {len(gate_rows)}")
        out.append(f"- **Accuracy:** {accuracy_score(gt, gp):.3f}")
        out.append(f"- **Precision:** {p:.3f}  ·  **Recall:** {rc:.3f}  ·  **F1:** {f1:.3f}")
        try:
            out.append(f"- **Cohen's kappa:** {cohen_kappa_score(gt, gp):.3f}")
        except Exception:  # noqa: BLE001 — kappa undefined if one class absent
            out.append("- Cohen's kappa: n/a (single class)")
    else:
        out.append("_No scorable BUILD/gate cases._")

        # Gate misses — show WHY each wrong decision happened (for tuning).
        gate_misses = [r for r in gate_rows
                       if bool(r["pred_ask"]) != bool(r["expected_should_ask"])]
        if gate_misses:
            out.append("\n**Gate misses (why):**\n")
            out.append("| id | expected | got | business_type | concrete | required_missing |")
            out.append("|---|---|---|---|---|---|")
            for r in gate_misses:
                exp = "ask" if r["expected_should_ask"] else "build"
                got = "ask" if r["pred_ask"] else "build"
                req = "; ".join(r.get("gate_required") or []) or "—"
                out.append(f"| `{r['id']}` | {exp} | {got} | {r.get('gate_business')} | "
                           f"{r.get('gate_concrete')} | {req} |")

    # ── Question quality (LLM-judge) ────────────────────────────────────────────
    scores = [s for r in rows for s in r.get("q_scores", [])]
    if scores:
        mean_q = sum(scores) / len(scores)
        passing = sum(1 for s in scores if s >= 0.6) / len(scores)
        out.append(_fmt_section("Question quality (LLM-as-judge, 0-1)"))
        out.append(f"- Questions judged: {len(scores)}")
        out.append(f"- **Mean quality:** {mean_q:.3f}")
        out.append(f"- **% passing (≥0.60):** {passing * 100:.0f}%")

    # ── Misclassifications ──────────────────────────────────────────────────────
    misses = [r for r in rows if r["expected_intent"] != r["pred_intent"]]
    if misses:
        out.append(_fmt_section("Intent misses"))
        for r in misses:
            out.append(f"- `{r['id']}` expected **{r['expected_intent']}** got "
                       f"**{r['pred_intent']}** — {r['prompt'][:60]}")

    return "\n".join(out) + "\n"


async def main(judge: bool) -> None:
    await init_db()
    pipeline = PromptEnginePipeline()
    cases = _load_cases()
    print(f"Evaluating {len(cases)} cases (judge={'on' if judge else 'off'})…")
    rows: list[dict] = []
    async with AsyncSessionLocal() as session:
        for c in cases:
            rows.append(await _run_case(pipeline, session, c, judge))
            print(f"  · {c['id']:>4}  {c['expected_intent']:<8} → {rows[-1]['pred_intent']}")
    await dispose_db()

    report = _report(rows)
    _REPORT.write_text(report, encoding="utf-8")
    print("\n" + report)
    print(f"Report written to {_REPORT}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-judge", action="store_true", help="skip the LLM question-quality scorer")
    args = ap.parse_args()
    asyncio.run(main(judge=not args.no_judge))
