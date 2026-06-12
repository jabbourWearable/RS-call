import logging
import sys
import uvicorn
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.openapi.utils import get_openapi
from redis.exceptions import RedisError
import os

from app.api.v1 import calls, auth, campaigns, leads, lead_management, calls_test, dashboard, contacts, org_phone_numbers, billing, events, admin, scheduled_meetings
from app.core.config import settings
from app.integrations import redis_client
from app.integrations.redis_client import init_redis_clients, close_redis_clients

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: connect Redis + arq pool. Never raises; degraded mode is allowed
    # in single-process operation.
    await init_redis_clients()

    # ── Multi-process startup guard (feature 021-redis-cache-and-lock, FR-015a)
    # When WORKERS>1, Redis being unreachable at boot would silently degrade us
    # to unsafe single-writer behavior across multiple processes. Refuse to
    # start loudly so the supervisor surfaces the failure visibly.
    if settings.WORKERS > 1:
        try:
            if redis_client.redis is None:
                raise RedisError("redis client not initialized")
            await redis_client.redis.ping()
        except (RedisError, Exception) as exc:  # noqa: BLE001 — intentional broad catch
            logger.critical(
                "redis_unreachable_at_boot=true workers=%d action=refuse_to_start error=%r",
                settings.WORKERS, exc,
            )
            await close_redis_clients()
            sys.exit(1)

    yield
    # Shutdown: close both pools cleanly.
    await close_redis_clients()


app = FastAPI(
    title="Kolligent - Voice Intelligence",
    description="S3 Upload, AWS Transcribe, and PostgreSQL Storage",
    version="1.0.0",
    lifespan=lifespan,
)


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
    )
    # Add Bearer token + Cookie security schemes
    schema.setdefault("components", {}).setdefault("securitySchemes", {}).update({
        "BearerAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
        },
        "CookieAuth": {
            "type": "apiKey",
            "in": "cookie",
            "name": "access_token",
        },
    })
    # Apply both schemes globally to all endpoints
    for path in schema.get("paths", {}).values():
        for operation in path.values():
            operation.setdefault("security", [
                {"BearerAuth": []},
                {"CookieAuth": []},
            ])
    app.openapi_schema = schema
    return schema


app.openapi = custom_openapi

# ── CORS ──────────────────────────────────────────────────────────
# NOTE: allow_origins cannot be ["*"] when allow_credentials=True.
# Add your frontend origin(s) here (e.g. "http://localhost:3000")
ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://localhost:4200",
    "http://localhost:5173",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:4200",
    "http://127.0.0.1:5173",
    "https://app.kolligent.com",   # production app
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ───────────────────────────────────────────────────────
app.include_router(auth.router,            prefix="/api/v1")
app.include_router(calls.router,           prefix="/api/v1")
# ── Test-only tooling router (CR-1 security hotfix) ────────────────
# calls_test.router exposes raw call / transcription / AI endpoints — most of
# them UNAUTHENTICATED — that can place real outbound PSTN calls and dump any
# tenant's transcripts. It is a local development aid only and must never be
# reachable in a deployed environment. Register it ONLY in development so the
# routes are absent from the router table / OpenAPI schema everywhere else.
# `is_dev` is true only when ENV is explicitly "dev"; an unset/empty/unknown ENV
# resolves to prod (see app/core/config.py), so this fails closed.
if settings.is_dev:
    app.include_router(calls_test.router,  prefix="/api/v1")
app.include_router(campaigns.router,       prefix="/api/v1")
app.include_router(leads.router,           prefix="/api/v1")
app.include_router(lead_management.router, prefix="/api/v1")
app.include_router(dashboard.router,       prefix="/api/v1")
app.include_router(contacts.router,        prefix="/api/v1")
app.include_router(org_phone_numbers.router, prefix="/api/v1")
app.include_router(billing.router,           prefix="/api/v1")
app.include_router(events.router,            prefix="/api/v1")
app.include_router(admin.router,             prefix="/api/v1")
app.include_router(scheduled_meetings.router, prefix="/api/v1")


# ── Root ──────────────────────────────────────────────────────────
@app.get("/")
async def root():
    return {
        "message": "API is active.",
        "docs": "/docs"
    }


@app.get("/health")
async def health():
    return {"status": "ok"}


# ── Browser Call Test Page ────────────────────────────────────────
@app.get("/test-call")
async def test_call_page():
    """
    Serves the browser-based call test HTML page.
    Open http://127.0.0.1:8000/test-call in Chrome to test.
    """
    base_dir = os.path.dirname(os.path.abspath(__file__))
    return FileResponse(os.path.join(base_dir, "test_browser_call.html"))


@app.get("/test-roll")
async def test_roll_page():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    return FileResponse(os.path.join(base_dir, "test_roll.html"))

@app.get("/agent")
async def agent_console():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    return FileResponse(os.path.join(base_dir, "agent_console.html"))

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
