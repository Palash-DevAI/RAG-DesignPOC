"""The Router — downstream generation step (POC).

Takes the Prompt Engine's HydratedPayload and actually produces output, so the
engine can be observed end-to-end:

  * BUILD / MODIFY / DEBUG  -> a single self-contained ``index.html`` (Tailwind
    via CDN, no build step) that previews instantly in a browser.
  * QUESTION / CHAT / etc.  -> a conversational answer.

The engine's intent, context map, persona, and content advisory all flow through
the system prompt; the Router only constrains the OUTPUT FORMAT so it is directly
previewable. Provider is selectable (OpenAI or Gemini) to compare model output on
the same engine payload.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import cast

from openai.types.chat import ChatCompletionMessageParam

from n0_pipeline.config import get_settings
from n0_pipeline.gateway.model_gateway import get_chat_client
from n0_pipeline.contracts.engine import HydratedPayload, Intent, RouterResult

logger = logging.getLogger("prompt_engine.router")

_PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompt_engine" / "prompts"
_CODE_INTENTS = {Intent.BUILD, Intent.MODIFY, Intent.DEBUG}

# Appended LAST for the code path, so it overrides the base prompt's "default to
# discussion mode" — the engine has already classified this as an actionable build.
_WEBSITE_DIRECTIVE = (
    "\n\n---\n\n## Build directive (overrides anything above that conflicts)\n"
    "This request has ALREADY been classified as an actionable BUILD and the preview "
    "renders a single HTML file. Build it NOW: do not default to discussion mode and "
    "do not ask clarifying questions.\n"
    "Produce ONE complete, self-contained `index.html` (Tailwind via the Play CDN, "
    "inline CSS/JS, vanilla JS or React+Babel via CDN only if truly needed). No "
    "multiple files, no bare ES module imports, no build step.\n"
    "RESPONSIVE: mobile-first and fully responsive — it must look great on phone, "
    "tablet, and desktop. Use fluid layouts and Tailwind responsive breakpoints "
    "(sm/md/lg), never fixed pixel widths that overflow small screens.\n"
    "MULTI-PAGE: build a multi-page experience inside the single file — at least a few "
    "distinct pages/views (e.g. Home, About, Services/Products, Contact) wired to a "
    "working navigation bar that switches between them client-side (show/hide sections "
    "or hash routing), since everything lives in one HTML document.\n"
    "LANGUAGE: all on-page text, the lang attribute, and your summary must match the "
    "user's language; an English request gets English output.\n"
    "RESPONSE FORMAT: first write ONE short plain-text sentence describing what you "
    "built, then the single ```html code block. Nothing else."
)

_ANSWER_DIRECTIVE = (
    "\n\n---\n\nAnswer the user conversationally and concisely in their own language. "
    "Do not output code unless they asked for it."
)

_HTML_BLOCK = re.compile(r"```html\s*(.*?)```", re.DOTALL | re.IGNORECASE)
_ANY_BLOCK = re.compile(r"```[a-zA-Z]*\s*(.*?)```", re.DOTALL)


def _strip_leading_prose(html: str) -> str:
    """Drop any stray text before the document starts."""
    low = html.lower()
    for marker in ("<!doctype", "<html"):
        i = low.find(marker)
        if i > 0:
            return html[i:].strip()
    return html.strip()


def _extract_html(text: str) -> str:
    """Pull a full HTML document out of the model's reply, robustly.

    Picks the LARGEST html/code block (models sometimes emit a small snippet plus
    the real page), then strips any prose that leaked before <!doctype.
    """
    blocks = [m.group(1) for m in _HTML_BLOCK.finditer(text)]
    if not blocks:
        blocks = [m.group(1) for m in _ANY_BLOCK.finditer(text) if "<" in m.group(1)]
    if blocks:
        return _strip_leading_prose(max(blocks, key=len))
    if "<html" in text.lower() or "<!doctype" in text.lower():
        return _strip_leading_prose(text)
    # Last resort: wrap whatever came back so the preview still renders something.
    return f"<!doctype html><html><body><pre>{escape_text(text)}</pre></body></html>"


def escape_text(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _extract_summary(text: str) -> str | None:
    """The model's one-line description (everything outside the code block)."""
    stripped = _ANY_BLOCK.sub("", text).strip()
    if not stripped:
        return None
    # First sentence / first line, trimmed to a reasonable length.
    line = stripped.splitlines()[0].strip().lstrip("#").strip()
    return (line[:240] + "…") if len(line) > 240 else line or None


class RouterService:
    """Provider-selectable generation over the engine's payload."""

    def __init__(self) -> None:
        self._settings = get_settings()
        self._base_prompt = self._load_prompt(self._settings.router_system_prompt_ref)
        self._uxrules = self._load_prompt(self._settings.router_uxrules_ref)

    def _load_prompt(self, ref: str) -> str:
        """Load a versioned prompt file (app/prompts/<ref>.md)."""
        path = _PROMPTS_DIR / f"{ref}.md"
        if path.is_file():
            return path.read_text(encoding="utf-8").strip()
        logger.warning("Router prompt '%s' not found.", path.name)
        return ""

    async def generate(
        self, payload: HydratedPayload, provider: str | None = None
    ) -> RouterResult:
        provider = provider or self._settings.default_build_provider
        client, model, resolved = get_chat_client(provider)

        is_code = payload.intent in _CODE_INTENTS

        # Layering: Router base prompt (global) -> engine's per-request system
        # (persona + AST context + content advisory) -> output directive (last → wins).
        messages = [m.model_dump(exclude_none=True) for m in payload.messages]
        engine_system = ""
        if messages and messages[0].get("role") == "system":
            engine_system = messages.pop(0).get("content") or ""

        if is_code:
            # base persona + global design/UX rules + engine's per-request prompt
            # (persona + AST context + design brief + advisory), build directive last.
            parts = [p for p in (self._base_prompt, self._uxrules, engine_system) if p]
            system_content = "\n\n---\n\n".join(parts) + _WEBSITE_DIRECTIVE
        else:
            system_content = (engine_system or "") + _ANSWER_DIRECTIVE
        messages.insert(0, {"role": "system", "content": system_content})

        # Builds run hotter (varied, non-generic layouts); answers stay focused.
        temperature = self._settings.build_temperature if is_code else 0.4
        try:
            resp = await client.with_options(
                timeout=self._settings.generation_timeout_seconds
            ).chat.completions.create(
                model=model,
                messages=cast(list[ChatCompletionMessageParam], messages),
                temperature=temperature,
                max_tokens=self._settings.generation_max_tokens,
            )
            content = resp.choices[0].message.content or ""
        except Exception as exc:  # noqa: BLE001
            logger.warning("Router generation failed (%s): %s", resolved, exc)
            return RouterResult(
                provider=resolved, model=model, output_kind="error",
                error=f"Generation failed: {exc}",
            )

        if is_code:
            return RouterResult(
                provider=resolved, model=model, output_kind="website",
                html=_extract_html(content), summary=_extract_summary(content),
            )
        return RouterResult(
            provider=resolved, model=model, output_kind="answer", answer=content.strip(),
        )
