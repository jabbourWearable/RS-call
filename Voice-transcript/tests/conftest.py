"""Shared pytest fixtures for campaign endpoint integration tests.

Uses FastAPI TestClient (synchronous) backed by the real dev database.

Auth model (feature 032-subscription-plan-tiers): every org's OWNER is an
auto-created platform alias account (`system+<slug>@<domain>`, password =
PLATFORM_OWNER_PASSWORD), and the registered customer is *never* owner — they
are admin/member/viewer. `/auth/register` itself is gated behind the platform
admin, so fixtures first sign in as the platform admin to bootstrap an org,
then derive both an OWNER token (the alias) and a NON-OWNER token (the
customer) for that org. This keeps the older campaign tests working (they use
the customer/admin `headers`) while giving feature 035 the owner-vs-non-owner
pair it needs for prompt gating.

Session-scoped fixtures create test orgs once per run using unique UUIDs in
names to avoid cross-run collisions. Function-scoped campaign fixtures
create/delete per test for isolation.
"""
import re
import uuid
from typing import Optional

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.core.config import settings


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def _sign_in(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/api/v1/auth/sign-in", json={"email": email, "password": password})
    assert resp.status_code == 200, f"Sign-in failed for {email}: {resp.text}"
    return resp.json()["access_token"]


def _owner_alias_email(org_name: str) -> str:
    """Mirror the owner-alias derivation in AuthService.register (feature 032).

    Org names here are unique per run, so the collision-suffix loop in the
    service never fires and the alias is deterministic.
    """
    base = (settings.PLATFORM_ADMIN_EMAIL or "").lower()
    local, _, domain = base.partition("@")
    slug = re.sub(r"[^a-z0-9]+", "", org_name.lower())[:30] or "org"
    return f"{local}+{slug}@{domain}"


@pytest.fixture(scope="session")
def platform_headers(client) -> dict:
    """Auth headers for the platform admin (the only identity allowed to register orgs)."""
    token = _sign_in(client, settings.PLATFORM_ADMIN_EMAIL, settings.PLATFORM_OWNER_PASSWORD)
    return {"Authorization": f"Bearer {token}"}


def _register_org(
    client: TestClient,
    platform_headers: dict,
    suffix: str,
    phone_number: Optional[str] = None,
    customer_role: str = "admin",
) -> dict:
    org_name = f"TestOrg-{suffix}"
    cust_email = f"cust-{suffix}@example.com".lower()
    cust_password = "Password123!"

    resp = client.post("/api/v1/auth/register", headers=platform_headers, json={
        "org_name": org_name,
        "full_name": "Test Customer",
        "email": cust_email,
        "password": cust_password,
        "max_phone_numbers": 5,
        "role": customer_role,
    })
    assert resp.status_code == 201, f"Register failed: {resp.text}"
    data = resp.json()
    org_id = data["org_id"]

    # Non-owner (customer) token — admin by default. Older campaign tests use this.
    cust_token = _sign_in(client, cust_email, cust_password)
    cust_headers = {"Authorization": f"Bearer {cust_token}"}

    # Owner alias token — the platform-controlled owner of this org.
    owner_email = _owner_alias_email(org_name)
    owner_token = _sign_in(client, owner_email, settings.PLATFORM_OWNER_PASSWORD)
    owner_headers = {"Authorization": f"Bearer {owner_token}"}

    result = {
        "org_id": org_id,
        "token": cust_token,
        "headers": cust_headers,            # non-owner (admin) — default for existing tests
        "owner_token": owner_token,
        "owner_headers": owner_headers,
        "nonowner_headers": cust_headers,   # explicit alias for clarity in gating tests
        "customer_email": cust_email,
        "customer_password": cust_password,
        "owner_email": owner_email,
        "phone_id": None,
        "phone_number": None,
    }
    if phone_number:
        ph = client.post(
            "/api/v1/organizations/phone-numbers",
            json={"phone_number": phone_number, "label": "test"},
            headers=cust_headers,           # require_admin — customer is admin
        )
        assert ph.status_code == 201, f"Phone create failed: {ph.text}"
        result["phone_id"] = ph.json()["phone_id"]
        result["phone_number"] = ph.json()["phone_number"]
    return result


@pytest.fixture(scope="session")
def org_a(client, platform_headers):
    """Primary test org with one phone number (owner + non-owner tokens)."""
    suffix = uuid.uuid4().hex[:10]
    yield _register_org(client, platform_headers, f"A-{suffix}", phone_number="+972500000001")


@pytest.fixture(scope="session")
def org_b(client, platform_headers):
    """Secondary test org for cross-tenant validation tests."""
    suffix = uuid.uuid4().hex[:10]
    yield _register_org(client, platform_headers, f"B-{suffix}")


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
