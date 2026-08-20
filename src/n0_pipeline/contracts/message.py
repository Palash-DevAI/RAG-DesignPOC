"""Unified message structures: ChatMessage, chat History, and file attachments.

These mirror the OpenAI chat-completions message shape so the hydrated payload
can be handed to the downstream Router without re-mapping. The trimmer relies on
``tool_calls`` / ``tool_call_id`` to keep tool-call ⇄ tool-response pairs intact.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Role(str, Enum):
    """Chat roles, aligned with the OpenAI chat protocol."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class ToolCall(BaseModel):
    """A single tool/function call emitted by the assistant."""

    model_config = ConfigDict(extra="allow")

    id: str = Field(..., min_length=1)
    type: str = Field(default="function")
    function: dict = Field(default_factory=dict)


class ChatMessage(BaseModel):
    """One turn in the conversation.

    Invariants enforced here so downstream trimming can trust the shape:
      * ``tool`` messages MUST carry a ``tool_call_id``.
      * ``assistant`` messages MAY carry ``tool_calls``.
    """

    model_config = ConfigDict(extra="forbid")

    role: Role
    content: str | None = Field(default=None)
    name: str | None = Field(default=None)
    tool_calls: list[ToolCall] | None = Field(default=None)
    tool_call_id: str | None = Field(default=None)

    @model_validator(mode="after")
    def _validate_structural_integrity(self) -> "ChatMessage":
        if self.role is Role.TOOL and not self.tool_call_id:
            raise ValueError("A 'tool' message must include a 'tool_call_id'.")
        if self.tool_calls and self.role is not Role.ASSISTANT:
            raise ValueError("'tool_calls' may only appear on an 'assistant' message.")
        if self.content is None and not self.tool_calls:
            raise ValueError("A message must have 'content' or 'tool_calls'.")
        return self


class FileAttachment(BaseModel):
    """A workspace file supplied for AST-driven context enrichment."""

    model_config = ConfigDict(extra="forbid")

    path: str = Field(..., min_length=1, description="Repo-relative path.")
    content: str = Field(..., description="Raw file contents.")
    language: str | None = Field(
        default=None,
        description="Optional language hint (python|javascript|typescript|tsx|...). "
        "Inferred from the extension when omitted.",
    )
