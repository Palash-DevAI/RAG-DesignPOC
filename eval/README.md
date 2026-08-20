# Agent accuracy harness (`eval/`)

Measures how accurately the Prompt Engine understands a prompt. Produces concrete
numbers (for stakeholders) by running a **labeled dataset** through the real engine
and scoring with scikit-learn + an LLM judge.

## Run

```bash
pip install -r requirements.txt                   # adds scikit-learn
python -m scripts.seed                            # seed tier-2 vectors (recommended)
PYTHONPATH=src python -m eval.run_eval            # full run (includes LLM question-judge)
PYTHONPATH=src python -m eval.run_eval --no-judge # skip the question-quality scorer
```

(`PYTHONPATH=src` puts the `n0_pipeline` package on the path under the src/ layout.)

Needs the engine environment (DB reachable + `OPENAI_API_KEY`, and `GEMINI_API_KEY`
for embeddings). Writes `eval/report.md` and prints the summary.

## What it measures

| Metric group | What | How |
|---|---|---|
| **Intent classification** | Is the prompt routed to the right intent (BUILD/MODIFY/…)? | `accuracy`, per-class `precision/recall/F1`, macro & weighted F1, confusion matrix |
| **Clarification gate** | Does it correctly decide to *ask* vs *build* (BUILD cases)? | binary `precision/recall/F1`, `accuracy`, **Cohen's kappa** |
| **Question quality** | Are the asked questions sharp & on-point? | LLM-as-judge 0-1 rubric → **mean score** + **% passing (≥0.60)** |

## Formulas

- **Precision** = TP / (TP + FP) — of what we flagged, how much was right.
- **Recall** = TP / (TP + FN) — of what we should have caught, how much we did.
- **F1** = 2 · P · R / (P + R) — harmonic mean (balances the two).
- **Macro-F1** = mean of per-class F1 (treats every intent equally, good for imbalance).
- **Accuracy** = correct / total.
- **Cohen's kappa** = agreement corrected for chance (1 = perfect, 0 = chance-level).

## Dataset — `dataset.jsonl`

One JSON object per line:

```json
{"id": "b02", "prompt": "...", "has_existing_app": false,
 "expected_intent": "BUILD", "expected_should_ask": true, "lang": "en", "note": "..."}
```

`expected_should_ask` is `null` for non-BUILD intents (the gate only runs for BUILD).
**Grow this file** with real prompts you hit — the metrics get more meaningful as the
set grows and reflects your traffic.
