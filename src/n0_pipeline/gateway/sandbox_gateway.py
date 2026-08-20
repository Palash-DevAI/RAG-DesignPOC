"""Async HTTP client for the modal-express sandbox service.

A thin, typed wrapper over the backend's REST API (see backend/modal-express). The
codegen agent's tools call these methods to read/write files and run commands inside a
provisioned sandbox; the project helpers exist for provisioning + the smoke CLI.

Base URL + optional bearer key come from settings. A single shared AsyncClient is
reused (connection pooling). Every non-2xx response raises ``SandboxError`` carrying
the backend's ``{message, error, statusCode}`` so callers (and the agent) can react.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from n0_pipeline.config import get_settings

logger = logging.getLogger("prompt_engine.sandbox")


class SandboxError(RuntimeError):
    """A non-2xx response (or transport failure) from the sandbox service."""

    def __init__(self, status: int, message: str, detail: Any = None) -> None:
        super().__init__(f"[{status}] {message}")
        self.status = status
        self.message = message
        self.detail = detail


class SandboxGateway:
    """Async facade over the modal-express API. Construct once; reuse the client."""

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            settings = get_settings()
            headers = {"content-type": "application/json"}
            if settings.sandbox_api_key:
                headers["authorization"] = f"Bearer {settings.sandbox_api_key}"
            self._client = httpx.AsyncClient(
                base_url=settings.sandbox_api_base_url.rstrip("/"),
                headers=headers,
                timeout=settings.sandbox_http_timeout,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _request(
        self, method: str, path: str, *, json: dict | None = None, params: dict | None = None
    ) -> Any:
        client = self._get_client()
        try:
            resp = await client.request(method, path, json=json, params=_clean(params))
        except httpx.HTTPError as exc:  # transport-level (connection refused, timeout)
            raise SandboxError(0, f"sandbox request failed: {exc}") from exc
        if resp.status_code >= 400:
            body: Any = None
            try:
                body = resp.json()
            except Exception:  # noqa: BLE001
                body = resp.text
            msg = body.get("message") if isinstance(body, dict) else str(body)
            raise SandboxError(resp.status_code, msg or "sandbox error", body)
        if resp.status_code == 204 or not resp.content:
            return None
        return resp.json()

    # ── Project lifecycle (provisioning + smoke CLI) ─────────────────────────────
    async def create_project(self, prompt: str, name: str | None = None) -> dict:
        return await self._request("POST", "/projects", json={"prompt": prompt, "name": name})

    async def provision_sandbox(self, project_id: str) -> dict:
        """Clone+install+dev → returns {sandboxId, previewUrl, port, status}. ~20s."""
        return await self._request("POST", f"/projects/{project_id}/sandbox")

    async def get_project(self, project_id: str) -> dict:
        return await self._request("GET", f"/projects/{project_id}")

    # ── Sandbox lifecycle ────────────────────────────────────────────────────────
    async def get_sandbox(self, sandbox_id: str) -> dict:
        return await self._request("GET", f"/sandboxes/{sandbox_id}")

    async def tunnels(self, sandbox_id: str) -> dict:
        return await self._request("GET", f"/sandboxes/{sandbox_id}/tunnels")

    async def terminate(self, sandbox_id: str) -> None:
        await self._request("DELETE", f"/sandboxes/{sandbox_id}")

    async def restart_dev(self, sandbox_id: str) -> dict:
        """Kill + relaunch the sandbox's dev server (waits until it serves HTTP).

        Called after every successful codegen run: dev servers in the sandbox can
        permanently stop watching files after browser traffic arrives through the
        tunnel, so a fresh process is the only reliable way to guarantee the
        preview serves what the agent just wrote."""
        return await self._request("POST", f"/sandboxes/{sandbox_id}/dev/restart")

    # ── File toolkit (what the codegen agent's tools call) ───────────────────────
    async def tree(
        self, sandbox_id: str, path: str | None = None, depth: int = 3, hidden: bool = False
    ) -> dict:
        return await self._request(
            "GET", f"/sandboxes/{sandbox_id}/tree",
            params={"path": path, "depth": depth, "hidden": 1 if hidden else 0},
        )

    async def read_file(
        self, sandbox_id: str, path: str, start: int | None = None,
        end: int | None = None, numbered: bool = True,
    ) -> dict:
        return await self._request(
            "GET", f"/sandboxes/{sandbox_id}/files",
            params={"path": path, "start": start, "end": end, "numbered": 1 if numbered else 0},
        )

    async def write_file(self, sandbox_id: str, path: str, content: str) -> dict:
        return await self._request(
            "PUT", f"/sandboxes/{sandbox_id}/files", json={"path": path, "content": content}
        )

    async def edit_file(self, sandbox_id: str, op: str, path: str, **fields: Any) -> dict:
        """PATCH op ∈ replace|replaceLines|insert|delete|append|prepend."""
        payload = {"op": op, "path": path, **{k: v for k, v in fields.items() if v is not None}}
        return await self._request("PATCH", f"/sandboxes/{sandbox_id}/files", json=payload)

    async def delete_file(self, sandbox_id: str, path: str) -> None:
        await self._request("DELETE", f"/sandboxes/{sandbox_id}/files", params={"path": path})

    async def search(
        self, sandbox_id: str, query: str, path: str | None = None, regex: bool = False,
        ignore_case: bool = True, glob: str | None = None, max_results: int = 100,
    ) -> dict:
        return await self._request(
            "POST", f"/sandboxes/{sandbox_id}/search",
            json={"query": query, "path": path, "regex": regex,
                  "ignoreCase": ignore_case, "glob": glob, "maxResults": max_results},
        )

    async def glob(
        self, sandbox_id: str, pattern: str, path: str | None = None, max_results: int = 500
    ) -> dict:
        return await self._request(
            "GET", f"/sandboxes/{sandbox_id}/glob",
            params={"pattern": pattern, "path": path, "maxResults": max_results},
        )

    async def exec(
        self, sandbox_id: str, command: list[str], workdir: str | None = None
    ) -> dict:
        return await self._request(
            "POST", f"/sandboxes/{sandbox_id}/exec",
            json={"command": command, "workdir": workdir},
        )


def _clean(params: dict | None) -> dict | None:
    """Drop None query params so they aren't serialized as 'None'."""
    if not params:
        return params
    return {k: v for k, v in params.items() if v is not None}


# Process-wide singleton.
sandbox_gateway = SandboxGateway()
