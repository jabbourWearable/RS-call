"""Integration tests for the Real-Estate briefing branch (feature 036).

Basic sync integration tests via FastAPI TestClient on the dev DB, per project
testing preference. Groq (`LLMClient.complete`) and the govmap client
(`realestate_deals.fetch_comparable_deals`) are monkey-patched so neither Groq
nor the network is ever hit.

NOTE: `LLMClient.complete` is an instance method, so the patched replacement
takes a leading `_self` argument (monkeypatch sets a function on the class,
which binds as a method).

Coverage:
  US1  T012  RE org + lead with property → RE prompt + market block
  US1  T012  Agency/Other org unchanged (no external call, default prompt)
  US1  T012  campaign override wins for RE org, block still injected (FR-020)
  US3  T012  briefings available on Free while minutes remain (feature 036 change)
  US2  T016  RE org + no property → no fetch, no-property note
  US2  T016  RE org + govmap failure/empty → degrades, "unavailable" note
"""
import uuid

import pytest

from app.integrations import realestate_deals
from app.integrations.llm_client import LLMClient
from app.services import lead_briefing_service

FAKE = "תקציר לדוגמה עבור בדיקה."

_SAMPLE_DEALS = [
    {"City": "חיפה", "Street": "ארלוזורוב", "House #": "5", "Price (ILS)": 1850000,
     "Rooms": 4, "Floor": 3, "Sqm": 95, "Type": "דירה", "Date": "2025-11-02"},
]


# ── helpers ──────────────────────────────────────────────────────────────────

def _register(client, admin_headers, *, plan="pro"):
    # /register is platform-admin gated (feature 032) — pass the admin token.
    suffix = uuid.uuid4().hex[:10]
    resp = client.post("/api/v1/auth/register", headers=admin_headers, json={
        "org_name": f"REOrg-{suffix}",
        "plan": plan,
        "full_name": "RE Owner",
        "email": f"re-{suffix}@example.com",
        "password": "Password123!",
        "max_phone_numbers": 5,
    })
    assert resp.status_code == 201, resp.text
    data = resp.json()
    return {"org_id": data["org_id"], "headers": {"Authorization": f"Bearer {data['access_token']}"}}


def _set_bus_type(client, headers, value):
    resp = client.patch("/api/v1/organizations/settings", json={"bus_type": value}, headers=headers)
    assert resp.status_code == 200, resp.text


def _make_campaign(client, headers):
    resp = client.post("/api/v1/campaigns/", json={"name": f"C-{uuid.uuid4().hex[:8]}"}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["campaign_id"]


def _make_lead(client, headers, campaign_id, extra_data):
    phone = f"+97255{uuid.uuid4().int % 10_000_000:07d}"
    resp = client.post(
        f"/api/v1/leads/{campaign_id}/create",
        json={"phone_number": phone, "name": "בעל נכס", "extra_data": extra_data},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["lead_id"]


def _unique_city():
    # Unique per test so the location-keyed comparables cache never reuses a
    # prior entry (Redis may be live under TestClient).
    return f"חיפה-{uuid.uuid4().hex[:6]}"


async def _fetch_sample(query, **kwargs):
    return _SAMPLE_DEALS


async def _fetch_empty(query, **kwargs):
    return []


def _capturing_complete(captured: dict):
    """Build a patched LLMClient.complete that records prompts and returns FAKE.
    Leading `_self` because the function binds as an instance method."""
    def _complete(_self, system_prompt, user_prompt, **_):
        captured["system"] = system_prompt
        captured["user"] = user_prompt
        return FAKE
    return _complete


# ── US1 ──────────────────────────────────────────────────────────────────────

def test_realestate_with_property_uses_market_block(client, platform_admin_headers, monkeypatch):
    org = _register(client, platform_admin_headers)
    _set_bus_type(client, org["headers"], "real_estate")
    cid = _make_campaign(client, org["headers"])
    lid = _make_lead(client, org["headers"], cid, {"עיר": _unique_city(), "רחוב": "ארלוזורוב", "חדרים": 4})

    captured: dict = {}
    monkeypatch.setattr(realestate_deals, "fetch_comparable_deals", _fetch_sample)
    monkeypatch.setattr(LLMClient, "complete", _capturing_complete(captured))

    resp = client.post(f"/api/v1/leads/{lid}/briefing", headers=org["headers"])
    assert resp.status_code == 201, resp.text
    assert resp.json()["prompt_version"] == "realestate-default-v1"
    assert captured["system"] == lead_briefing_service.DEFAULT_REALESTATE_BRIEFING_PROMPT
    assert "עסקאות נדל" in captured["user"]      # market block header
    assert "1850000" in captured["user"]          # a real deal figure was injected

    client.delete(f"/api/v1/leads/{cid}/{lid}", headers=org["headers"])


def test_agency_org_unchanged(client, platform_admin_headers, monkeypatch):
    org = _register(client, platform_admin_headers)
    _set_bus_type(client, org["headers"], "agency")
    cid = _make_campaign(client, org["headers"])
    lid = _make_lead(client, org["headers"], cid, {"עיר": _unique_city(), "רחוב": "ארלוזורוב"})

    fetch_calls = {"n": 0}

    async def _counting_fetch(query, **kwargs):
        fetch_calls["n"] += 1
        return _SAMPLE_DEALS

    captured: dict = {}
    monkeypatch.setattr(realestate_deals, "fetch_comparable_deals", _counting_fetch)
    monkeypatch.setattr(LLMClient, "complete", _capturing_complete(captured))

    resp = client.post(f"/api/v1/leads/{lid}/briefing", headers=org["headers"])
    assert resp.status_code == 201, resp.text
    assert resp.json()["prompt_version"] == "default-v1"
    assert captured["system"] == lead_briefing_service.DEFAULT_BRIEFING_PROMPT
    assert fetch_calls["n"] == 0  # Agency org never calls the market source

    client.delete(f"/api/v1/leads/{cid}/{lid}", headers=org["headers"])


def test_campaign_override_wins_and_block_injected(client, platform_admin_headers, monkeypatch):
    org = _register(client, platform_admin_headers)
    _set_bus_type(client, org["headers"], "real_estate")
    cid = _make_campaign(client, org["headers"])
    custom = "פרומפט מותאם לקמפיין: התמקד בתקציב."
    patch_resp = client.patch(
        f"/api/v1/campaigns/{cid}/settings",
        json={"briefing_prompt_override": custom},
        headers=org["headers"],
    )
    assert patch_resp.status_code == 200, patch_resp.text
    lid = _make_lead(client, org["headers"], cid, {"עיר": _unique_city(), "רחוב": "ארלוזורוב"})

    captured: dict = {}
    monkeypatch.setattr(realestate_deals, "fetch_comparable_deals", _fetch_sample)
    monkeypatch.setattr(LLMClient, "complete", _capturing_complete(captured))

    resp = client.post(f"/api/v1/leads/{lid}/briefing", headers=org["headers"])
    assert resp.status_code == 201, resp.text
    assert resp.json()["prompt_version"] == "campaign-custom"
    assert captured["system"] == custom                 # override wins
    assert "1850000" in captured["user"]                # block still injected (FR-020)

    client.delete(f"/api/v1/leads/{cid}/{lid}", headers=org["headers"])


def test_free_plan_with_minutes_allowed(client, platform_admin_headers, monkeypatch):
    """Feature 036 change: briefings are available on Free while the org still
    has free calling minutes (a fresh org has used 0 of its 30)."""
    org = _register(client, platform_admin_headers, plan="free")
    _set_bus_type(client, org["headers"], "real_estate")
    cid = _make_campaign(client, org["headers"])
    lid = _make_lead(client, org["headers"], cid, {"עיר": _unique_city(), "רחוב": "ארלוזורוב"})

    captured: dict = {}
    monkeypatch.setattr(realestate_deals, "fetch_comparable_deals", _fetch_sample)
    monkeypatch.setattr(LLMClient, "complete", _capturing_complete(captured))

    resp = client.post(f"/api/v1/leads/{lid}/briefing", headers=org["headers"])
    assert resp.status_code == 201, resp.text   # Free + minutes remaining → allowed

    client.delete(f"/api/v1/leads/{cid}/{lid}", headers=org["headers"])


# ── US2 (no-property + degrade) — T016 ───────────────────────────────────────

def test_realestate_no_property_skips_fetch(client, platform_admin_headers, monkeypatch):
    org = _register(client, platform_admin_headers)
    _set_bus_type(client, org["headers"], "real_estate")
    cid = _make_campaign(client, org["headers"])
    lid = _make_lead(client, org["headers"], cid, {"חדרים": 3, "תקציב": 6500})  # no location

    fetch_calls = {"n": 0}

    async def _counting_fetch(query, **kwargs):
        fetch_calls["n"] += 1
        return _SAMPLE_DEALS

    captured: dict = {}
    monkeypatch.setattr(realestate_deals, "fetch_comparable_deals", _counting_fetch)
    monkeypatch.setattr(LLMClient, "complete", _capturing_complete(captured))

    resp = client.post(f"/api/v1/leads/{lid}/briefing", headers=org["headers"])
    assert resp.status_code == 201, resp.text
    assert resp.json()["prompt_version"] == "realestate-default-v1"
    assert fetch_calls["n"] == 0                         # no location → no external call
    assert "לא זוהה נכס" in captured["user"]             # explicit no-property note

    client.delete(f"/api/v1/leads/{cid}/{lid}", headers=org["headers"])


def test_realestate_degrades_when_no_deals(client, platform_admin_headers, monkeypatch):
    org = _register(client, platform_admin_headers)
    _set_bus_type(client, org["headers"], "real_estate")
    cid = _make_campaign(client, org["headers"])
    lid = _make_lead(client, org["headers"], cid, {"עיר": _unique_city(), "רחוב": "ארלוזורוב"})

    captured: dict = {}
    monkeypatch.setattr(realestate_deals, "fetch_comparable_deals", _fetch_empty)
    monkeypatch.setattr(LLMClient, "complete", _capturing_complete(captured))

    resp = client.post(f"/api/v1/leads/{lid}/briefing", headers=org["headers"])
    assert resp.status_code == 201, resp.text  # still a usable briefing, no hard failure
    assert "לא נמצאו" in captured["user"]        # "no comparable data available" note

    client.delete(f"/api/v1/leads/{cid}/{lid}", headers=org["headers"])
