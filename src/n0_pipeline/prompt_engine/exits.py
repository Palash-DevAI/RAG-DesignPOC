"""Prompt-engine exit kinds (parity with the boilerplate's exits.py).

The engine resolves a prompt to one of three exits. Today these are realised by
distinct code paths (GuardrailBlockedError for BLOCK; the clarification agent for
CLARIFY; otherwise PASS to enrichment + Router). This enum documents that contract.
"""
from __future__ import annotations

from enum import Enum


class ExitKind(str, Enum):
    PASS = "pass"        # clean + complete -> build
    BLOCK = "block"      # guardrails refused
    CLARIFY = "clarify"  # need typed questions first
