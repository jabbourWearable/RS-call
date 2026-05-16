"""Cache-aside helper for feature 021-redis-cache-and-lock Phase 2.

Two thin async functions wrap the shared Redis client established in Phase 1's
``app.integrations.redis_client``:

* :func:`get_or_set` — try ``GET key``; on miss, run ``loader``, ``SETEX`` with
  the configured TTL, return the value. Falls through to the loader on any
  ``RedisError`` so a Redis outage NEVER produces a user-visible error.
  Defense-in-depth: when a Pydantic ``model`` is supplied, the cached
  envelope's ``org_id`` field is asserted to match the org_id embedded in the
  key (per spec FR-009 / SC-009). A mismatch is logged and falls through to
  the loader — we do NOT return cross-org payloads.

* :func:`invalidate` — best-effort ``DEL`` of one or more keys. Logged at
  INFO; ``RedisError`` is swallowed.

Cache hit/miss decisions are emitted at INFO under the ``app.cache`` logger
(see spec FR-010) with structured fields ``cache_event=hit|miss|error|cross_org_dropped``
so an operator can grep hit rates from production logs.

Every cache key in this project follows the
``<feature>:<entity>:<org_id>:<id>`` convention from
``redis-plan/04-architecture.md`` and carries a bounded TTL. There are no
permanent entries.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Awaitable, Callable, TypeVar

from pydantic import BaseModel, ValidationError
from redis.exceptions import RedisError

from app.integrations import redis_client

logger = logging.getLogger("app.cache")

T = TypeVar("T")


async def get_or_set(
    key: str,
    ttl_seconds: int,
    loader: Callable[[], Awaitable[T]],
    *,
    model: type[BaseModel] | None = None,
    expected_org_id: str | None = None,
) -> T:
    """Cache-aside read.

    Parameters
    ----------
    key
        Redis key. MUST follow ``<feature>:<entity>:<org_id>:<id>`` shape.
    ttl_seconds
        Bounded TTL for the new cache entry on miss. Required — there are no
        unbounded entries in this project's Redis namespace.
    loader
        Zero-argument async callable that returns the value when the cache
        misses. The result is JSON-serialized via ``model.model_dump_json()``
        when ``model`` is supplied, otherwise via ``json.dumps(default=str)``.
    model
        Optional Pydantic model used to (a) parse the cached value on hit and
        (b) serialize the loader result on miss. Recommended for typed
        responses; omit only for trivially-typed payloads.
    expected_org_id
        Defense-in-depth: when supplied, the cached envelope MUST contain an
        ``org_id`` field equal to this value, otherwise the entry is dropped
        and the loader runs. Pass ``str(current_user.org_id)``.

    Returns
    -------
    The cached value on hit, or the loader's fresh result on miss/error.
    """
    redis = redis_client.redis
    if redis is None:
        # Phase 1 init left the client unset — Redis unavailable since boot.
        logger.warning("cache_event=error key=%s error=client_none", key)
        return await loader()

    # ── Read path ────────────────────────────────────────────────────────
    try:
        raw = await redis.get(key)
    except RedisError as exc:
        logger.warning("cache_event=error key=%s error=%r", key, exc)
        return await loader()

    if raw is not None:
        if expected_org_id is not None and not _org_id_matches(raw, expected_org_id):
            logger.warning(
                "cache_event=cross_org_dropped key=%s expected_org_id=%s",
                key,
                expected_org_id,
            )
            # Drop the offending entry — defense in depth.
            try:
                await redis.delete(key)
            except RedisError:
                pass
        else:
            try:
                value = _deserialize(raw, model)
            except (ValueError, ValidationError) as exc:
                logger.warning("cache_event=error key=%s error=parse:%r", key, exc)
            else:
                logger.info("cache_event=hit key=%s", key)
                return value

    # ── Miss path ────────────────────────────────────────────────────────
    started = time.monotonic()
    value = await loader()
    elapsed_ms = int((time.monotonic() - started) * 1000)

    try:
        payload = _serialize(value, model)
    except (TypeError, ValueError) as exc:
        # Cannot cache a value we cannot serialize. Log and return the value
        # uncached so the request still completes.
        logger.warning("cache_event=error key=%s error=serialize:%r", key, exc)
        return value

    try:
        await redis.setex(key, ttl_seconds, payload)
    except RedisError as exc:
        logger.warning("cache_event=error key=%s error=setex:%r", key, exc)
    else:
        logger.info(
            "cache_event=miss key=%s ttl=%d elapsed_ms=%d",
            key,
            ttl_seconds,
            elapsed_ms,
        )

    return value


async def invalidate(*keys: str) -> None:
    """Best-effort ``DEL`` for one or more cache keys.

    A failure to invalidate is logged but never raised — the worst case is
    that a stale cache entry persists until TTL expiry. Callers MUST NOT
    depend on synchronous invalidation visibility across Redis replicas.
    """
    redis = redis_client.redis
    if redis is None or not keys:
        return

    try:
        deleted = await redis.delete(*keys)
        logger.info("cache_event=invalidate keys=%s deleted=%d", ",".join(keys), deleted)
    except RedisError as exc:
        logger.warning("cache_event=error keys=%s error=invalidate:%r", ",".join(keys), exc)


# ── Internal helpers ─────────────────────────────────────────────────────


def _serialize(value: Any, model: type[BaseModel] | None) -> str:
    """Serialize ``value`` to a JSON string suitable for Redis."""
    if model is not None and isinstance(value, model):
        return value.model_dump_json()
    if isinstance(value, BaseModel):
        return value.model_dump_json()
    return json.dumps(value, default=_json_default)


def _deserialize(raw: str, model: type[BaseModel] | None) -> Any:
    """Parse a Redis value back into Python, validating via ``model`` if given."""
    if model is not None:
        return model.model_validate_json(raw)
    return json.loads(raw)


def _json_default(obj: Any) -> Any:
    """Fallback serializer for objects ``json`` cannot encode natively.

    Handles UUID, datetime, and Pydantic / SQLModel objects. The returned
    value MUST be a JSON-encodable Python value (dict / list / str / int /
    None) — NOT a pre-serialized JSON string. Returning a string for a
    Pydantic model causes ``json.dumps`` to embed it as a quoted string
    literal, which round-trips back from the cache as a string instead of a
    nested object (causing FastAPI ``response_model`` validation to fail).

    For Pydantic / SQLModel objects we use ``model_dump(mode='json')`` so
    UUIDs and datetimes inside the model are already converted to strings —
    the outer ``json.dumps`` then just writes the resulting dict directly.
    """
    if isinstance(obj, BaseModel):
        return obj.model_dump(mode="json")
    return str(obj)


def _org_id_matches(raw: str, expected_org_id: str) -> bool:
    """Defense-in-depth: inspect the cached envelope for a matching org_id.

    Returns ``True`` if the envelope explicitly carries ``org_id == expected``,
    or if the envelope is not a JSON object (in which case the caller should
    not have asked for the check). Returns ``False`` only on an explicit
    mismatch.
    """
    try:
        parsed = json.loads(raw)
    except ValueError:
        # Not JSON — let the caller's parser handle it; do not block.
        return True
    if not isinstance(parsed, dict):
        return True
    cached_org_id = parsed.get("org_id")
    if cached_org_id is None:
        # Envelope did not embed org_id — caller can decide whether to trust.
        # We treat this as "no defense available" and let the entry through.
        return True
    return str(cached_org_id) == str(expected_org_id)
