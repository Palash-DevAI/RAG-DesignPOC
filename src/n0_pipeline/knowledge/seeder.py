"""Build the SQLite + FTS5 index the template retriever queries.

Two tables:

    templates      the records themselves (category filter, variant boost, priority)
    templates_fts  FTS5 over tone_keywords + vibe + best_for  ← the "R" in RAG

Defaults to an in-memory database rebuilt at process start: the dataset is tiny,
so seeding costs microseconds and there is never a stale index to debug. Pass a
path to materialise one on disk (``python -m n0_pipeline.knowledge.seeder --db kb.sqlite``).

Validation is enforced here, not at build time, so a bad record fails loudly
during seeding rather than silently degrading a live build.
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3

from n0_pipeline.knowledge.loader import load_structures, load_templates
from n0_pipeline.knowledge.schema import Template

logger = logging.getLogger("prompt_engine.knowledge")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS templates (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    categories    TEXT NOT NULL,
    variant       TEXT,
    vibe          TEXT,
    tone_keywords TEXT,
    best_for      TEXT,
    pinned        TEXT NOT NULL,
    section_order TEXT NOT NULL,
    notes         TEXT,
    priority      INTEGER NOT NULL DEFAULT 5,
    status        TEXT NOT NULL DEFAULT 'published'
);
CREATE VIRTUAL TABLE IF NOT EXISTS templates_fts
    USING fts5(id UNINDEXED, tone_keywords, vibe, best_for);
"""


def validate(templates: list[Template], structures: dict) -> list[str]:
    """Return a list of human-readable problems. Empty means clean."""
    problems: list[str] = []
    known_sections = {s.id for st in structures.values() for s in st.sections}
    required_by_sector = {k: set(st.required_ids()) for k, st in structures.items()}

    for t in templates:
        if not t.tone_keywords:
            problems.append(f"{t.id}: tone_keywords is empty (FTS would never match it)")
        for axis in ("archetype", "palette", "motion", "scene"):
            if axis not in t.pinned:
                problems.append(f"{t.id}: pinned is missing the {axis!r} key")
        # section_order may reorder and drop OPTIONAL sections, but may never
        # invent a section or drop a REQUIRED one (see spec §5.1).
        for sid in t.section_order:
            if known_sections and sid not in known_sections:
                problems.append(f"{t.id}: section_order references unknown section {sid!r}")
        for sector in t.categories:
            if sector in required_by_sector and t.section_order:
                missing = required_by_sector[sector] - set(t.section_order)
                if missing:
                    problems.append(
                        f"{t.id}: drops required section(s) {sorted(missing)} for {sector!r}"
                    )
    return problems


def seed(conn: sqlite3.Connection, templates: list[Template] | None = None) -> int:
    """Create the schema and load every published template. Returns the row count."""
    templates = load_templates() if templates is None else templates
    conn.executescript(_SCHEMA)
    conn.execute("DELETE FROM templates")
    conn.execute("DELETE FROM templates_fts")

    rows = 0
    for t in templates:
        if t.status != "published":
            continue
        conn.execute(
            "INSERT INTO templates VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                t.id, t.name, json.dumps(t.categories), t.variant, t.vibe,
                " ".join(t.tone_keywords), t.best_for, json.dumps(t.pinned),
                json.dumps(t.section_order), t.notes, t.priority, t.status,
            ),
        )
        conn.execute(
            "INSERT INTO templates_fts (id, tone_keywords, vibe, best_for) VALUES (?,?,?,?)",
            (t.id, " ".join(t.tone_keywords), t.vibe, t.best_for),
        )
        rows += 1
    conn.commit()
    return rows


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser(description="Seed the knowledge index.")
    ap.add_argument("--db", default=":memory:", help="path to write (default: in-memory)")
    ap.add_argument(
        "--embed", action="store_true",
        help="also embed every template and write the on-disk vector cache (needs an "
        "embedding API key). Re-run after editing any template's tone/vibe/best_for.",
    )
    args = ap.parse_args()

    structures = load_structures()
    templates = load_templates()
    problems = validate(templates, structures)

    print(f"structures : {len(structures)}  ({', '.join(sorted(structures)) or 'none'})")
    print(f"templates  : {len(templates)}")
    if problems:
        print("\nVALIDATION PROBLEMS")
        for p in problems:
            print(f"  ✗ {p}")
    else:
        print("validation : clean")

    conn = sqlite3.connect(args.db)
    rows = seed(conn, templates)
    print(f"seeded     : {rows} published templates → {args.db}")
    conn.close()

    if args.embed:
        import asyncio

        from n0_pipeline.knowledge.embeddings import CACHE_PATH, build_cache

        try:
            n = asyncio.run(build_cache(templates))
            print(f"embedded   : {n} templates → {CACHE_PATH.name}")
        except Exception as exc:  # noqa: BLE001 — cache is an optimisation, not a gate
            print(f"embedded   : FAILED ({exc}) — matching falls back to BM25 only")

    raise SystemExit(1 if problems else 0)


if __name__ == "__main__":
    main()
