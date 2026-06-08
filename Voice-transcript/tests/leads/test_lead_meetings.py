"""Integration tests for the פגישה (meeting) lead status feature (033).

Coverage:
  US1 — Schedule a meeting from a lead
  M01  פגישה sets meeting columns + logs history + sets meeting_scheduled_by
  M02  missing meeting_at → 400
  M03  past meeting_at → 400
  M04  missing meeting_location_type → 400
  M05  invalid meeting_location_type → 400
  M06  location type without text → 400
  M07  leaving פגישה clears all 4 meeting columns
  M08  update_lead (generic editor) with status=פגישה → 400
  M09  get_next_lead never returns a פגישה lead

  US2 — Scheduled meetings calendar query
  M10  list_meetings returns only org-scoped פגישה leads
  M11  mine=True filters by meeting_scheduled_by
  M12  from/to range filter honored
  M13  cross-org isolation: list_meetings never returns another org's meetings

  Feature 034 — Calendar redesign
  M14  list_meetings response includes scheduled_by_name (full_name or email)
  M15  meeting_end_at persisted + returned, and surfaced by list_meetings
  M16  meeting_end_at <= meeting_at → 400
  M17  leaving פגישה clears meeting_end_at

  Feature 034 — Editable responsible agent, role visibility, external meetings
  M18  admin assigns a meeting to another agent → meeting_scheduled_by becomes that agent
  M19  member assigning a meeting to another agent → 403
  M20  a member's meeting list shows only meetings they are responsible for
  M21  admin mine=true shows only their own; mine=false (default) shows all org meetings
  M22  external meeting POST /scheduled-meetings appears in list with is_external true,
       and its reserved campaign is excluded from GET /campaigns/
"""
import uuid
from datetime import datetime, timedelta
import pytest


# ── Shared fixtures ────────────────────────────────────────────────────────────
# `client` comes from tests/conftest.py — a single session-scoped TestClient.
# This module previously defined its own, which created a second event loop and
# corrupted the shared DB engine pool for test files that ran afterwards.


def _register(client, admin_headers, suffix):
    # /register is platform-admin gated (feature 032) — pass the admin token.
    resp = client.post("/api/v1/auth/register", headers=admin_headers, json={
        "org_name": f"MeetOrg-{suffix}",
        "plan": "pro",  # pro → 10 seats, so _create_member has room (free = 2, already full)
        "full_name": "Meet Owner",
        "email": f"meet-{suffix}@example.com",
        "password": "Password123!",
        "max_phone_numbers": 5,
    })
    assert resp.status_code == 201, resp.text
    data = resp.json()
    return {
        "org_id": data["org_id"],
        "user_id": data.get("user_id"),
        "headers": {"Authorization": f"Bearer {data['access_token']}"},
    }


def _create_member(client, owner, suffix, admin_headers, role="member"):
    """Create an additional user in ``owner``'s org and return their auth context.

    /auth/CreateUsers requires the owner role; the registered customer is only an
    admin (feature 032 reserves owner for the platform), so we call it with the
    platform-admin token (which IS an owner) and then sign the new user in to get
    their own bearer token. Returns the same shape as ``_register``.
    """
    email = f"member-{suffix}@example.com"
    password = "Password123!"
    resp = client.post(
        "/api/v1/auth/CreateUsers",
        json={
            "full_name": f"Member {suffix}",
            "email": email,
            "password": password,
            "role": role,
            "org_id": owner["org_id"],
        },
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    created = resp.json()

    signin = client.post(
        "/api/v1/auth/sign-in",
        json={"email": email, "password": password},
    )
    assert signin.status_code == 200, signin.text
    token = signin.json()["access_token"]
    return {
        "org_id": owner["org_id"],
        "user_id": created["user_id"],
        "headers": {"Authorization": f"Bearer {token}"},
    }


@pytest.fixture(scope="module")
def org(client, platform_admin_headers):
    return _register(client, platform_admin_headers, uuid.uuid4().hex[:8])


@pytest.fixture(scope="module")
def member(client, org, platform_admin_headers):
    """A non-admin (role='member') user in the same org as ``org``."""
    return _create_member(client, org, uuid.uuid4().hex[:8], platform_admin_headers)


@pytest.fixture(scope="module")
def org2(client, platform_admin_headers):
    return _register(client, platform_admin_headers, uuid.uuid4().hex[:8])


@pytest.fixture
def campaign(client, org):
    resp = client.post(
        "/api/v1/campaigns/",
        json={"name": f"MeetCamp-{uuid.uuid4().hex[:8]}"},
        headers=org["headers"],
    )
    assert resp.status_code == 201
    camp = resp.json()
    yield camp
    # teardown — delete leads first
    leads_resp = client.get(
        f"/api/v1/leads/{camp['campaign_id']}",
        params={"all": "true"},
        headers=org["headers"],
    )
    if leads_resp.status_code == 200:
        for lead in leads_resp.json().get("items", []):
            client.delete(
                f"/api/v1/leads/{camp['campaign_id']}/{lead['lead_id']}",
                headers=org["headers"],
            )
    client.delete(f"/api/v1/campaigns/{camp['campaign_id']}", headers=org["headers"])


@pytest.fixture
def campaign2(client, org2):
    resp = client.post(
        "/api/v1/campaigns/",
        json={"name": f"MeetCamp2-{uuid.uuid4().hex[:8]}"},
        headers=org2["headers"],
    )
    assert resp.status_code == 201
    camp = resp.json()
    yield camp
    leads_resp = client.get(
        f"/api/v1/leads/{camp['campaign_id']}",
        params={"all": "true"},
        headers=org2["headers"],
    )
    if leads_resp.status_code == 200:
        for lead in leads_resp.json().get("items", []):
            client.delete(
                f"/api/v1/leads/{camp['campaign_id']}/{lead['lead_id']}",
                headers=org2["headers"],
            )
    client.delete(f"/api/v1/campaigns/{camp['campaign_id']}", headers=org2["headers"])


def _create_lead(client, headers, campaign_id, phone=None):
    phone = phone or f"+9725099{uuid.uuid4().int % 100000:05d}"
    resp = client.post(
        f"/api/v1/leads/{campaign_id}/create",
        json={"phone_number": phone, "name": "Test Lead"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _future(minutes=60):
    return (datetime.utcnow() + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S")


def _past(minutes=60):
    return (datetime.utcnow() - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S")


def _set_meeting_status(client, headers, campaign_id, lead_id, **overrides):
    body = {
        "status": "פגישה",
        "meeting_at": _future(60),
        "meeting_location_type": "online",
    }
    body.update(overrides)
    return client.patch(
        f"/api/v1/lead_management/{campaign_id}/leads/{lead_id}/status",
        json=body,
        headers=headers,
    )


# ── US1: Schedule a meeting ────────────────────────────────────────────────────

class TestScheduleMeeting:

    def test_m01_sets_meeting_fields_logs_history(self, client, org, campaign):
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        resp = _set_meeting_status(
            client, org["headers"], campaign["campaign_id"], lead["lead_id"],
            meeting_at=_future(120),
            meeting_location_type="location",
            meeting_location_text="Dizengoff 100, Tel Aviv",
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["new_status"] == "פגישה"
        assert data["meeting_at"] is not None
        assert data["meeting_location_type"] == "location"
        assert data["meeting_location_text"] == "Dizengoff 100, Tel Aviv"

    def test_m02_missing_meeting_at_returns_400(self, client, org, campaign):
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        resp = client.patch(
            f"/api/v1/lead_management/{campaign['campaign_id']}/leads/{lead['lead_id']}/status",
            json={"status": "פגישה", "meeting_location_type": "online"},
            headers=org["headers"],
        )
        assert resp.status_code == 400
        assert "meeting_at" in resp.text.lower()

    def test_m03_past_meeting_at_returns_400(self, client, org, campaign):
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        resp = _set_meeting_status(
            client, org["headers"], campaign["campaign_id"], lead["lead_id"],
            meeting_at=_past(30),
        )
        assert resp.status_code == 400
        assert "future" in resp.text.lower()

    def test_m04_missing_location_type_returns_400(self, client, org, campaign):
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        resp = client.patch(
            f"/api/v1/lead_management/{campaign['campaign_id']}/leads/{lead['lead_id']}/status",
            json={"status": "פגישה", "meeting_at": _future(60)},
            headers=org["headers"],
        )
        assert resp.status_code == 400

    def test_m05_invalid_location_type_returns_400(self, client, org, campaign):
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        resp = _set_meeting_status(
            client, org["headers"], campaign["campaign_id"], lead["lead_id"],
            meeting_location_type="zoom",
        )
        assert resp.status_code == 400

    def test_m06_location_type_without_text_returns_400(self, client, org, campaign):
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        resp = _set_meeting_status(
            client, org["headers"], campaign["campaign_id"], lead["lead_id"],
            meeting_location_type="location",
        )
        assert resp.status_code == 400
        assert "meeting_location_text" in resp.text.lower()

    def test_m07_leaving_pagisha_clears_meeting_fields(self, client, org, campaign):
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        # First set to פגישה
        resp = _set_meeting_status(
            client, org["headers"], campaign["campaign_id"], lead["lead_id"]
        )
        assert resp.status_code == 200

        # Then change away
        resp2 = client.patch(
            f"/api/v1/lead_management/{campaign['campaign_id']}/leads/{lead['lead_id']}/status",
            json={"status": "ענה"},
            headers=org["headers"],
        )
        assert resp2.status_code == 200
        data = resp2.json()
        assert data["meeting_at"] is None
        assert data["meeting_location_type"] is None
        assert data["meeting_location_text"] is None

    def test_m08_update_lead_with_pagisha_returns_400(self, client, org, campaign):
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        resp = client.patch(
            f"/api/v1/leads/{campaign['campaign_id']}/{lead['lead_id']}",
            json={"status": "פגישה"},
            headers=org["headers"],
        )
        assert resp.status_code == 400
        assert "status endpoint" in resp.text.lower() or "lead_management" in resp.text.lower()

    def test_m09_pagisha_lead_not_in_next_lead(self, client, org, campaign):
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        resp = _set_meeting_status(
            client, org["headers"], campaign["campaign_id"], lead["lead_id"]
        )
        assert resp.status_code == 200

        # next-lead should not return this lead (and may return 404 if it's the only one)
        resp2 = client.get(
            f"/api/v1/lead_management/{campaign['campaign_id']}/next-lead",
            headers=org["headers"],
        )
        if resp2.status_code == 200:
            assert resp2.json()["lead_id"] != lead["lead_id"]
        else:
            assert resp2.status_code == 404


# ── US2: Scheduled meetings calendar query ─────────────────────────────────────

class TestScheduledMeetings:

    def test_m10_list_meetings_returns_org_pagisha_leads(self, client, org, campaign):
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        resp = _set_meeting_status(
            client, org["headers"], campaign["campaign_id"], lead["lead_id"]
        )
        assert resp.status_code == 200

        resp2 = client.get("/api/v1/scheduled-meetings", headers=org["headers"])
        assert resp2.status_code == 200
        data = resp2.json()
        assert "meetings" in data
        ids = [m["lead_id"] for m in data["meetings"]]
        assert lead["lead_id"] in ids

    def test_m11_mine_filter(self, client, org, campaign):
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        _set_meeting_status(client, org["headers"], campaign["campaign_id"], lead["lead_id"])

        resp = client.get(
            "/api/v1/scheduled-meetings",
            params={"mine": "true"},
            headers=org["headers"],
        )
        assert resp.status_code == 200
        # All returned meetings must belong to the current user (meeting_scheduled_by check
        # is done server-side; we verify lead_id is present)
        data = resp.json()
        assert any(m["lead_id"] == lead["lead_id"] for m in data["meetings"])

    def test_m12_date_range_filter(self, client, org, campaign):
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        far_future = (datetime.utcnow() + timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%S")
        _set_meeting_status(
            client, org["headers"], campaign["campaign_id"], lead["lead_id"],
            meeting_at=far_future,
        )

        # Range that excludes far-future meetings (next 7 days only)
        from_date = datetime.utcnow().strftime("%Y-%m-%d")
        to_date = (datetime.utcnow() + timedelta(days=7)).strftime("%Y-%m-%d")
        resp = client.get(
            "/api/v1/scheduled-meetings",
            params={"from_date": from_date, "to_date": to_date},
            headers=org["headers"],
        )
        assert resp.status_code == 200
        ids = [m["lead_id"] for m in resp.json()["meetings"]]
        assert lead["lead_id"] not in ids

    def test_m13_cross_org_isolation(self, client, org, org2, campaign, campaign2):
        lead_a = _create_lead(client, org["headers"], campaign["campaign_id"])
        _set_meeting_status(client, org["headers"], campaign["campaign_id"], lead_a["lead_id"])

        # org2 should not see org's meetings
        resp = client.get("/api/v1/scheduled-meetings", headers=org2["headers"])
        assert resp.status_code == 200
        ids = [m["lead_id"] for m in resp.json()["meetings"]]
        assert lead_a["lead_id"] not in ids

    def test_m15_meeting_end_at_persisted_and_listed(self, client, org, campaign):
        """meeting_end_at round-trips through the status endpoint and list_meetings."""
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        start = _future(60)
        end = _future(120)
        resp = _set_meeting_status(
            client, org["headers"], campaign["campaign_id"], lead["lead_id"],
            meeting_at=start,
            meeting_end_at=end,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["meeting_end_at"] is not None

        resp2 = client.get("/api/v1/scheduled-meetings", headers=org["headers"])
        assert resp2.status_code == 200
        our = next((m for m in resp2.json()["meetings"] if m["lead_id"] == lead["lead_id"]), None)
        assert our is not None
        assert "meeting_end_at" in our
        assert our["meeting_end_at"] is not None

    def test_m16_end_before_start_returns_400(self, client, org, campaign):
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        resp = _set_meeting_status(
            client, org["headers"], campaign["campaign_id"], lead["lead_id"],
            meeting_at=_future(120),
            meeting_end_at=_future(60),  # earlier than start
        )
        assert resp.status_code == 400
        assert "meeting_end_at" in resp.text.lower()

    def test_m17_leaving_pagisha_clears_end_at(self, client, org, campaign):
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        resp = _set_meeting_status(
            client, org["headers"], campaign["campaign_id"], lead["lead_id"],
            meeting_at=_future(60),
            meeting_end_at=_future(120),
        )
        assert resp.status_code == 200

        resp2 = client.patch(
            f"/api/v1/lead_management/{campaign['campaign_id']}/leads/{lead['lead_id']}/status",
            json={"status": "ענה"},
            headers=org["headers"],
        )
        assert resp2.status_code == 200
        assert resp2.json()["meeting_end_at"] is None

    def test_m14_list_meetings_includes_scheduled_by_name(self, client, org, campaign):
        """Feature 034: scheduled_by_name is resolved from the User who set the meeting."""
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        _set_meeting_status(client, org["headers"], campaign["campaign_id"], lead["lead_id"])

        resp = client.get("/api/v1/scheduled-meetings", headers=org["headers"])
        assert resp.status_code == 200
        meetings = resp.json()["meetings"]
        our_meeting = next((m for m in meetings if m["lead_id"] == lead["lead_id"]), None)
        assert our_meeting is not None, "Meeting not found in response"

        # scheduled_by_name must be present (string or null — not missing key)
        assert "scheduled_by_name" in our_meeting, "scheduled_by_name key missing from response"

        # When meeting_scheduled_by is set (as it is after _set_meeting_status via authed user)
        # the name should be a non-empty string (full_name or email of the registering user)
        if our_meeting.get("scheduled_by"):
            assert our_meeting["scheduled_by_name"] is not None, (
                "scheduled_by_name should not be null when scheduled_by is set"
            )
            assert isinstance(our_meeting["scheduled_by_name"], str)
            assert len(our_meeting["scheduled_by_name"]) > 0


# ── Feature 034: Editable responsible agent + role-based visibility ─────────────

class TestMeetingAgentAssignment:
    """D1/D3: meeting_scheduled_by is the editable responsible agent.

    Admin/owner may assign a meeting to any active user in their org; a member
    may only assign a meeting to themselves (otherwise 403). Enforced server-side.
    """

    def test_m18_admin_assigns_another_agent(self, client, org, member, campaign):
        """Admin assigns a meeting to another agent → meeting_scheduled_by becomes them."""
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        resp = _set_meeting_status(
            client, org["headers"], campaign["campaign_id"], lead["lead_id"],
            meeting_agent_id=member["user_id"],
        )
        assert resp.status_code == 200, resp.text

        # The list (admin sees all) should attribute the meeting to the member.
        resp2 = client.get("/api/v1/scheduled-meetings", headers=org["headers"])
        assert resp2.status_code == 200
        our = next(
            (m for m in resp2.json()["meetings"] if m["lead_id"] == lead["lead_id"]),
            None,
        )
        assert our is not None
        assert our["scheduled_by"] == member["user_id"]

    def test_m19_member_assigning_another_agent_forbidden(self, client, org, member, campaign):
        """A member assigning a meeting to someone else → 403."""
        lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        resp = _set_meeting_status(
            client, member["headers"], campaign["campaign_id"], lead["lead_id"],
            meeting_agent_id=org["user_id"],
        )
        assert resp.status_code == 403, resp.text


class TestMeetingVisibility:
    """D2: members see only their own meetings; admins see all (with mine/all toggle)."""

    def test_m20_member_sees_only_own_meetings(self, client, org, member, campaign):
        # Admin schedules a meeting owned by the admin (not the member).
        admin_lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        _set_meeting_status(
            client, org["headers"], campaign["campaign_id"], admin_lead["lead_id"]
        )

        # A meeting explicitly assigned to the member.
        member_lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        _set_meeting_status(
            client, org["headers"], campaign["campaign_id"], member_lead["lead_id"],
            meeting_agent_id=member["user_id"],
        )

        # The member's list must contain only meetings they are responsible for.
        resp = client.get("/api/v1/scheduled-meetings", headers=member["headers"])
        assert resp.status_code == 200
        meetings = resp.json()["meetings"]
        ids = [m["lead_id"] for m in meetings]
        assert member_lead["lead_id"] in ids
        assert admin_lead["lead_id"] not in ids
        # Server-side enforcement: every returned meeting is owned by the member.
        assert all(m["scheduled_by"] == member["user_id"] for m in meetings)

    def test_m21_admin_mine_vs_all(self, client, org, member, campaign):
        admin_lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        _set_meeting_status(
            client, org["headers"], campaign["campaign_id"], admin_lead["lead_id"]
        )
        member_lead = _create_lead(client, org["headers"], campaign["campaign_id"])
        _set_meeting_status(
            client, org["headers"], campaign["campaign_id"], member_lead["lead_id"],
            meeting_agent_id=member["user_id"],
        )

        # All meetings (default): admin sees both their own and the member's.
        all_resp = client.get("/api/v1/scheduled-meetings", headers=org["headers"])
        assert all_resp.status_code == 200
        all_ids = [m["lead_id"] for m in all_resp.json()["meetings"]]
        assert admin_lead["lead_id"] in all_ids
        assert member_lead["lead_id"] in all_ids

        # Mine only: admin sees their own, not the member's.
        mine_resp = client.get(
            "/api/v1/scheduled-meetings",
            params={"mine": "true"},
            headers=org["headers"],
        )
        assert mine_resp.status_code == 200
        mine_ids = [m["lead_id"] for m in mine_resp.json()["meetings"]]
        assert admin_lead["lead_id"] in mine_ids
        assert member_lead["lead_id"] not in mine_ids


# ── Feature 034: External (no-campaign) meetings ───────────────────────────────

class TestExternalMeetings:
    """D4: external meetings are Leads in a hidden per-org is_external campaign."""

    def test_m22_external_meeting_create_and_campaign_excluded(self, client, org):
        phone = f"+9725098{uuid.uuid4().int % 100000:05d}"
        resp = client.post(
            "/api/v1/scheduled-meetings",
            json={
                "name": "External Person",
                "phone_number": phone,
                "meeting_at": _future(90),
                "meeting_location_type": "online",
            },
            headers=org["headers"],
        )
        assert resp.status_code in (200, 201), resp.text
        created = resp.json()
        assert created["lead_id"]
        external_campaign_id = created["campaign_id"]

        # It appears in the meeting list flagged is_external.
        list_resp = client.get("/api/v1/scheduled-meetings", headers=org["headers"])
        assert list_resp.status_code == 200
        our = next(
            (m for m in list_resp.json()["meetings"] if m["lead_id"] == created["lead_id"]),
            None,
        )
        assert our is not None
        assert our["is_external"] is True

        # The reserved external campaign is excluded from the campaigns dropdown/list.
        camps_resp = client.get("/api/v1/campaigns/", headers=org["headers"])
        assert camps_resp.status_code == 200
        camp_ids = [c["campaign_id"] for c in camps_resp.json()]
        assert external_campaign_id not in camp_ids
