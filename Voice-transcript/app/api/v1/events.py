"""Live event stream + Redis health probe (feature 020-redis-integration, Phase 1).

Endpoints:
  * ``GET /api/v1/events/stream`` — authenticated Server-Sent-Events stream
    of :class:`LiveCallEvent` messages on the user's org channel.
  * ``GET /api/v1/health/redis`` — admin-only Redis reachability probe.

Both are documented in ``specs/020-redis-integration/contracts/``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import AsyncIterator, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sse_starlette.sse import EventSourceResponse, ServerSentEvent

from app.core.dependencies import get_current_user, require_admin
from app.core.security import decode_access_token
from app.integrations import redis_client
from app.models.base import User
from app.services.realtime_service import channel_name

logger = logging.getLogger(__name__)

router = APIRouter(prefix="", tags=["Events"])

_HEARTBEAT_INTERVAL_S = 15
_TOKEN_RECHECK_INTERVAL_S = 60

_bearer = HTTPBearer(auto_error=False)


async def _event_generator(
    request: Request,
    user_org_id: str,
    user_id: str,
    token: str,
) -> AsyncIterator[ServerSentEvent]:
    """Yield SSE frames forwarded from the user's org pub/sub channel.

    Loop responsibilities:
      * Forward incoming pub/sub messages as SSE frames (filtered by org_id
        as a defense-in-depth check).
      * Emit a comment heartbeat every 15 seconds so proxies don't time out.
      * Re-validate the bearer token every 60 seconds; emit a final
        ``terminated`` frame and exit if the token has expired or is invalid.
      * Exit cleanly on client disconnect.
    """
    redis = redis_client.redis
    if redis is None:
        # No Redis — return 503 to the client. The frontend should back off
        # and rely on its polling backstops while Redis recovers.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "redis_unavailable", "detail": "live event channel temporarily unavailable"},
        )

    pubsub = redis.pubsub()
    channel = channel_name(user_org_id)
    await pubsub.subscribe(channel)
    logger.info("sse_open user_id=%s org_id=%s channel=%s", user_id, user_org_id, channel)

    last_heartbeat = time.monotonic()
    last_token_check = time.monotonic()

    try:
        while True:
            if await request.is_disconnected():
                logger.info(
                    "sse_close user_id=%s org_id=%s reason=disconnect",
                    user_id, user_org_id,
                )
                break

            # Periodic token re-validation (FR-008a / clarification Q2).
            now = time.monotonic()
            if now - last_token_check >= _TOKEN_RECHECK_INTERVAL_S:
                last_token_check = now
                try:
                    decode_access_token(token)
                except JWTError:
                    logger.info(
                        "sse_close user_id=%s org_id=%s reason=auth_expired",
                        user_id, user_org_id,
                    )
                    yield ServerSentEvent(
                        event="terminated",
                        data=json.dumps({"reason": "auth_expired"}),
                    )
                    break

            # Pull next message with a short timeout so we can also send
            # heartbeats and re-check auth without waiting forever.
            message = await pubsub.get_message(
                ignore_subscribe_messages=True,
                timeout=1.0,
            )

            if message is None:
                # No event — emit a heartbeat if it's time.
                if time.monotonic() - last_heartbeat >= _HEARTBEAT_INTERVAL_S:
                    last_heartbeat = time.monotonic()
                    yield ServerSentEvent(comment="keep-alive")
                continue

            data = message.get("data")
            if not data:
                continue

            # Per-org isolation defense in depth (FR-012, SC-007).
            try:
                payload = json.loads(data)
            except (TypeError, ValueError):
                logger.warning("sse_drop_unparseable_payload org_id=%s", user_org_id)
                continue
            payload_org = payload.get("org_id")
            if payload_org != user_org_id:
                logger.warning(
                    "cross_org_event_dropped expected=%s actual=%s",
                    user_org_id, payload_org,
                )
                continue

            yield ServerSentEvent(
                event=payload.get("type", "message"),
                id=payload.get("emitted_at"),
                data=data,
            )
            last_heartbeat = time.monotonic()
    except asyncio.CancelledError:
        logger.info(
            "sse_close user_id=%s org_id=%s reason=cancelled",
            user_id, user_org_id,
        )
        raise
    finally:
        try:
            await pubsub.unsubscribe(channel)
            await pubsub.close()
        except Exception as exc:  # noqa: BLE001
            logger.warning("sse_unsubscribe_error org_id=%s error=%s", user_org_id, exc)


@router.get("/events/stream", summary="Live event stream (SSE) for the authenticated user's org")
async def events_stream(
    request: Request,
    current_user: User = Depends(get_current_user),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> EventSourceResponse:
    if redis_client.redis is None:
        # Fail fast with 503 rather than opening the stream and immediately
        # closing it.
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "error": "redis_unavailable",
                "detail": "live event channel temporarily unavailable",
            },
        )

    # `get_current_user` already validated; reuse the same token for the
    # periodic re-validation loop inside the generator.
    token = credentials.credentials if credentials else ""

    return EventSourceResponse(
        _event_generator(
            request=request,
            user_org_id=str(current_user.org_id),
            user_id=str(current_user.user_id),
            token=token,
        ),
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
        ping=_HEARTBEAT_INTERVAL_S,
    )


@router.get(
    "/health/redis",
    summary="Admin probe — is Redis reachable from this backend instance?",
)
async def health_redis(_admin: User = Depends(require_admin)) -> dict:
    redis = redis_client.redis
    if redis is None:
        return {
            "healthy": False,
            "latency_ms": None,
            "error": "RedisUnavailable: client pool not initialized",
        }
    try:
        t0 = time.monotonic()
        await asyncio.wait_for(redis.ping(), timeout=0.5)
        latency_ms = round((time.monotonic() - t0) * 1000, 1)
        return {"healthy": True, "latency_ms": latency_ms}
    except Exception as exc:  # noqa: BLE001
        return {
            "healthy": False,
            "latency_ms": None,
            "error": f"{type(exc).__name__}: {exc}",
        }
