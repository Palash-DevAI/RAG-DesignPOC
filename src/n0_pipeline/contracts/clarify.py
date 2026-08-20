"""Schemas for the clarification agent (typed follow-up questions).

The agent emits 3-4 questions of mixed types — single-select, multi-select, and
one fixed open-text "anything else" — which the frontend renders for selection.
The user's selections come back as ``ClarificationAnswer`` items and are folded
into an enriched build prompt.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class QuestionType(str, Enum):
    SINGLE_SELECT = "single_select"   # pick one (MCQ)
    MULTI_SELECT = "multi_select"     # pick many (checkboxes)
    COLOR_PALETTE = "color_palette"   # pick one named palette (swatch cards)
    OPEN_TEXT = "open_text"           # free text (brand name, the fixed "anything else")


class QuestionTopic(str, Enum):
    """What the question is about — lets the UI group/label and the agent balance."""

    FUNCTIONAL = "functional"   # features / what it should do
    SCOPE = "scope"             # pages / sections / size
    DESIGN = "design"           # style, color palette, tone
    CONTENT = "content"         # copy, products, real details
    AUDIENCE = "audience"       # who it's for
    OTHER = "other"


class QuestionOption(BaseModel):
    id: str = Field(description="Stable option id, e.g. 'q1_opt2'.")
    label: str = Field(description="Human-readable choice text.")
    colors: list[str] = Field(
        default_factory=list,
        description="Hex swatches for a color_palette option, e.g. ['#0A0A0A', '#FFFFFF']. "
        "Empty for non-palette options.",
    )


class ClarificationQuestion(BaseModel):
    id: str = Field(description="Stable question id, e.g. 'q1'.")
    type: QuestionType
    topic: QuestionTopic = QuestionTopic.OTHER
    question: str
    options: list[QuestionOption] = Field(
        default_factory=list,
        description="Choices for single/multi-select; empty for open_text.",
    )
    allow_custom: bool = Field(
        default=False,
        description="If true, the UI offers an 'Other' free-text entry alongside options.",
    )
    required: bool = Field(default=False)


class ClarificationPayload(BaseModel):
    """Returned to the frontend when the agent decides to ask."""

    thread_id: str = Field(
        description="LangGraph checkpoint thread; echo it back to /clarify/resume."
    )
    sector: str = Field(description="Detected sector, e.g. 'portfolio', 'ecommerce_india'.")
    questions: list[ClarificationQuestion]


class ClarificationAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: str
    type: QuestionType
    selected_option_ids: list[str] = Field(
        default_factory=list, description="Chosen option ids for select-type questions."
    )
    text: str | None = Field(
        default=None, description="Free text for open_text or a custom 'Other' entry."
    )
