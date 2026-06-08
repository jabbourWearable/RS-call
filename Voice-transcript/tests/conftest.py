"""Shared pytest fixtures + test-database wiring.

DB target is switchable (see TESTING.md):
  * Default — use the real DATABASE_URL from .env (current behavior).
  * If TEST_DATABASE_URL is set (CI, or a local .env.test), tests run against
    that throwaway DB instead, and the schema is built via Alembic migrations.

Integration fixtures use FastAPI TestClient (synchronous). Session-scoped
fixtures create test orgs/users once per run using unique UUIDs in names to
avoid cross-run collisions; function-scoped campaign fixtures create/delete per
test for isolation.
"""
import os
import pathlib
import uuid
import warnings
from typing import Optional

import pytest
from dotenv import load_dotenv

# ── Test-database target (switchable) ────────────────────────────────────────
# This block MUST run before app.core.config instantiates Settings(), because
# pydantic-settings reads OS env at import time and OS env wins over the .env
# file. conftest.py is imported by pytest before any test module, so setting
# the env here (above the `from app...` imports) takes effect for the whole run.
load_dotenv(pathlib.Path(__file__).parent.parent / ".env.test", override=False)

_TEST_DB = os.environ.get("TEST_DATABASE_URL")
if _TEST_DB:
    # Redirect the app + Alembic onto the throwaway DB.
    os.environ["DATABASE_URL"] = _TEST_DB

_DB_URL = os.environ.get("DATABASE_URL", "")
_LOCAL_HINTS = ("localhost", "127.0.0.1", "@test-db", "host.docker.internal")
if _DB_URL and not any(h in _DB_URL for h in _LOCAL_HINTS):
    # Visible, non-blocking heads-up so it's never silent that the suite is
    # writing to a remote/cloud database (the real one, until you switch).
    warnings.warn(
        f"⚠️  Tests are running against a NON-LOCAL database: {_DB_URL.split('@')[-1]}. "
        "Set TEST_DATABASE_URL (see .env.test.example) to use a throwaway DB.",
        stacklevel=1,
    )

from fastapi.testclient import TestClient  # noqa: E402 — import after env override
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _schema():
    """Build the schema AND seed the platform admin on a throwaway test DB.

    Runs ONLY when TEST_DATABASE_URL is set, so it can never touch the real
    cloud DB from a test run. We use SQLModel.metadata.create_all rather than
    `alembic upgrade head` because the Alembic chain is NOT a from-scratch
    genesis — the base tables were originally bootstrapped via create_all and
    migrations only layer incremental changes on top (the genesis revision has
    no create_table ops). Importing app.main above already registered every
    model on SQLModel.metadata, so this builds the full current schema.

    All engine use happens here, BEFORE the TestClient starts its own event
    loop; we dispose the pool at the end so the client opens fresh connections
    on its loop (asyncpg connections are loop-bound).
    """
    if os.environ.get("TEST_DATABASE_URL"):
        import asyncio

        from sqlalchemy.ext.asyncio import AsyncSession
        from sqlalchemy.future import select
        from sqlalchemy.orm import sessionmaker
        from sqlmodel import SQLModel

        from app.core.config import settings
        from app.core.security import hash_password
        from app.database import engine
        from app.models.base import Organization, User

        async def _build():
            async with engine.begin() as conn:
                await conn.run_sync(SQLModel.metadata.create_all)

            # Seed the platform admin (email = PLATFORM_ADMIN_EMAIL) with a known
            # password so /sign-in then the platform-admin-gated /register work.
            Session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            admin_email = (settings.PLATFORM_ADMIN_EMAIL or "").strip().lower()
            async with Session() as db:
                existing = (
                    await db.execute(select(User).where(User.email == admin_email))
                ).scalars().first()
                if not existing:
                    org = Organization(org_name=f"PlatformAdminOrg-{uuid.uuid4().hex[:8]}")
                    db.add(org)
                    await db.flush()
                    db.add(User(
                        org_id=org.org_id,
                        email=admin_email,
                        full_name="Platform Admin",
                        hashed_password=hash_password(_PLATFORM_ADMIN_TEST_PASSWORD),
                        role="owner",
                        is_active=True,
                    ))
                    await db.commit()

            await engine.dispose()  # clear the pool so TestClient starts clean

        asyncio.run(_build())
    yield


def pytest_collection_modifyitems(config, items):
    """Auto-mark any test that touches the DB (via these fixtures) as
    `integration`, so a DB-free run is just `pytest -m "not integration"`."""
    db_fixtures = {"client", "org_a", "org_b", "campaign_a", "campaign_b"}
    for item in items:
        if db_fixtures & set(getattr(item, "fixturenames", [])):
            item.add_marker("integration")


@pytest.fixture(autouse=True)
def _isolate_redis(request):
    """Unit tests assume Redis is absent (the cache-aside helper falls through
    to the loader, lock/realtime return their degraded values). But the session
    TestClient starts the app lifespan, which connects to a live local Redis if
    one is running — that global then leaks into later unit tests and makes them
    order-dependent. Null the Redis globals for non-integration tests so they
    stay deterministic regardless of run order; integration tests keep Redis.
    """
    if "integration" in request.keywords:
        yield
        return
    import app.integrations.redis_client as rc
    saved_redis, saved_pool = rc.redis, rc.arq_pool
    rc.redis = None
    rc.arq_pool = None
    try:
        yield
    finally:
        rc.redis, rc.arq_pool = saved_redis, saved_pool


@pytest.fixture(scope="session")
def client(_schema):
    with TestClient(app) as c:
        yield c


# /auth/register is platform-admin gated (feature 032), so integration tests
# must call it with a platform-admin bearer token. On a throwaway DB the _schema
# fixture seeds that admin with this known password; we then sign in for a token.
# On the real cloud DB we can't (the admin already exists with an unknown
# password), so integration tests are skipped — run them with TEST_DATABASE_URL
# pointed at a disposable Postgres.
_PLATFORM_ADMIN_TEST_PASSWORD = "PlatformAdmin123!"


@pytest.fixture(scope="session")
def platform_admin_headers(client):
    """Bearer headers for the platform admin (needed to call /register)."""
    if not os.environ.get("TEST_DATABASE_URL"):
        pytest.skip(
            "Integration tests need a disposable DB — set TEST_DATABASE_URL "
            "(see .env.test.example); the real DB's platform admin password is unknown."
        )
    from app.core.config import settings

    resp = client.post("/api/v1/auth/sign-in", json={
        "email": settings.PLATFORM_ADMIN_EMAIL,
        "password": _PLATFORM_ADMIN_TEST_PASSWORD,
    })
    assert resp.status_code == 200, f"Platform-admin sign-in failed: {resp.text}"
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _register_org(client: TestClient, admin_headers: dict, suffix: str,
                  phone_number: Optional[str] = None) -> dict:
    resp = client.post("/api/v1/auth/register", headers=admin_headers, json={
        "org_name": f"TestOrg-{suffix}",
        "full_name": "Test Owner",
        "email": f"owner-{suffix}@example.com",
        "password": "Password123!",
        "max_phone_numbers": 5,
    })
    assert resp.status_code == 201, f"Register failed: {resp.text}"
    data = resp.json()
    token = data["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    result = {
        "org_id": data["org_id"],
        "token": token,
        "headers": headers,
        "phone_id": None,
        "phone_number": None,
    }
    if phone_number:
        ph = client.post(
            "/api/v1/organizations/phone-numbers",
            json={"phone_number": phone_number, "label": "test"},
            headers=headers,
        )
        assert ph.status_code == 201, f"Phone create failed: {ph.text}"
        result["phone_id"] = ph.json()["phone_id"]
        result["phone_number"] = ph.json()["phone_number"]
    return result


@pytest.fixture(scope="session")
def org_a(client, platform_admin_headers):
    """Primary test org with one phone number."""
    suffix = uuid.uuid4().hex[:10]
    yield _register_org(client, platform_admin_headers, f"A-{suffix}", phone_number="+972500000001")


@pytest.fixture(scope="session")
def org_b(client, platform_admin_headers):
    """Secondary test org for cross-tenant validation tests."""
    suffix = uuid.uuid4().hex[:10]
    yield _register_org(client, platform_admin_headers, f"B-{suffix}")


@pytest.fixture
def campaign_a(client, org_a):
    """Campaign in org_a — created fresh, deleted after each test."""
    name = f"Camp-{uuid.uuid4().hex[:8]}"
    resp = client.post("/api/v1/campaigns/", json={"name": name}, headers=org_a["headers"])
    assert resp.status_code == 201, f"Campaign create failed: {resp.text}"
    campaign = resp.json()
    yield campaign
    client.delete(f"/api/v1/campaigns/{campaign['campaign_id']}", headers=org_a["headers"])


@pytest.fixture
def campaign_b(client, org_b):
    """Campaign in org_b — created fresh, deleted after each test."""
    name = f"Camp-{uuid.uuid4().hex[:8]}"
    resp = client.post("/api/v1/campaigns/", json={"name": name}, headers=org_b["headers"])
    assert resp.status_code == 201, f"Campaign create failed: {resp.text}"
    campaign = resp.json()
    yield campaign
    client.delete(f"/api/v1/campaigns/{campaign['campaign_id']}", headers=org_b["headers"])
