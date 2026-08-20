"""Module 4 — AST-Driven Context Enrichment (Hydration Pattern).

Instead of dumping whole source files (which degrades model performance), build
a focused symbol map: class definitions, function/method signatures, imports and
exports — with execution bodies elided as ``⋮`` to save up to ~70% of tokens.

System rules / persona prompts are fetched from Langfuse when configured (so
styling constraints like ``react-ts.v12`` can change without a deploy); otherwise
they're read from the versioned files under ``app/prompts/``.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from n0_pipeline.config import get_settings
from n0_pipeline.contracts.engine import EnrichmentResult
from n0_pipeline.contracts.message import FileAttachment

logger = logging.getLogger("prompt_engine.enrichment")

ELISION = "⋮"
_PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

# Standing content-policy directive appended to every composed system prompt, so
# the downstream model handles inappropriate-but-not-blocked content gracefully.
_SAFETY_DIRECTIVE = (
    "## Content policy\n"
    "If any part of the request is inappropriate for a real product — e.g. an "
    "offensive, vulgar, or hateful app/website NAME, slurs, or profanity — do not "
    "reproduce it. Politely decline that specific part in one sentence, then "
    "continue helping with the legitimate parts and offer a suitable alternative "
    "(e.g. ask for a different name). Reply in the user's own language. Never refuse "
    "the whole request just because one detail is inappropriate."
)

# ── Optional Tree-sitter (language pack) ────────────────────────────────────────
try:  # pragma: no cover - capability probe
    from tree_sitter_language_pack import get_parser  # type: ignore

    _TREE_SITTER_AVAILABLE = True
except Exception:  # noqa: BLE001
    _TREE_SITTER_AVAILABLE = False

# ── Optional Langfuse ───────────────────────────────────────────────────────────
try:  # pragma: no cover
    from langfuse import Langfuse  # type: ignore

    _LANGFUSE_AVAILABLE = True
except Exception:  # noqa: BLE001
    _LANGFUSE_AVAILABLE = False


_EXT_TO_LANG: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".rb": "ruby",
}

# Tree-sitter node types that represent "structural" symbols worth keeping.
_SIGNATURE_NODES = {
    "function_definition",
    "function_declaration",
    "method_definition",
    "class_definition",
    "class_declaration",
    "import_statement",
    "import_from_statement",
    "import_declaration",
    "export_statement",
    "interface_declaration",
    "type_alias_declaration",
    "lexical_declaration",  # const/let exports in TS
}
_BODY_NODES = {"block", "statement_block", "class_body"}


@dataclass
class _FileMap:
    path: str
    language: str
    lines: list[str] = field(default_factory=list)
    symbols: int = 0


class EnrichmentService:
    """Tree-sitter symbol mapping + versioned system-prompt resolution."""

    def __init__(self) -> None:
        self._settings = get_settings()
        self._langfuse = None
        if self._settings.langfuse_enabled and _LANGFUSE_AVAILABLE:
            try:  # pragma: no cover - network/optional path
                self._langfuse = Langfuse(
                    public_key=self._settings.langfuse_public_key,
                    secret_key=self._settings.langfuse_secret_key,
                    host=self._settings.langfuse_host,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Langfuse init failed; using local prompts: %s", exc)

    # ── Language detection ──────────────────────────────────────────────────────
    @staticmethod
    def _detect_language(file: FileAttachment) -> str | None:
        if file.language:
            return file.language.lower()
        return _EXT_TO_LANG.get(Path(file.path).suffix.lower())

    # ── Symbol extraction ─────────────────────────────────────────────────────────
    def map_file(self, file: FileAttachment) -> _FileMap:
        language = self._detect_language(file)
        if language and _TREE_SITTER_AVAILABLE:
            try:
                return self._map_with_tree_sitter(file, language)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Tree-sitter failed for %s: %s", file.path, exc)
        return self._map_with_regex(file, language or "text")

    def _map_with_tree_sitter(self, file: FileAttachment, language: str) -> _FileMap:
        parser = get_parser(language)  # type: ignore[arg-type]
        source = file.content.encode("utf-8")
        tree = parser.parse(source)
        fmap = _FileMap(path=file.path, language=language)

        def text_of(node) -> str:  # noqa: ANN001
            return source[node.start_byte : node.end_byte].decode("utf-8", "replace")

        def _descendants(node):  # noqa: ANN001, ANN202
            """Pre-order walk of a node's descendants (shallowest first)."""
            for child in node.children:
                yield child
                yield from _descendants(child)

        def find_body(node) -> object | None:  # noqa: ANN001
            """First execution body (block/class_body) anywhere in the subtree.

            Searched recursively so export-wrapped declarations
            (``export function f(){…}`` → export_statement ▸ function ▸ block)
            still get their bodies elided.
            """
            for child in node.children:
                if child.type in _BODY_NODES:
                    return child
                found = find_body(child)
                if found is not None:
                    return found
            return None

        def signature_line(node) -> str:  # noqa: ANN001
            """The symbol's source with its body replaced by an elision marker."""
            body = find_body(node)
            if body is None:
                # No body (imports, type aliases, const exports): keep first line.
                return text_of(node).splitlines()[0].rstrip()
            head = source[node.start_byte : body.start_byte].decode("utf-8", "replace")
            indent = " " * (node.start_point[1])
            return f"{head.rstrip()} {ELISION}" if head.strip() else f"{indent}{ELISION}"

        def walk(node, depth: int) -> None:  # noqa: ANN001
            for child in node.children:
                if child.type in _SIGNATURE_NODES:
                    indent = "  " * depth
                    line = signature_line(child).strip()
                    if line:
                        fmap.lines.append(f"{indent}{line}")
                        fmap.symbols += 1
                    # Recurse into class bodies to capture method signatures
                    # (works for both bare and export-wrapped class declarations).
                    class_body = next(
                        (
                            d
                            for d in _descendants(child)
                            if d.type == "class_body"
                            or (d.type == "block" and child.type == "class_definition")
                        ),
                        None,
                    )
                    if class_body is not None:
                        walk(class_body, depth + 1)
                else:
                    walk(child, depth)

        walk(tree.root_node, 0)
        return fmap

    def _map_with_regex(self, file: FileAttachment, language: str) -> _FileMap:
        """Deterministic fallback when Tree-sitter is unavailable."""
        fmap = _FileMap(path=file.path, language=language)
        patterns = [
            re.compile(r"^\s*(?:from\s+\S+\s+)?import\s+.+$"),
            re.compile(r"^\s*(?:export\s+)?(?:async\s+)?(?:def|function|func)\s+\w+\s*\([^)]*\).*$"),
            re.compile(r"^\s*(?:export\s+)?(?:abstract\s+)?class\s+\w+.*$"),
            re.compile(r"^\s*(?:export\s+)?(?:interface|type)\s+\w+.*$"),
            re.compile(r"^\s*(?:export\s+)(?:const|let|var)\s+\w+.*$"),
        ]
        for raw in file.content.splitlines():
            for pat in patterns:
                if pat.match(raw):
                    line = raw.strip().rstrip("{:").rstrip()
                    fmap.lines.append(f"{line} {ELISION}")
                    fmap.symbols += 1
                    break
        return fmap

    def build_context_map(self, files: list[FileAttachment]) -> tuple[str, int, int]:
        """Return ``(context_map_text, files_indexed, symbols_extracted)``."""
        blocks: list[str] = []
        total_symbols = 0
        indexed = 0
        for file in files:
            fmap = self.map_file(file)
            indexed += 1
            total_symbols += fmap.symbols
            body = "\n".join(fmap.lines) if fmap.lines else ELISION
            blocks.append(f"# {fmap.path} ({fmap.language})\n{body}")
        return "\n\n".join(blocks), indexed, total_symbols

    # ── System-prompt resolution ──────────────────────────────────────────────────
    def fetch_system_prompt(self, ref: str) -> tuple[str, str]:
        """Resolve a versioned prompt ref. Returns ``(text, source)``."""
        if self._langfuse is not None:
            try:  # pragma: no cover - network/optional path
                prompt = self._langfuse.get_prompt(ref)
                return prompt.compile(), "langfuse"
            except Exception as exc:  # noqa: BLE001
                logger.warning("Langfuse fetch failed for %s: %s", ref, exc)

        # Local fallback: app/prompts/<ref>.md
        path = _PROMPTS_DIR / f"{ref}.md"
        if path.is_file():
            return path.read_text(encoding="utf-8"), "local"
        logger.warning("No local prompt file for ref '%s'", ref)
        return f"[system prompt '{ref}' not found]", "local"

    def enrich(
        self,
        files: list[FileAttachment],
        persona_ref: str,
        base_rules_ref: str = "react-ts.v12",
    ) -> tuple[EnrichmentResult, str]:
        """Build the context map and compose the system prompt.

        Returns ``(EnrichmentResult, composed_system_prompt)``.
        """
        context_map, indexed, symbols = self.build_context_map(files)

        persona_text, persona_src = self.fetch_system_prompt(persona_ref)
        rules_text, rules_src = self.fetch_system_prompt(base_rules_ref)
        system_prompt = f"{persona_text}\n\n---\n\n{rules_text}\n\n---\n\n{_SAFETY_DIRECTIVE}"

        result = EnrichmentResult(
            context_map=context_map,
            system_prompt_ref=f"{persona_ref}+{base_rules_ref}",
            system_prompt_source=(
                "langfuse" if "langfuse" in (persona_src, rules_src) else "local"
            ),
            files_indexed=indexed,
            symbols_extracted=symbols,
        )
        return result, system_prompt
