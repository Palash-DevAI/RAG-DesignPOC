"""Domain exceptions for the Prompt Engine."""

from __future__ import annotations


class EngineError(Exception):
    """Base class for engine errors mapped to JSON diagnostics."""

    error_code: str = "engine_error"
    status_code: int = 500

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class GuardrailBlockedError(EngineError):
    """Raised when guardrails refuse the prompt (injection/jailbreak)."""

    error_code = "guardrail_blocked"
    status_code = 422


class DependencyUnavailableError(EngineError):
    """A required backing dependency (e.g. database) is unreachable."""

    error_code = "dependency_unavailable"
    status_code = 503
