"""Pydantic models for the knowledge layer (structures, skill packs, templates).

Three record types, each answering exactly one question:

* ``Structure``  — WHICH sections a sector's app contains (per sector, 10 of them).
* ``SkillPack``  — HOW that family of app should look/behave (per parent, 3 of them).
* ``Template``   — WHAT arrangement/frame to use (cross-category, N of them).

Sections carry no layout and no styling on purpose: the agent invents all
composition. Fixing anatomy is what converges every page onto the same page.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

# Parent categories, mirroring clarify/sectors.py CATEGORIES.
PARENTS = ("websites", "web_apps", "ecommerce", "other")


class ContentSlot(BaseModel):
    """A named bucket of content a section needs, with cardinality."""

    min: int = Field(default=0, ge=0)
    max: int = Field(default=0, ge=0)
    fields: list[str] = Field(default_factory=list)


class Section(BaseModel):
    """A semantic slot in a page. NOT a UI component — those live in the
    boilerplate (`#/components/ui`). This describes intent + content needs only."""

    id: str
    label: str
    intent: str = Field(description="Why the section exists; drives design-for-a-goal.")
    required: bool = False
    priority: int = Field(default=5, description="Ordering hint; lower sorts earlier.")
    content: dict[str, ContentSlot] = Field(default_factory=dict)
    ask: str | None = Field(
        default=None,
        description="Clarifier question that would fill this section. Authored now, "
        "wired in v2 — the clarifier still uses SECTOR_SPECS.key_slots.",
    )
    avoid: list[str] = Field(default_factory=list)


class Page(BaseModel):
    route: str
    purpose: str


class Structure(BaseModel):
    """One per sector. Defines the SET of sections; templates may reorder but
    may never drop a required one or invent one that isn't here."""

    sector: str
    label: str
    parent: str
    pages: list[Page] = Field(default_factory=list)
    sections: list[Section] = Field(default_factory=list)

    def required_ids(self) -> list[str]:
        return [s.id for s in self.sections if s.required]


class SkillPack(BaseModel):
    """One per parent. Frontmatter carries the sampling pools; ``body`` is prose
    injected verbatim. An EMPTY pool is meaningful: web_apps declares
    ``scene_treatments: []`` so a CRM can never be handed scroll cinema."""

    parent: str
    archetypes: list[str] = Field(default_factory=list)
    motion_signatures: list[str] = Field(default_factory=list)
    scene_treatments: list[str] = Field(default_factory=list)
    body: str = ""


class Template(BaseModel):
    """Design frame only. Carries NO semantics — that's the structure's job."""

    id: str
    name: str
    categories: list[str] = Field(default_factory=lambda: ["any"])
    variant: str | None = None
    vibe: str = ""
    tone_keywords: list[str] = Field(default_factory=list)
    best_for: str = ""
    pinned: dict[str, str | None] = Field(
        default_factory=lambda: {"archetype": None, "palette": None,
                                 "motion": None, "scene": None}
    )
    section_order: list[str] = Field(default_factory=list)
    notes: str = ""
    priority: int = 5
    status: str = "published"

    def matches_category(self, sector: str) -> bool:
        return "any" in self.categories or sector in self.categories
