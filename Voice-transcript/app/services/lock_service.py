"""Redis distributed lock primitive for feature 021-redis-cache-and-lock Phase 3.

Two thin async functions that wrap the shared Redis client established in
Phase 1's ``app.integrations.redis_client``:

* :func:`acquire` — atomic ``SET key <token> NX EX <lease>``. Returns the token
  on success, ``None`` on contention or :class:`RedisError`. The token is a
  fresh UUID4 hex per acquisition so two callers never share a token.

* :func:`release` — Lua-script compare-and-release. The key is deleted only if
  its value still equals the token the caller supplied; this prevents a
  process whose lease expired from accidentally releasing a lock now held by
  another process. Returns ``True`` on actual deletion, ``False`` otherwise.

Both functions are fail-soft on :class:`RedisError`: the caller decides what
to do based on ``settings.WORKERS`` (single-process callers may proceed
without the lock; multi-process callers must auto-pause the affected roll).

Spec reference: [contracts/lock-keys.md](../../specs/021-redis-cache-and-lock/contracts/lock-keys.md)
"""

from __future__ import annotations

import logging
import uuid
from typing import Optional

from redis.exceptions import RedisError

from app.integrations import redis_client

logger = logging.getLogger("app.lock")

# Compare-and-release Lua script (loaded once at module import).
# Atomic inside Redis — there is no GET/DEL race window.
_RELEASE_LUA = """
if redis.call("GET", KEYS[1]) == ARGV[1] then
  return redis.call("DEL", KEYS[1])
else
  return 0
end
"""


async def acquire(key: str, lease_seconds: int = 10) -> Optional[str]:
    """Atomically acquire a lock with a bounded lease.

    Returns the token (a 32-char hex string) on success. The caller MUST keep
    this token and pass it to :func:`release` to drop the lock. Returns
    ``None`` if the key was already held by someone else, or if a
    :class:`RedisError` occurred (the caller decides whether to proceed
    without the lock or to fail safely).
    """
    redis = redis_client.redis
    if redis is None:
        logger.warning("lock_event=error key=%s error=client_none", key)
        return None

    token = uuid.uuid4().hex
    try:
        # SET key value NX EX <lease> — atomic acquisition with TTL set in the
        # same round-trip. There is no window where the key exists without a
        # TTL.
        ok = await redis.set(key, token, nx=True, ex=lease_seconds)
    except RedisError as exc:
        logger.warning("lock_event=error key=%s error=acquire:%r", key, exc)
        return None

    if not ok:
        # Contention — another process holds the lock. Not an error.
        return None

    logger.info("lock_event=acquired key=%s lease=%d", key, lease_seconds)
    return token


async def release(key: str, token: str) -> bool:
    """Release a lock IF the caller still owns it.

    Uses a Lua script for atomic compare-and-release: the key is deleted only
    if its current value still equals the supplied token. This guards against
    the case where the caller's lease expired and another process now owns
    the lock — we MUST NOT release someone else's lock.

    Returns ``True`` if the key was deleted, ``False`` otherwise (already
    expired, owned by someone else, or :class:`RedisError`).
    """
    redis = redis_client.redis
    if redis is None:
        logger.warning("lock_event=error key=%s error=client_none", key)
        return False

    try:
        result = await redis.eval(_RELEASE_LUA, 1, key, token)
    except RedisError as exc:
        logger.warning("lock_event=error key=%s error=release:%r", key, exc)
        return False

    released = bool(result)
    if released:
        logger.info("lock_event=released key=%s", key)
    else:
        # Either the lease expired or another process now owns the key —
        # operationally interesting but not an error.
        logger.info("lock_event=release_skipped key=%s reason=not_owner_or_expired", key)
    return released
