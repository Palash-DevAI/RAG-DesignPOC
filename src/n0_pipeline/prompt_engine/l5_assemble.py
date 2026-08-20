"""Module 5 — Validation, Trimming & Parsing Gatekeeper.

Enforces a strict token budget across the whole active context window using
``tiktoken``. When history overflows, an automated sliding-window trimmer drops
the OLDEST turns first.

CRITICAL SAFETY RULE
--------------------
The trimmer NEVER splits an active tool-call from its corresponding tool-response.
An assistant message carrying ``tool_calls`` and every ``tool`` message answering
those ids form one atomic unit; they are dropped together or kept together.
Splitting the pair corrupts the LLM's chat state machine and crashes downstream
agents.
"""

from __future__ import annotations

import logging

import tiktoken

from n0_pipeline.config import get_settings
from n0_pipeline.contracts.engine import TokenAccounting
from n0_pipeline.contracts.message import ChatMessage, Role

logger = logging.getLogger("prompt_engine.trimmer")

# Per-message structural overhead in the chat format (role tokens, delimiters).
_PER_MESSAGE_OVERHEAD = 4


def _get_encoding(model: str) -> tiktoken.Encoding:
    try:
        return tiktoken.encoding_for_model(model)
    except KeyError:
        # gpt-4o family + most modern models use o200k_base; fall back to cl100k.
        try:
            return tiktoken.get_encoding("o200k_base")
        except Exception:  # noqa: BLE001
            return tiktoken.get_encoding("cl100k_base")


class TrimmerService:
    """tiktoken budget controller with pair-safe sliding-window trimming."""

    def __init__(self, model: str | None = None, max_context_tokens: int | None = None):
        self._settings = get_settings()
        self._model = model or self._settings.openai_chat_model
        self._enc = _get_encoding(self._model)
        total = max_context_tokens or self._settings.max_context_tokens
        self._budget = max(0, total - self._settings.response_reserve_tokens)

    # ── Counting ────────────────────────────────────────────────────────────────
    def count_text(self, text: str | None) -> int:
        if not text:
            return 0
        return len(self._enc.encode(text))

    def count_message(self, message: ChatMessage) -> int:
        tokens = _PER_MESSAGE_OVERHEAD + self.count_text(message.content)
        if message.name:
            tokens += self.count_text(message.name)
        if message.tool_calls:
            for call in message.tool_calls:
                tokens += self.count_text(call.function.get("name"))
                tokens += self.count_text(call.function.get("arguments"))
                tokens += 6  # call wrapper overhead
        return tokens

    def count_messages(self, messages: list[ChatMessage]) -> int:
        return sum(self.count_message(m) for m in messages)

    # ── Pair-safe grouping ──────────────────────────────────────────────────────
    @staticmethod
    def _group_atomic_units(messages: list[ChatMessage]) -> list[list[ChatMessage]]:
        """Partition messages into atomic units that must stay together.

        An assistant message with ``tool_calls`` binds to the immediately
        following ``tool`` messages answering its call ids. All other messages
        are their own single-element unit.
        """
        units: list[list[ChatMessage]] = []
        i = 0
        n = len(messages)
        while i < n:
            msg = messages[i]
            if msg.role is Role.ASSISTANT and msg.tool_calls:
                expected = {c.id for c in msg.tool_calls}
                unit = [msg]
                j = i + 1
                while j < n and messages[j].role is Role.TOOL and (
                    messages[j].tool_call_id in expected or expected
                ):
                    unit.append(messages[j])
                    expected.discard(messages[j].tool_call_id)
                    j += 1
                    if not expected:
                        break
                units.append(unit)
                i = j
            else:
                units.append([msg])
                i += 1
        return units

    # ── Sliding-window trim ───────────────────────────────────────────────────────
    def trim_history(
        self, history: list[ChatMessage], reserved_tokens: int
    ) -> tuple[list[ChatMessage], int]:
        """Drop oldest atomic units until history fits the remaining budget.

        Returns ``(kept_history, units_dropped_message_count)``.
        """
        available = self._budget - reserved_tokens
        if available <= 0:
            return [], len(history)

        units = self._group_atomic_units(history)
        unit_costs = [self.count_messages(u) for u in units]

        # Keep newest-first until the budget is exhausted, then restore order.
        kept_rev: list[list[ChatMessage]] = []
        running = 0
        for unit, cost in zip(reversed(units), reversed(unit_costs)):
            if running + cost <= available:
                kept_rev.append(unit)
                running += cost
            else:
                # Stop at the first unit that doesn't fit — preserves contiguity
                # of the most recent conversation and never orphans a tool pair.
                break

        kept_units = list(reversed(kept_rev))
        kept_messages = [m for unit in kept_units for m in unit]
        dropped = len(history) - len(kept_messages)
        if dropped:
            logger.info("Trimmed %d message(s) to fit token budget.", dropped)
        return kept_messages, dropped

    # ── Orchestration ───────────────────────────────────────────────────────────
    def build_and_validate(
        self,
        system_prompt: str,
        context_map: str,
        history: list[ChatMessage],
        user_message: ChatMessage,
    ) -> tuple[list[ChatMessage], TokenAccounting]:
        """Assemble the final message list within budget; report accounting.

        System prompt, context map, and the current user turn are fixed costs;
        only history is trimmed.
        """
        system_tokens = self.count_text(system_prompt) + _PER_MESSAGE_OVERHEAD
        context_tokens = self.count_text(context_map) + _PER_MESSAGE_OVERHEAD
        user_tokens = self.count_message(user_message)

        fixed = system_tokens + context_tokens + user_tokens
        kept_history, dropped = self.trim_history(history, reserved_tokens=fixed)
        history_tokens = self.count_messages(kept_history)

        # Compose final message array: system (+context) → history → user.
        system_content = system_prompt
        if context_map.strip():
            system_content = (
                f"{system_prompt}\n\n## Codebase Context (symbol map)\n{context_map}"
            )
        messages: list[ChatMessage] = [
            ChatMessage(role=Role.SYSTEM, content=system_content),
            *kept_history,
            user_message,
        ]

        total = system_tokens + context_tokens + history_tokens + user_tokens
        accounting = TokenAccounting(
            system_tokens=system_tokens,
            context_tokens=context_tokens,
            history_tokens=history_tokens,
            user_tokens=user_tokens,
            total_tokens=total,
            budget=self._budget,
            within_budget=total <= self._budget,
            messages_trimmed=dropped,
        )
        return messages, accounting
