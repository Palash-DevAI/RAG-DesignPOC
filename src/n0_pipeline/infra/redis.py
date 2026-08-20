"""Shared cache + ephemeral key-value store.

Backs three things that must survive across horizontally-scaled instances:
  * the result cache  (prompt_hash → serialized EngineResponse),
  * the embedding cache (query_hash → vector),
  * the secure secret vault (vault_id → {placeholder: secret}).

Backend: Redis when ``REDIS_URL`` is set and the ``redis`` lib is importable;
otherwise an in-process TTL dict (single-node fallback for local/POC use).
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time

from n0_pipeline.config import get_settings

logger = logging.getLogger("prompt_engine.cache")

try:  # pragma: no cover - capability probe
    import redis.asyncio as aioredis

    _REDIS_LIB = True
except Exception:  # noqa: BLE001
    _REDIS_LIB = False


class _InProcessTTL:
    """Thread-safe dict with per-key expiry. Fallback only."""

    def __init__(self) -> None:
        self._store: dict[str, tuple[float, str]] = {}
        self._lock = threading.Lock()

    def _purge(self, now: float) -> None:
        expired = [k for k, (exp, _) in self._store.items() if exp <= now]
        for k in expired:
            del self._store[k]

    def get(self, key: str) -> str | None:
        now = time.time()
        with self._lock:
            self._purge(now)
            item = self._store.get(key)
            return item[1] if item else None

    def set(self, key: str, value: str, ttl: int) -> None:
        with self._lock:
            self._store[key] = (time.time() + ttl, value)

    def delete(self, key: str) -> None:
        with self._lock:
            self._store.pop(key, None)


class Cache:
    """Async cache facade over Redis or the in-process fallback."""

    def __init__(self) -> None:
        self._settings = get_settings()
        self._ttl = self._settings.cache_ttl_seconds
        self._local = _InProcessTTL()
        self._use_redis = bool(self._settings.redis_url and _REDIS_LIB)
        # Redis clients are created lazily and PER EVENT LOOP — an asyncpg/redis
        # connection pool binds to the loop it is first awaited on, so reusing a
        # client across loops (e.g. two asyncio.run() calls) raises "Event loop is
        # closed". One loop in production ⇒ one client; tests get a fresh one.
        self._redis = None
        self._redis_loop = None
        logger.info(
            "Cache backend: %s.", "Redis" if self._use_redis else "in-process TTL (no REDIS_URL)"
        )

    @property
    def backend(self) -> str:
        return "redis" if self._use_redis else "in-process"

    def _client(self):
        """Return a Redis client bound to the *current* running loop, or None."""
        if not self._use_redis:
            return None
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return None
        if self._redis is None or self._redis_loop is not loop:
            try:  # pragma: no cover - needs a live Redis
                self._redis = aioredis.from_url(
                    str(self._settings.redis_url), decode_responses=True
                )
                self._redis_loop = loop
            except Exception as exc:  # noqa: BLE001
                logger.warning("Redis init failed, using in-process cache: %s", exc)
                self._use_redis = False
                self._redis = None
                return None
        return self._redis

    async def _get(self, key: str) -> str | None:
        client = self._client()
        if client is not None:  # pragma: no cover - needs live Redis
            try:
                return await client.get(key)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Redis GET failed (%s); falling back.", exc)
        return self._local.get(key)

    async def _set(self, key: str, value: str, ttl: int | None = None) -> None:
        ttl = ttl or self._ttl
        client = self._client()
        if client is not None:  # pragma: no cover - needs live Redis
            try:
                await client.set(key, value, ex=ttl)
                return
            except Exception as exc:  # noqa: BLE001
                logger.warning("Redis SET failed (%s); falling back.", exc)
        self._local.set(key, value, ttl)

    async def _delete(self, key: str) -> None:
        client = self._client()
        if client is not None:  # pragma: no cover - needs live Redis
            try:
                await client.delete(key)
                return
            except Exception as exc:  # noqa: BLE001
                logger.warning("Redis DEL failed (%s); falling back.", exc)
        self._local.delete(key)

    # ── JSON helpers (result cache) ─────────────────────────────────────────────
    async def get_json(self, key: str) -> dict | None:
        raw = await self._get(key)
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return None

    async def set_json(self, key: str, value: dict, ttl: int | None = None) -> None:
        await self._set(key, json.dumps(value), ttl)

    # ── Embedding cache ─────────────────────────────────────────────────────────
    async def get_vector(self, key: str) -> list[float] | None:
        raw = await self._get(f"emb:{key}")
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return None

    async def set_vector(self, key: str, vector: list[float]) -> None:
        await self._set(f"emb:{key}", json.dumps(vector))

    # ── Vault (shared secret store) ─────────────────────────────────────────────
    async def vault_set(self, vault_id: str, mappings: dict[str, str], ttl: int) -> None:
        await self._set(f"vault:{vault_id}", json.dumps(mappings), ttl)

    async def vault_get(self, vault_id: str) -> dict[str, str] | None:
        raw = await self._get(f"vault:{vault_id}")
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return None

    async def vault_delete(self, vault_id: str) -> None:
        await self._delete(f"vault:{vault_id}")


# Process-wide singleton.
cache = Cache()
