"""Basic unit tests for app.core.cache.

Covers (per spec 021-redis-cache-and-lock task T004):
  * get_or_set hit path returns the cached value (no loader call).
  * get_or_set miss path runs the loader and SETs the value with TTL.
  * get_or_set falls through to the loader when Redis is unavailable
    (RedisError) without raising.
  * get_or_set defense-in-depth: cross-org cached payload is dropped and the
    loader runs instead (spec FR-009 / SC-009).
  * invalidate calls DEL on the supplied keys and swallows RedisError.

No real Redis required — uses unittest.mock.AsyncMock + patch.object, same
pattern as existing test_realtime_service.py.
"""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest
from redis.exceptions import RedisError

from app.core.cache import get_or_set, invalidate


ORG_ID = "11111111-1111-1111-1111-111111111111"
OTHER_ORG_ID = "22222222-2222-2222-2222-222222222222"
KEY = f"dashboard:overview:{ORG_ID}"
TTL = 30


def _envelope(org_id: str, payload: dict) -> str:
    return json.dumps({"org_id": org_id, "cached_at": "2026-05-16T00:00:00.000Z", "payload": payload})


def test_get_or_set_hit_returns_cached_value_without_calling_loader():
    """On cache hit, the loader MUST NOT be invoked."""
    from app.integrations import redis_client

    cached_envelope = _envelope(ORG_ID, {"total_calls": 42})
    fake_redis = AsyncMock()
    fake_redis.get = AsyncMock(return_value=cached_envelope)
    fake_redis.setex = AsyncMock()

    loader_calls = {"n": 0}

    async def loader():
        loader_calls["n"] += 1
        return {"org_id": ORG_ID, "payload": {"total_calls": 999}}

    with patch.object(redis_client, "redis", fake_redis):
        result = asyncio.run(get_or_set(KEY, TTL, loader, expected_org_id=ORG_ID))

    assert loader_calls["n"] == 0, "Loader was called on cache hit"
    assert result["payload"]["total_calls"] == 42
    fake_redis.setex.assert_not_called()


def test_get_or_set_miss_runs_loader_and_caches_result():
    """On cache miss, run the loader and SETEX the serialized result."""
    from app.integrations import redis_client

    fake_redis = AsyncMock()
    fake_redis.get = AsyncMock(return_value=None)
    fake_redis.setex = AsyncMock(return_value=True)

    fresh_value = {"org_id": ORG_ID, "payload": {"total_calls": 99}}

    async def loader():
        return fresh_value

    with patch.object(redis_client, "redis", fake_redis):
        result = asyncio.run(get_or_set(KEY, TTL, loader, expected_org_id=ORG_ID))

    assert result == fresh_value
    fake_redis.setex.assert_awaited_once()
    args, _ = fake_redis.setex.call_args
    assert args[0] == KEY
    assert args[1] == TTL
    # Third arg is the JSON-serialized envelope.
    persisted = json.loads(args[2])
    assert persisted["org_id"] == ORG_ID


def test_get_or_set_redis_down_falls_through_to_loader_without_raising():
    """A RedisError on GET must not surface to the caller — fall through."""
    from app.integrations import redis_client

    fake_redis = AsyncMock()
    fake_redis.get = AsyncMock(side_effect=RedisError("connection refused"))
    fake_redis.setex = AsyncMock()

    async def loader():
        return {"org_id": ORG_ID, "payload": {"total_calls": 7}}

    with patch.object(redis_client, "redis", fake_redis):
        # Must NOT raise.
        result = asyncio.run(get_or_set(KEY, TTL, loader, expected_org_id=ORG_ID))

    assert result["payload"]["total_calls"] == 7
    # Loader ran; setex was either skipped or also failed silently — either is OK.


def test_get_or_set_redis_client_none_falls_through_to_loader():
    """If Phase 1's init left redis_client.redis as None, fall through."""
    from app.integrations import redis_client

    async def loader():
        return {"org_id": ORG_ID, "payload": {"total_calls": 0}}

    with patch.object(redis_client, "redis", None):
        result = asyncio.run(get_or_set(KEY, TTL, loader, expected_org_id=ORG_ID))

    assert result["payload"]["total_calls"] == 0


def test_get_or_set_defense_drops_cross_org_payload():
    """Spec FR-009 / SC-009: cached envelope from a different org MUST be dropped."""
    from app.integrations import redis_client

    # Cache holds OTHER_ORG_ID's payload but the request is for ORG_ID.
    cross_org_envelope = _envelope(OTHER_ORG_ID, {"total_calls": 666})
    fake_redis = AsyncMock()
    fake_redis.get = AsyncMock(return_value=cross_org_envelope)
    fake_redis.setex = AsyncMock(return_value=True)
    fake_redis.delete = AsyncMock(return_value=1)

    loader_calls = {"n": 0}

    async def loader():
        loader_calls["n"] += 1
        return {"org_id": ORG_ID, "payload": {"total_calls": 0}}

    with patch.object(redis_client, "redis", fake_redis):
        result = asyncio.run(get_or_set(KEY, TTL, loader, expected_org_id=ORG_ID))

    assert loader_calls["n"] == 1, "Loader MUST run when cached payload is cross-org"
    # The mismatched entry should be deleted as part of defense-in-depth.
    fake_redis.delete.assert_awaited_once_with(KEY)
    # The correct fresh value is then persisted.
    assert result["payload"]["total_calls"] == 0


def test_invalidate_calls_delete_on_supplied_keys():
    from app.integrations import redis_client

    fake_redis = AsyncMock()
    fake_redis.delete = AsyncMock(return_value=2)

    with patch.object(redis_client, "redis", fake_redis):
        asyncio.run(invalidate("foo:bar:1", "foo:bar:2"))

    fake_redis.delete.assert_awaited_once_with("foo:bar:1", "foo:bar:2")


def test_invalidate_swallows_redis_error():
    """invalidate is best-effort — it MUST NOT raise on RedisError."""
    from app.integrations import redis_client

    fake_redis = AsyncMock()
    fake_redis.delete = AsyncMock(side_effect=RedisError("connection refused"))

    with patch.object(redis_client, "redis", fake_redis):
        # Must NOT raise.
        asyncio.run(invalidate("foo:bar:1"))


def test_invalidate_with_no_keys_is_noop():
    from app.integrations import redis_client

    fake_redis = AsyncMock()
    fake_redis.delete = AsyncMock()

    with patch.object(redis_client, "redis", fake_redis):
        asyncio.run(invalidate())

    fake_redis.delete.assert_not_called()
