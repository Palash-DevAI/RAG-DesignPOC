"""Seed tier-2 labeled utterances by POSTing to a running engine.

Usage:
    python -m scripts.seed                       # uses default_utterances.json
    python -m scripts.seed path/to/items.json
    BASE_URL=http://localhost:8000 python -m scripts.seed
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import httpx

BASE_URL = os.getenv("BASE_URL", "http://localhost:8000")


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else (
        Path(__file__).resolve().parent / "default_utterances.json"
    )
    body = json.loads(path.read_text(encoding="utf-8"))
    resp = httpx.post(f"{BASE_URL}/api/v1/engine/seed", json=body, timeout=120.0)
    resp.raise_for_status()
    print(json.dumps(resp.json(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
