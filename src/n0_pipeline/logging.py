"""Structured logger factory (parity with the boilerplate's logging.py)."""
from __future__ import annotations

import logging


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
