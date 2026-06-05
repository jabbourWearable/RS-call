"""Integration tests for the owner-only org-level default AI prompts (feature 035).

Hits the real dev DB via FastAPI TestClient. Verifies the owner gate, validation,
revert, and that the admin-readable /organizations/settings endpoint never leaks
the prompt defaults. Per project testing preferences: basic sync integration tests.
"""
import pytest

PROMPTS = "/api/v1/organizations/settings/prompts"
SETTINGS = "/api/v1/organizations/settings"

VALID_PROMPT = "סכם את השיחה בעברית והחזר סעיפים מתויגים בלבד, ללא טקסט נוסף."


@pytest.fixture
def revert_org_prompts(client, org_a):
    """Clear both org-level prompts after the test so shared org_a stays clean
    (briefing/summary tests rely on the system default)."""
    yield
    client.patch(
        PROMPTS,
        headers=org_a["owner_headers"],
        json={"revert_summary_prompt": True, "revert_briefing_prompt": True},
    )


class TestOrgPromptsOwnerGate:
    def test_owner_can_get(self, client, org_a):
        r = client.get(PROMPTS, headers=org_a["owner_headers"])
        assert r.status_code == 200
        body = r.json()
        assert "summary_prompt_default" in body
        assert "briefing_prompt_default" in body

    def test_admin_get_forbidden(self, client, org_a):
        r = client.get(PROMPTS, headers=org_a["nonowner_headers"])
        assert r.status_code == 403

    def test_admin_patch_forbidden(self, client, org_a):
        r = client.patch(
            PROMPTS, headers=org_a["nonowner_headers"],
            json={"summary_prompt_default": VALID_PROMPT},
        )
        assert r.status_code == 403

    def test_owner_patch_then_revert(self, client, org_a, revert_org_prompts):
        # Set
        r = client.patch(
            PROMPTS, headers=org_a["owner_headers"],
            json={"summary_prompt_default": VALID_PROMPT},
        )
        assert r.status_code == 200
        assert r.json()["summary_prompt_default"] == VALID_PROMPT

        # GET reflects it
        g = client.get(PROMPTS, headers=org_a["owner_headers"])
        assert g.json()["summary_prompt_default"] == VALID_PROMPT

        # Revert wins and clears
        rv = client.patch(
            PROMPTS, headers=org_a["owner_headers"],
            json={"revert_summary_prompt": True},
        )
        assert rv.status_code == 200
        assert rv.json()["summary_prompt_default"] is None


class TestOrgPromptsValidation:
    def test_rejects_too_short(self, client, org_a):
        r = client.patch(
            PROMPTS, headers=org_a["owner_headers"],
            json={"summary_prompt_default": "too short"},
        )
        assert r.status_code == 422

    def test_rejects_too_long(self, client, org_a):
        r = client.patch(
            PROMPTS, headers=org_a["owner_headers"],
            json={"briefing_prompt_default": "x" * 4001},
        )
        assert r.status_code == 422


class TestOrgSettingsNeverLeaksPrompts:
    def test_settings_endpoint_excludes_prompt_fields(self, client, org_a, revert_org_prompts):
        # Set a prompt, then confirm the admin-readable /settings never returns it.
        client.patch(
            PROMPTS, headers=org_a["owner_headers"],
            json={"summary_prompt_default": VALID_PROMPT},
        )
        r = client.get(SETTINGS, headers=org_a["nonowner_headers"])
        assert r.status_code == 200
        body = r.json()
        assert "summary_prompt_default" not in body
        assert "briefing_prompt_default" not in body
