"""Basic unit tests for app.services.lock_service.

Covers (per spec 021-redis-cache-and-lock task T016):
  * acquire returns a token on a free key
  * acquire returns None on a key already held by another caller
  * release with the correct token returns True
  * release with the wrong token returns False (does not delete someone
    else's lock)
  * acquire returns None on RedisError without raising

No real Redis required — uses unittest.mock.AsyncMock + patch.object, same
pattern as test_realtime_service.py and test_cache_helper.py.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from redis.exceptions import RedisError

from app.services.lock_service import acquire, release


LOCK_KEY = "roll:lock:11111111-1111-1111-1111-111111111111:22222222-2222-2222-2222-222222222222"


def test_acquire_returns_token_when_key_is_free():
    """SET NX EX succeeds when no one holds the key."""
    from app.integrations import redis_client

    fake_redis = AsyncMock()
    fake_redis.set = AsyncMock(return_value=True)  # Redis returns True/OK on success

    with patch.object(redis_client, "redis", fake_redis):
        token = asyncio.run(acquire(LOCK_KEY, lease_seconds=10))

    assert token is not None
    assert len(token) == 32  # UUID4 hex
    fake_redis.set.assert_awaited_once_with(LOCK_KEY, token, nx=True, ex=10)


def test_acquire_returns_none_when_key_is_held():
    """SET NX returns falsy when the key already exists."""
    from app.integrations import redis_client

    fake_redis = AsyncMock()
    fake_redis.set = AsyncMock(return_value=None)  # Redis returns None when NX fails

    with patch.object(redis_client, "redis", fake_redis):
        token = asyncio.run(acquire(LOCK_KEY, lease_seconds=10))

    assert token is None


def test_acquire_returns_none_on_redis_error_without_raising():
    """A RedisError on SET must not surface — return None for the caller."""
    from app.integrations import redis_client

    fake_redis = AsyncMock()
    fake_redis.set = AsyncMock(side_effect=RedisError("connection refused"))

    with patch.object(redis_client, "redis", fake_redis):
        # MUST NOT raise.
        token = asyncio.run(acquire(LOCK_KEY, lease_seconds=10))

    assert token is None


def test_acquire_returns_none_when_redis_client_is_none():
    """If Phase 1's init left redis_client.redis as None, return None."""
    from app.integrations import redis_client

    with patch.object(redis_client, "redis", None):
        token = asyncio.run(acquire(LOCK_KEY, lease_seconds=10))

    assert token is None


def test_release_with_correct_token_returns_true():
    """Lua script returns 1 when GET(key) == ARGV[1]."""
    from app.integrations import redis_client

    fake_redis = AsyncMock()
    fake_redis.eval = AsyncMock(return_value=1)

    with patch.object(redis_client, "redis", fake_redis):
        ok = asyncio.run(release(LOCK_KEY, "deadbeef" * 4))

    assert ok is True
    fake_redis.eval.assert_awaited_once()
    args, _ = fake_redis.eval.call_args
    # Script is positional[0], numkeys is [1], KEYS[1] is [2], ARGV[1] is [3].
    assert args[1] == 1  # one key
    assert args[2] == LOCK_KEY
    assert args[3] == "deadbeef" * 4


def test_release_with_wrong_token_returns_false():
    """Lua script returns 0 when the current value does not match."""
    from app.integrations import redis_client

    fake_redis = AsyncMock()
    fake_redis.eval = AsyncMock(return_value=0)

    with patch.object(redis_client, "redis", fake_redis):
        ok = asyncio.run(release(LOCK_KEY, "wrong-token"))

    assert ok is False


def test_release_swallows_redis_error_and_returns_false():
    """RedisError during release must not raise — caller wants a bool."""
    from app.integrations import redis_client

    fake_redis = AsyncMock()
    fake_redis.eval = AsyncMock(side_effect=RedisError("connection refused"))

    with patch.object(redis_client, "redis", fake_redis):
        ok = asyncio.run(release(LOCK_KEY, "any-token"))

    assert ok is False


def test_release_returns_false_when_redis_client_is_none():
    from app.integrations import redis_client

    with patch.object(redis_client, "redis", None):
        ok = asyncio.run(release(LOCK_KEY, "any-token"))

    assert ok is False
