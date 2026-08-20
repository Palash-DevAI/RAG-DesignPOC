"""Secure session vault for masked secrets — backed by the shared cache.

Holds ``placeholder -> original_secret`` mappings so credentials stripped by the
guardrail "sandwich" can be re-injected **only** inside the downstream secure
sandbox VM. Backed by Redis when configured, so the mapping is retrievable from
any instance behind the load balancer (an in-process map would break the moment
you scale past one node). Entries are scoped per session and expire after a TTL.
"""

from __future__ import annotations

import secrets

from n0_pipeline.config import get_settings
from n0_pipeline.infra.redis import cache


class SecureSessionVault:
    """Async, cache-backed TTL map of vault_id -> {placeholder: secret}."""

    def __init__(self, ttl_seconds: int) -> None:
        self._ttl = ttl_seconds

    async def store(
        self, mappings: dict[str, str], session_id: str | None = None
    ) -> str | None:
        """Persist placeholder→secret mappings; return an opaque vault id.

        Returns ``None`` when there is nothing to store (no secrets found).
        """
        if not mappings:
            return None
        vault_id = secrets.token_urlsafe(24)
        await cache.vault_set(vault_id, mappings, self._ttl)
        return vault_id

    async def reveal(self, vault_id: str) -> dict[str, str] | None:
        """Retrieve mappings (sandbox layer only). ``None`` if missing/expired."""
        return await cache.vault_get(vault_id)

    async def reinject(self, vault_id: str, text: str) -> str:
        """Replace placeholders in ``text`` with their original secrets."""
        mappings = await self.reveal(vault_id)
        if not mappings:
            return text
        for placeholder, secret in mappings.items():
            text = text.replace(placeholder, secret)
        return text

    async def purge(self, vault_id: str) -> None:
        await cache.vault_delete(vault_id)


# Process-wide singleton, configured from settings.
vault = SecureSessionVault(ttl_seconds=get_settings().vault_ttl_seconds)
