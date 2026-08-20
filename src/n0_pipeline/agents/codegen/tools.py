"""Tools the codegen agent calls, backed by the sandbox API.

Two parts:
  * ``TOOL_SCHEMAS`` — OpenAI function/tool definitions advertised to the model.
  * ``ToolDispatcher`` — executes a tool call against a single sandbox via
    ``SandboxGateway``, returning a compact, model-readable result string.

Safety: ``run_cmd`` is restricted to an allowlist (typecheck/build/lint) — the agent
self-verifies, it does NOT run arbitrary shell. All file paths are anchored under
``sandbox_repo_root`` so the model can pass repo-relative or absolute paths.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from n0_pipeline.config import get_settings
from n0_pipeline.gateway.sandbox_gateway import SandboxError, SandboxGateway

logger = logging.getLogger("prompt_engine.codegen")

_EDIT_OPS = ["replace", "replaceLines", "insert", "delete", "append", "prepend"]

# ── Tool schemas (OpenAI tool-calling format) ────────────────────────────────────
TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_tree",
            "description": "List the file tree (read this FIRST to locate the @tanstart/web "
            "workspace and understand the project before writing).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Dir to list (default: repo root)."},
                    "depth": {"type": "integer", "description": "Tree depth (default 3)."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a file (numbered lines). Use start/end for large files.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "start": {"type": "integer"},
                    "end": {"type": "integer"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or fully overwrite a file with the given content.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Make a targeted edit to an existing file (prefer over rewriting).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "op": {"type": "string", "enum": _EDIT_OPS},
                    "oldString": {"type": "string", "description": "for op=replace"},
                    "newString": {"type": "string", "description": "for op=replace"},
                    "replaceAll": {"type": "boolean", "description": "for op=replace"},
                    "start": {"type": "integer", "description": "for replaceLines/delete (1-based)"},
                    "end": {"type": "integer", "description": "for replaceLines/delete (1-based)"},
                    "line": {"type": "integer", "description": "for op=insert (1-based)"},
                    "content": {"type": "string", "description": "for replaceLines/insert/append/prepend"},
                },
                "required": ["path", "op"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_file",
            "description": "Delete a file (e.g. remove scaffold/boilerplate you replaced, "
            "or a route you renamed). Use sparingly.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search",
            "description": "grep the repo for a string/regex (find files to edit).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "path": {"type": "string"},
                    "glob": {"type": "string", "description": "e.g. *.tsx"},
                    "regex": {"type": "boolean"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "glob",
            "description": "Find files by glob pattern (e.g. **/routes/*.tsx).",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string"},
                    "path": {"type": "string"},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_cmd",
            "description": "Run a shell command in the sandbox (repo root) — e.g. install "
            "deps, typecheck, build, inspect config, or fix the build. Returns exit code + "
            "output. Use it to diagnose and resolve build errors before finishing.",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string", "description": "e.g. 'pnpm --filter @tanstart/web build'"}},
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": "Call when the app fully satisfies the request. Provide a one-line "
            "summary of what you built/changed.",
            "parameters": {
                "type": "object",
                "properties": {"summary": {"type": "string"}},
                "required": ["summary"],
            },
        },
    },
]

TOOL_NAMES = {t["function"]["name"] for t in TOOL_SCHEMAS}


class ToolDispatcher:
    """Executes one tool call against a bound sandbox; tracks files touched."""

    def __init__(self, gateway: SandboxGateway, sandbox_id: str) -> None:
        self._gw = gateway
        self._sid = sandbox_id
        self._settings = get_settings()
        self.files_changed: list[str] = []
        self.finished = False
        self.summary: str | None = None

    def _anchor(self, path: str) -> str:
        """Allow repo-relative paths; anchor them under sandbox_repo_root."""
        root = self._settings.sandbox_repo_root.rstrip("/")
        if not path:
            return root
        if path.startswith("/"):
            return path
        return f"{root}/{path.lstrip('./')}"

    def _allowed_cmd(self, command: str) -> bool:
        allow = self._settings.codegen_run_cmd_allowlist
        if not allow:  # empty allowlist = no filter, any command runs
            return True
        cmd = command.strip()
        return any(cmd == a or cmd.startswith(a + " ") for a in allow)

    async def dispatch(self, name: str, args: dict[str, Any]) -> str:
        """Run a tool; return a short string result (or an error string) for the model."""
        try:
            return await self._dispatch(name, args)
        except SandboxError as exc:
            return f"ERROR ({exc.status}): {exc.message}"
        except Exception as exc:  # noqa: BLE001 — surface to the model, never crash the loop
            logger.warning("codegen tool %s failed: %s", name, exc)
            return f"ERROR: {exc}"

    async def _dispatch(self, name: str, args: dict[str, Any]) -> str:
        sid = self._sid
        if name == "list_tree":
            out = await self._gw.tree(sid, self._anchor(args.get("path", "")),
                                      depth=int(args.get("depth", 3)))
            return out.get("text") or json.dumps(out.get("tree", {}))[:4000]
        if name == "read_file":
            out = await self._gw.read_file(sid, self._anchor(args["path"]),
                                           start=args.get("start"), end=args.get("end"))
            return f"({out.get('totalLines', '?')} lines)\n{out.get('content', '')}"[:8000]
        if name == "write_file":
            path = self._anchor(args["path"])
            out = await self._gw.write_file(sid, path, args["content"])
            self._track(path)
            return f"wrote {path} ({out.get('bytes', '?')} bytes)"
        if name == "edit_file":
            path = self._anchor(args["path"])
            op = args["op"]
            fields = {k: args.get(k) for k in
                      ("oldString", "newString", "replaceAll", "start", "end", "line", "content")}
            out = await self._gw.edit_file(sid, op, path, **fields)
            self._track(path)
            return f"edited {path} (op={op}, changed={out.get('changed')})"
        if name == "delete_file":
            path = self._anchor(args["path"])
            await self._gw.delete_file(sid, path)
            self._track(path)
            return f"deleted {path}"
        if name == "search":
            out = await self._gw.search(sid, args["query"], path=self._anchor(args.get("path", "")),
                                        glob=args.get("glob"), regex=bool(args.get("regex")))
            matches = out.get("matches", [])
            lines = [f"{m['file']}:{m['line']}: {m['text']}" for m in matches[:50]]
            return "\n".join(lines) or "(no matches)"
        if name == "glob":
            out = await self._gw.glob(sid, args["pattern"], path=self._anchor(args.get("path", "")))
            return "\n".join(out.get("files", [])[:100]) or "(no files)"
        if name == "run_cmd":
            command = str(args.get("command", "")).strip()
            if not self._allowed_cmd(command):
                return (f"REFUSED: '{command}' is not allowed. Allowed: "
                        f"{', '.join(self._settings.codegen_run_cmd_allowlist)}")
            out = await self._gw.exec(sid, ["sh", "-c", command], workdir=self._settings.sandbox_repo_root)
            tail = (out.get("stdout", "") + out.get("stderr", ""))[-3000:]
            return f"exit={out.get('exitCode')}\n{tail}"
        if name == "finish":
            self.finished = True
            self.summary = str(args.get("summary", "")).strip() or "Done."
            return "ok"
        return f"ERROR: unknown tool {name}"

    def _track(self, path: str) -> None:
        if path not in self.files_changed:
            self.files_changed.append(path)
