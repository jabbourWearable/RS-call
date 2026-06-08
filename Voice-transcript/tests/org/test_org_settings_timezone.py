"""Schema-level tests for the per-org timezone fields added by feature
010-org-timezone-sync. Follows the project preference for basic sync tests
(no live DB).

Live DB / HTTP-level tests for the PATCH handler (admin gate, INVALID_TIMEZONE
422, default-marker flip) are intentionally omitted from this file because
they require running the new Alembic migration first; once the migration is
applied on the test DB, those scenarios are exercised through the existing
TestClient fixtures in `tests/conftest.py`.
"""
from uuid import uuid4

import pytest
from pydantic import ValidationError


# ── OrgSettingsUpdateRequest ────────────────────────────────────────────────

class TestOrgSettingsUpdateRequestTimezone:
    def test_timezone_is_optional(self):
        from app.api.v1.org_phone_numbers import OrgSettingsUpdateRequest
        req = OrgSettingsUpdateRequest()
        assert req.timezone is None

    def test_accepts_iana_timezone_string(self):
        from app.api.v1.org_phone_numbers import OrgSettingsUpdateRequest
        req = OrgSettingsUpdateRequest(timezone="Asia/Jerusalem")
        assert req.timezone == "Asia/Jerusalem"

    def test_accepts_arbitrary_string_at_schema_layer(self):
        # Pydantic schema does not enforce IANA validity — that happens in the
        # route handler via timezone_service.is_valid_iana so we can return a
        # structured 422 with `INVALID_TIMEZONE`.
        from app.api.v1.org_phone_numbers import OrgSettingsUpdateRequest
        req = OrgSettingsUpdateRequest(timezone="Mars/Olympus_Mons")
        assert req.timezone == "Mars/Olympus_Mons"


# ── OrgSettingsResponse ─────────────────────────────────────────────────────

class TestOrgSettingsResponseTimezone:
    def _payload(self, **overrides):
        base = dict(
            org_id=uuid4(),
            org_name="Acme",
            plan="free",
            bus_type=None,
            max_phone_numbers=2,
            num_agents=1,
            timezone="Asia/Jerusalem",
            timezone_is_default=True,
        )
        base.update(overrides)
        return base

    def test_timezone_fields_required(self):
        from app.api.v1.org_phone_numbers import OrgSettingsResponse
        # Both fields are required and have no defaults — Pydantic must reject.
        with pytest.raises(ValidationError):
            OrgSettingsResponse(
                org_id=uuid4(),
                org_name="Acme",
                plan="free",
                max_phone_numbers=2,
                num_agents=1,
            )

    def test_full_response_shape(self):
        from app.api.v1.org_phone_numbers import OrgSettingsResponse
        resp = OrgSettingsResponse(**self._payload())
        assert resp.timezone == "Asia/Jerusalem"
        assert resp.timezone_is_default is True

    def test_timezone_is_default_can_be_false(self):
        from app.api.v1.org_phone_numbers import OrgSettingsResponse
        resp = OrgSettingsResponse(
            **self._payload(timezone="UTC", timezone_is_default=False)
        )
        assert resp.timezone == "UTC"
        assert resp.timezone_is_default is False


# ── UserResponse / RegisterResponse / RefreshResponse ──────────────────────

class TestAuthResponseTimezone:
    def test_user_response_requires_org_timezone(self):
        from datetime import datetime
        from app.api.v1.auth import UserResponse
        with pytest.raises(ValidationError):
            UserResponse(
                user_id=uuid4(),
                org_id=uuid4(),
                email="x@y.z",
                full_name="Alice",
                role="admin",
                is_active=True,
                created_at=datetime.utcnow(),
                # org_timezone missing intentionally
            )

    def test_user_response_accepts_org_timezone(self):
        from datetime import datetime
        from app.api.v1.auth import UserResponse
        resp = UserResponse(
            user_id=uuid4(),
            org_id=uuid4(),
            email="x@y.z",
            full_name="Alice",
            role="admin",
            is_active=True,
            created_at=datetime.utcnow(),
            org_timezone="Asia/Jerusalem",
        )
        assert resp.org_timezone == "Asia/Jerusalem"

    def test_register_response_carries_org_timezone(self):
        from app.api.v1.auth import RegisterResponse
        resp = RegisterResponse(
            access_token="a",
            refresh_token="r",
            user_id=uuid4(),
            org_id=uuid4(),
            role="owner",
            org_timezone="UTC",
        )
        assert resp.org_timezone == "UTC"

    def test_refresh_response_carries_org_timezone(self):
        from app.api.v1.auth import RefreshResponse
        resp = RefreshResponse(
            access_token="a",
            refresh_token="r",
            org_timezone="Europe/London",
        )
        assert resp.org_timezone == "Europe/London"
