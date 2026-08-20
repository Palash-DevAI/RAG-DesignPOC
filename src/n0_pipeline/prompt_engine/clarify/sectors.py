"""Sector knowledge the clarification agent draws from.

The platform builds anything, but most users land in a handful of sectors. For
those we pre-define the *high-value slots* worth probing, so the agent's 3-4
questions stay on-point instead of generic. The agent maps the prompt to one of
these keys (or ``other``) and asks about whichever key slots are still missing.
"""

from __future__ import annotations


class SectorSpec:
    __slots__ = ("key", "label", "key_slots", "hint")

    def __init__(self, key: str, label: str, key_slots: list[str], hint: str) -> None:
        self.key = key
        self.label = label
        self.key_slots = key_slots
        self.hint = hint


# Ordered roughly by how often we expect them. ``other`` is the catch-all.
SECTOR_SPECS: dict[str, SectorSpec] = {
    # ── Websites ───────────────────────────────────────────────────────────────
    "landing_page": SectorSpec(
        "landing_page", "Landing page",
        ["what the product/service is", "primary goal/CTA (signup, waitlist, buy, contact)",
         "target audience", "visual tone/style"],
        "Marketing page for a single product/offer; CTA is the point.",
    ),
    "startup_homepage": SectorSpec(
        "startup_homepage", "Startup homepage",
        ["what the startup does", "who it's for", "key sections (features, pricing, FAQ)",
         "tone (bold vs minimal vs professional)"],
        "Company homepage; needs a clear value prop + credibility.",
    ),
    "portfolio": SectorSpec(
        "portfolio", "Portfolio",
        ["profession/field", "what to showcase (projects, work, case studies)",
         "contact method", "visual tone"],
        "Showcase of someone's work; selected-work section is central.",
    ),
    "personal_brand": SectorSpec(
        "personal_brand", "Personal brand",
        ["who the person is / niche", "goal (audience, leads, hiring)",
         "links (social, booking, newsletter)", "tone"],
        "About a person; identity + a single clear next step.",
    ),
    "blog_content_hub": SectorSpec(
        "blog_content_hub", "Blog / newsletter / content hub",
        ["topic/niche", "subscribe or monetization", "layout (feed vs magazine)", "tone"],
        "Content-first; reading + subscribe flow matter most.",
    ),
    # ── Business ops ─────────────────────────────────────────────────────────────
    "internal_admin_crud": SectorSpec(
        "internal_admin_crud", "Internal admin / CRUD",
        ["main entity/records managed", "key actions (create, edit, delete, export)",
         "list vs detail views", "roles/auth needs"],
        "Internal tool over some records; clarity + actions over polish.",
    ),
    "crm": SectorSpec(
        "crm", "CRM",
        ["who/what is tracked (leads, customers, deals)", "pipeline stages",
         "key fields per record", "main actions (add, move stage, notes)"],
        "Relationship/pipeline tracker; stages + records are the core.",
    ),
    "booking_scheduling": SectorSpec(
        "booking_scheduling", "Booking / scheduling",
        ["what is booked (appointments, tables, classes, rooms)",
         "availability model (slots, hours, capacity)", "who books (staff vs public)",
         "confirmation/notification need"],
        "Reserve a time/resource; availability + confirmation are key.",
    ),
    # ── E-commerce (India) ───────────────────────────────────────────────────────
    "ecommerce_india": SectorSpec(
        "ecommerce_india", "E-commerce storefront (India)",
        ["product type / category", "catalog size (single product vs many)",
         "payment preference (UPI, cards, COD)", "brand tone", "currency is INR (₹)"],
        "Storefront for the India market; use ₹, UPI/COD are common.",
    ),
    # ── Catch-all ────────────────────────────────────────────────────────────────
    "other": SectorSpec(
        "other", "Other / general",
        ["what is being built", "who it's for", "the single most important feature",
         "visual tone"],
        "Anything outside the prepared sectors; probe purpose + audience + tone.",
    ),
}


def sector_catalog() -> str:
    """Compact catalog string for the agent prompt (key — slots)."""
    lines = []
    for spec in SECTOR_SPECS.values():
        lines.append(f"- {spec.key} ({spec.label}): {', '.join(spec.key_slots)}")
    return "\n".join(lines)


def get_spec(key: str | None) -> SectorSpec:
    return SECTOR_SPECS.get(key or "other", SECTOR_SPECS["other"])


# ── Categories (3) → subcategories (the sectors above) ──────────────────────────
# A two-level taxonomy: every build maps to a category and a subcategory. The
# required-slot schema is defined per subcategory; the category is for grouping +
# logging. ``other`` is the catch-all and belongs to no fixed category.
CATEGORIES: dict[str, list[str]] = {
    "websites": [
        "landing_page", "startup_homepage", "portfolio", "personal_brand",
        "blog_content_hub",
    ],
    "web_apps": ["internal_admin_crud", "crm", "booking_scheduling"],
    "ecommerce": ["ecommerce_india"],
}
_SECTOR_TO_CATEGORY: dict[str, str] = {
    sector: cat for cat, sectors in CATEGORIES.items() for sector in sectors
}


def category_of(sector: str | None) -> str:
    """Top-level category for a sector ('other' for the catch-all)."""
    return _SECTOR_TO_CATEGORY.get(sector or "other", "other")


# ── Color palettes (swatches supplied by code, not the LLM) ─────────────────────
# Named palettes → [background, text, accent(, extra)] hex. The agent decides
# WHETHER to ask color direction; code supplies on-brand swatches per sector/vibe.
PALETTE_LIBRARY: dict[str, list[str]] = {
    "Black & white": ["#0A0A0A", "#FFFFFF", "#D4D4D4"],
    "Warm neutrals": ["#F5EFE6", "#7A5C44", "#C9A88A"],
    "Cool blues": ["#0B1B3F", "#E5EEFF", "#2563EB"],
    "Earthy terracotta": ["#FBF3EC", "#7A3B22", "#C8551E"],
    "Dark & gold": ["#111111", "#F5E9C8", "#C9A24A"],
    "Soft pastel": ["#FFF5F7", "#3D405B", "#A2D2FF"],
    "Fresh & organic": ["#EEF3E2", "#1E3A24", "#6BA368"],
    "Bold & modern": ["#FFFFFF", "#111111", "#E63946"],
    "Purple accent": ["#FFFFFF", "#1A1330", "#6D5EFC"],
}

# Which palettes to surface per sector (ordered; first ~6 shown).
_SECTOR_PALETTES: dict[str, list[str]] = {
    "ecommerce_india": ["Black & white", "Warm neutrals", "Dark & gold", "Bold & modern", "Earthy terracotta", "Purple accent"],
    "landing_page": ["Cool blues", "Bold & modern", "Purple accent", "Black & white", "Fresh & organic"],
    "startup_homepage": ["Cool blues", "Bold & modern", "Purple accent", "Black & white", "Dark & gold"],
    "portfolio": ["Black & white", "Warm neutrals", "Cool blues", "Soft pastel", "Bold & modern"],
    "personal_brand": ["Black & white", "Warm neutrals", "Purple accent", "Soft pastel", "Bold & modern"],
    "blog_content_hub": ["Warm neutrals", "Black & white", "Soft pastel", "Cool blues"],
    "internal_admin_crud": ["Cool blues", "Black & white", "Purple accent", "Fresh & organic"],
    "crm": ["Cool blues", "Black & white", "Purple accent", "Fresh & organic"],
    "booking_scheduling": ["Cool blues", "Fresh & organic", "Warm neutrals", "Purple accent"],
    "other": ["Black & white", "Warm neutrals", "Cool blues", "Bold & modern", "Soft pastel", "Dark & gold"],
}


def palettes_for(sector: str | None) -> list[dict]:
    """Return [{label, colors}] palette options for a sector (code-supplied swatches)."""
    names = _SECTOR_PALETTES.get(sector or "other", _SECTOR_PALETTES["other"])
    return [{"label": n, "colors": PALETTE_LIBRARY[n]} for n in names if n in PALETTE_LIBRARY]


# ── Required slots (slot-filling: the ~3 must-haves to build a personalized result) ─
# A slot counts as SATISFIED if the prompt answers it EXPLICITLY or by reasonable
# IMPLICATION (e.g. "product grid" + category cards ⇒ multi-product store). The agent
# asks only for required slots that are genuinely unanswered — never for optional ones,
# and never when the user said "just build it". Length of the prompt is irrelevant.
_SECTOR_REQUIRED: dict[str, list[str]] = {
    "ecommerce_india": [
        "what is sold (product type / category)",
        "catalog scope (single product vs a multi-category store)",
        "core storefront flow (browse → cart → checkout)",
    ],
    "landing_page": [
        "what the product or offer is",
        "primary goal / CTA (signup, waitlist, buy, contact)",
        "the core sections / proof to include",
    ],
    "startup_homepage": [
        "what the startup does",
        "who it is for",
        "key sections (features, pricing, how-it-works, FAQ)",
    ],
    "portfolio": [
        "the person's field / profession",
        "what work to showcase (projects, case studies, photos)",
        "how people should get in touch",
    ],
    "personal_brand": [
        "who the person is / their niche",
        "the single goal (grow audience, get leads, get hired)",
        "what to highlight (about, work, newsletter, links)",
    ],
    "blog_content_hub": [
        "the content topic / niche",
        "the main reader action (subscribe, browse, become a member)",
        "the layout feel (feed, magazine, featured + list)",
    ],
    "internal_admin_crud": [
        "what records / entity it manages",
        "the key actions (create, edit, delete, export)",
        "the primary view (table, list + detail, kanban)",
    ],
    "crm": [
        "what is tracked (leads / customers / deals)",
        "the pipeline stages",
        "the key fields per record",
    ],
    "booking_scheduling": [
        "what gets booked (appointments, tables, classes, rooms)",
        "the availability model (slots, hours, capacity)",
        "who books (staff vs public)",
    ],
    "other": [
        "the core thing being built",
        "who it is for",
        "the single most important feature",
    ],
}

# Optional slots — nice-to-have. These NEVER block a build; if absent the build
# picks sensible defaults. (Kept short; the agent should not probe these.)
_SECTOR_OPTIONAL: dict[str, list[str]] = {
    "ecommerce_india": ["payment methods (UPI / cards / COD)", "audience", "brand name", "colour / tone"],
    "landing_page": ["audience", "brand name", "colour / tone"],
    "startup_homepage": ["audience", "brand name", "colour / tone"],
    "portfolio": ["audience", "name", "colour / tone"],
    "personal_brand": ["name", "colour / tone"],
    "blog_content_hub": ["name", "colour / tone"],
    "internal_admin_crud": ["roles / auth", "colour / tone"],
    "crm": ["roles / auth", "colour / tone"],
    "booking_scheduling": ["confirmation / notifications", "colour / tone"],
    "other": ["audience", "colour / tone"],
}


def required_slots_for(sector: str | None) -> list[str]:
    """The ~3 must-have slots for a sector (empty-safe; defaults to 'other')."""
    return _SECTOR_REQUIRED.get(sector or "other", _SECTOR_REQUIRED["other"])


def optional_slots_for(sector: str | None) -> list[str]:
    """Nice-to-have slots that never block a build (empty-safe)."""
    return _SECTOR_OPTIONAL.get(sector or "other", _SECTOR_OPTIONAL["other"])


# ── Candidate question dimensions (the agent picks a balanced subset) ────────────
# group: "usecase" (business/function/content) vs "design" (look & feel). The plan
# step must cover BOTH. Each dimension suggests a question type.
_DESIGN_DIMS = [
    "vibe / overall style (single_select)",
    "color direction (color_palette)",
]
_COMMON_USECASE_DIMS = [
    "target audience (single_select)",
    "sections to include (multi_select)",
    "brand / name (open_text, optional)",
]
_SECTOR_USECASE_DIMS: dict[str, list[str]] = {
    "ecommerce_india": [
        "product type / category (single_select)",
        "catalog: single product vs many (single_select)",
        "payment preference — UPI / cards / COD (multi_select)",
    ],
    "portfolio": ["what to showcase — projects / photography / writing (multi_select)"],
    "personal_brand": ["primary goal — audience / leads / hiring (single_select)"],
    "blog_content_hub": ["content niche (single_select)", "monetization — subscribe / ads / none (single_select)"],
    "internal_admin_crud": ["main records managed (open_text)", "key actions — create/edit/delete/export (multi_select)"],
    "crm": ["what is tracked — leads / customers / deals (single_select)", "pipeline stages (open_text)"],
    "booking_scheduling": ["what is booked (single_select)", "who books — staff / public (single_select)"],
    "landing_page": ["primary goal / CTA (single_select)"],
    "startup_homepage": ["key sections — features / pricing / FAQ (multi_select)"],
}


def dimensions_for(sector: str | None) -> str:
    """Candidate dimensions menu (design + use-case) for the plan prompt."""
    key = sector or "other"
    usecase = _SECTOR_USECASE_DIMS.get(key, []) + _COMMON_USECASE_DIMS
    lines = ["USE-CASE dimensions:"]
    lines += [f"  - {d}" for d in usecase]
    lines += ["DESIGN dimensions:"]
    lines += [f"  - {d}" for d in _DESIGN_DIMS]
    return "\n".join(lines)


# ── Few-shot exemplars: one excellent question set per sector ────────────────────
# Teaches the planner what GOOD looks like — concrete, domain-specific options, no
# generic filler. The model adapts these to the actual prompt (and skips anything
# already known). Options shown are illustrative, not fixed.
_SECTOR_EXEMPLARS: dict[str, str] = {
    "ecommerce_india": (
        "- single_select 'What do you sell?' → [Sarees, Jewellery, Home décor, Snacks & food, Apparel]\n"
        "- multi_select 'Storefront must-haves?' → [Product grid, Product detail page, Cart & checkout, COD option, Size guide]\n"
        "- single_select 'Payment options?' → [UPI, Cards, COD, All of these]\n"
        "- color_palette (color direction)"
    ),
    "portfolio": (
        "- single_select 'Your field?' → [Photography, UI/UX design, Writing, Development, Illustration]\n"
        "- multi_select 'What should we feature?' → [Selected projects, Case studies, Resume/CV, Client logos, Testimonials]\n"
        "- single_select 'How should people reach you?' → [Contact form, Email button, Calendly link, Social links]\n"
        "- color_palette (color direction)"
    ),
    "personal_brand": (
        "- single_select 'Main goal of the site?' → [Grow an audience, Get clients/leads, Get hired, Sell a product]\n"
        "- multi_select 'What to highlight?' → [About/story, Work, Newsletter signup, Social links, Booking]\n"
        "- color_palette (color direction)"
    ),
    "landing_page": (
        "- single_select 'Primary goal of this page?' → [Collect signups, Book demos, Drive purchases, Newsletter subscribers]\n"
        "- multi_select 'Sections that convince visitors?' → [Hero + CTA, Features, Social proof, Pricing, FAQ]\n"
        "- color_palette (color direction)"
    ),
    "startup_homepage": (
        "- single_select 'Where is the product?' → [Pre-launch / waitlist, Early access, Live]\n"
        "- multi_select 'Key sections?' → [Value-prop hero, Features, How it works, Pricing, Testimonials, FAQ]\n"
        "- color_palette (color direction)"
    ),
    "blog_content_hub": (
        "- single_select 'Content niche?' → [Tech, Lifestyle, Finance, Travel, Food]\n"
        "- single_select 'Main reader action?' → [Subscribe to newsletter, Browse archive, Become a member]\n"
        "- single_select 'Layout feel?' → [Magazine grid, Simple feed, Featured + list]\n"
        "- color_palette (color direction)"
    ),
    "internal_admin_crud": (
        "- open_text 'What records does this manage?' (e.g. orders, employees, inventory)\n"
        "- multi_select 'Key actions?' → [Create, Edit, Delete, Bulk export, Search & filter]\n"
        "- single_select 'Primary view?' → [Table list, List + detail, Kanban board]"
    ),
    "crm": (
        "- single_select 'What do you track?' → [Leads, Customers, Deals, Support tickets]\n"
        "- open_text 'Your pipeline stages?' (e.g. New → Contacted → Won)\n"
        "- multi_select 'Fields per record?' → [Name, Company, Email/phone, Value, Owner, Notes]"
    ),
    "booking_scheduling": (
        "- single_select 'What gets booked?' → [Appointments, Tables, Classes, Rooms, Equipment]\n"
        "- single_select 'Availability model?' → [Fixed slots, Working hours, Limited capacity]\n"
        "- single_select 'Who books?' → [Public / customers, Staff only]"
    ),
    "other": (
        "- single_select 'What is the single most important thing this should do?' (concrete options)\n"
        "- single_select 'Who is it mainly for?' (concrete audience options)\n"
        "- color_palette (color direction)"
    ),
}


def exemplar_for(sector: str | None) -> str:
    return _SECTOR_EXEMPLARS.get(sector or "other", _SECTOR_EXEMPLARS["other"])
