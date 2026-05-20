"""Async Redis client lifecycle for feature 020-redis-integration Phase 1.

Two pools live here:
  * ``redis`` — connected to ``settings.REDIS_URL`` (logical DB 0). Used by the
    realtime service for pub/sub and any future short-lived transient state.
  * ``arq_pool`` — connected to ``settings.ARQ_REDIS_URL`` (logical DB 1). Used
    by the API process to enqueue jobs. The arq *worker* process opens its own
    pool from ``WorkerSettings`` and does not import these.

Both are constructed in :func:`init_redis_clients` (called on FastAPI startup)
and closed in :func:`close_redis_clients` (FastAPI shutdown). Both functions
swallow connection errors and log a warning so that an unreachable Redis does
not crash app startup — every call site has a documented fallback path.
"""

from __future__ import annotations

import logging
from typing import Optional

from redis.asyncio import Redis
from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from app.core.config import settings

logger = logging.getLogger(__name__)

redis: Optional[Redis] = None
arq_pool: Optional[ArqRedis] = None


def _arq_redis_settings_from_url(url: str) -> RedisSettings:
    """Parse ``redis://`` or ``rediss://`` into arq's :class:`RedisSettings`."""
    from urllib.parse import urlparse

    parsed = urlparse(url)
    host = parsed.hostname or "localhost"
    port = parsed.port or 6379
    database = int(parsed.path.lstrip("/")) if parsed.path and parsed.path != "/" else 0
    password = parsed.password
    return RedisSettings(
        host=host,
        port=port,
        database=database,
        password=password,
        ssl=parsed.scheme == "rediss",
    )


async def init_redis_clients() -> None:
    """Open both Redis pools. Never raises — degraded mode is acceptable."""
    global redis, arq_pool

    try:
        # Pool sizing notes:
        #  * Phase 1 originally used max_connections=10, sized for a small
        #    number of long-held pub/sub subscribers (SSE) only.
        #  * Phase 2 (feature 021-redis-cache-and-lock) added cache reads on
        #    every authenticated request — each briefly borrows a pool
        #    connection. Combined with the persistent pub/sub subscribers and
        #    occasional uvicorn-reload zombie sockets, 10 connections is too
        #    tight: bursts of concurrent cache GETs starve out the SSE
        #    subscribe path with `ConnectionError: Too many connections`.
        #  * 100 is generous for this app's scale (≤ 500 users) and well
        #    within Redis's own default 10,000 client cap.
        redis = Redis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            max_connections=100,
        )
        await redis.ping()
        logger.info("redis_connected url=%s max_connections=%d", settings.REDIS_URL, 100)
    except Exception as exc:  # noqa: BLE001 — explicit fallback is the goal
        redis = None
        logger.warning(
            "redis_unavailable_at_startup url=%s error=%s",
            settings.REDIS_URL,
            exc,
        )

    try:
        arq_pool = await create_pool(_arq_redis_settings_from_url(settings.ARQ_REDIS_URL))
        logger.info("arq_pool_connected url=%s", settings.ARQ_REDIS_URL)
    except Exception as exc:  # noqa: BLE001
        arq_pool = None
        logger.warning(
            "arq_pool_unavailable_at_startup url=%s error=%s",
            settings.ARQ_REDIS_URL,
            exc,
        )


async def close_redis_clients() -> None:
    """Close both pools cleanly on shutdown."""
    global redis, arq_pool

    if redis is not None:
        try:
            await redis.close()
        except Exception as exc:  # noqa: BLE001
            logger.warning("redis_close_error error=%s", exc)
        redis = None

    if arq_pool is not None:
        try:
            await arq_pool.close()
        except Exception as exc:  # noqa: BLE001
            logger.warning("arq_pool_close_error error=%s", exc)
        arq_pool = None


def get_redis() -> Optional[Redis]:
    """FastAPI dependency returning the shared Redis client (or ``None``)."""
    return redis


def get_arq_pool() -> Optional[ArqRedis]:
    """FastAPI dependency returning the shared arq enqueue pool (or ``None``)."""
    return arq_pool
