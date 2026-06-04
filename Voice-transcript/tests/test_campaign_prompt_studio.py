"""Integration tests for feature 035-campaign-prompt-studio.

US2 — Owner-only AI prompts:
  * non-owner PATCH /campaigns/{id}/settings/prompts            → 403
  * owner    PATCH /campaigns/{id}/settings/prompts            → 200 + persisted
  * non-owner GET  /campaigns/{id}/overview                    → prompts redacted (null)
  * owner    GET  /campaigns/{id}/overview                     → real prompt values
  * open     PATCH /campaigns/{id}/settings with a prompt field → rejected (does not write)

Auth model (feature 032): the owner is the platform alias account; the
registered customer is a non-owner (admin). See conftest for the owner/non-owner
fixtures.
"""
import uuid

import pytest

from app.core.config import settings
from app.integrations.llm_client import LLMClient
from app.services.llm_service import LLMService

# A valid override clears the 20–4000 / non-empty validator.
SUMMARY_PROMPT = "נתח את תמליל השיחה והחזר JSON תקין בלבד עם הסעיפים: מטרה, נושאים, משימות."
BRIEFING_PROMPT = "הכן תדריך קצר לסוכן על סמך שדות הליד, עם דגש על צרכים והתנגדויות."
SAMPLE_INPUT = "Agent: שלום, מדבר דני.\nClient: היי, אני מתעניין במוצר."


def _set_prompts(client, cid, owner_headers, summary=None, briefing=None):
    body = {}
    if summary is not None:
        body["summary_prompt_override"] = summary
    if briefing is not None:
        body["briefing_prompt_override"] = briefing
    return client.patch(
        f"/api/v1/campaigns/{cid}/settings/prompts", json=body, headers=owner_headers
    )


class TestPromptOwnerGate:

    def test_non_owner_cannot_patch_prompts(self, client, org_a, campaign_a):
        """A non-owner (admin) gets 403 from the owner-only prompts endpoint."""
        cid = campaign_a["campaign_id"]
        resp = client.patch(
            f"/api/v1/campaigns/{cid}/settings/prompts",
            json={"summary_prompt_override": SUMMARY_PROMPT},
            headers=org_a["nonowner_headers"],
        )
        assert resp.status_code == 403, resp.text

    def test_owner_can_patch_and_persist_prompt(self, client, org_a, campaign_a):
        """Owner saves an override and the response echoes the persisted value."""
        cid = campaign_a["campaign_id"]
        resp = _set_prompts(client, cid, org_a["owner_headers"], summary=SUMMARY_PROMPT)
        assert resp.status_code == 200, resp.text
        assert resp.json()["summary_prompt_override"] == SUMMARY_PROMPT

    def test_owner_revert_clears_override(self, client, org_a, campaign_a):
        """revert_summary_prompt wins and nulls the column."""
        cid = campaign_a["campaign_id"]
        _set_prompts(client, cid, org_a["owner_headers"], summary=SUMMARY_PROMPT)
        resp = client.patch(
            f"/api/v1/campaigns/{cid}/settings/prompts",
            json={"revert_summary_prompt": True, "summary_prompt_override": SUMMARY_PROMPT},
            headers=org_a["owner_headers"],
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["summary_prompt_override"] is None

    def test_prompt_too_short_rejected(self, client, org_a, campaign_a):
        cid = campaign_a["campaign_id"]
        resp = _set_prompts(client, cid, org_a["owner_headers"], summary="too short")
        assert resp.status_code == 422, resp.text


class TestPromptRedaction:

    def test_overview_redacts_prompts_for_non_owner_and_shows_for_owner(
        self, client, org_a, campaign_a
    ):
        """Non-owner GET sees null prompts (incl. on a cache HIT); owner sees real values."""
        cid = campaign_a["campaign_id"]
        save = _set_prompts(
            client, cid, org_a["owner_headers"], summary=SUMMARY_PROMPT, briefing=BRIEFING_PROMPT
        )
        assert save.status_code == 200, save.text

        # Owner read first — on a cache miss this stores the REAL values under the
        # shared per-org key, so the non-owner read below is a cache HIT (dict form).
        owner_get = client.get(f"/api/v1/campaigns/{cid}/overview", headers=org_a["owner_headers"])
        assert owner_get.status_code == 200, owner_get.text
        owner_settings = owner_get.json()["settings"]
        assert owner_settings["summary_prompt_override"] == SUMMARY_PROMPT
        assert owner_settings["briefing_prompt_override"] == BRIEFING_PROMPT

        # Non-owner read — must be redacted even though it is served from cache.
        non_owner_get = client.get(
            f"/api/v1/campaigns/{cid}/overview", headers=org_a["nonowner_headers"]
        )
        assert non_owner_get.status_code == 200, non_owner_get.text
        non_owner_settings = non_owner_get.json()["settings"]
        assert non_owner_settings["summary_prompt_override"] is None
        assert non_owner_settings["briefing_prompt_override"] is None

        # And the owner can still read the real values afterwards (no cache poisoning).
        owner_again = client.get(
            f"/api/v1/campaigns/{cid}/overview", headers=org_a["owner_headers"]
        )
        assert owner_again.json()["settings"]["summary_prompt_override"] == SUMMARY_PROMPT

    def test_all_overviews_redacts_prompts_for_non_owner(self, client, org_a, campaign_a):
        cid = campaign_a["campaign_id"]
        _set_prompts(
            client, cid, org_a["owner_headers"], summary=SUMMARY_PROMPT, briefing=BRIEFING_PROMPT
        )
        resp = client.get("/api/v1/campaigns/all-overviews", headers=org_a["nonowner_headers"])
        assert resp.status_code == 200, resp.text
        mine = [o for o in resp.json() if o["campaign_id"] == cid]
        assert mine, "campaign_a missing from all-overviews"
        assert mine[0]["settings"]["summary_prompt_override"] is None
        assert mine[0]["settings"]["briefing_prompt_override"] is None


class TestOpenSettingsRejectsPrompts:

    def test_open_settings_patch_rejects_prompt_field(self, client, org_a, campaign_a):
        """The open (any-role) settings endpoint refuses prompt fields and never writes them."""
        cid = campaign_a["campaign_id"]
        resp = client.patch(
            f"/api/v1/campaigns/{cid}/settings",
            json={"cooldown_minutes": 42, "summary_prompt_override": SUMMARY_PROMPT},
            headers=org_a["nonowner_headers"],
        )
        assert resp.status_code == 422, resp.text

        # Confirm nothing was written: owner read still shows no override.
        owner_get = client.get(f"/api/v1/campaigns/{cid}/overview", headers=org_a["owner_headers"])
        assert owner_get.json()["settings"]["summary_prompt_override"] is None


# ── US3 — Inline prompt testing studio (POST /campaigns/prompt-test) ──────────


async def _fake_analyze_call(self, call_data, prompt_override=None, **kwargs):
    return {
        "summary_sections": {"purpose": "בדיקה", "main_topics": [], "action_items": []},
        "input_tokens": 812,
        "output_tokens": 240,
    }


def _fake_complete(self, system_prompt, user_prompt, temperature=0.3, max_tokens=800):
    return "תדריך: הליד מתעניין במוצר; הדגש ערך והחזר על התנגדויות."


class TestPromptTest:

    def test_summary_prompt_test_returns_sections(self, client, monkeypatch):
        """summary → summary_sections populated, output_text null (LLM mocked)."""
        monkeypatch.setattr(settings, "ENV", "dev")
        monkeypatch.setattr(LLMService, "analyze_call", _fake_analyze_call)
        resp = client.post("/api/v1/campaigns/prompt-test", json={
            "prompt_type": "summary",
            "prompt_text": SUMMARY_PROMPT,
            "sample_input": SAMPLE_INPUT,
        })
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "success"
        assert body["summary_sections"] is not None
        assert body["summary_sections"]["purpose"] == "בדיקה"
        assert body["output_text"] is None
        assert body["input_tokens"] == 812
        assert body["output_tokens"] == 240

    def test_briefing_prompt_test_returns_text(self, client, monkeypatch):
        """briefing → output_text populated, summary_sections null (LLM mocked)."""
        monkeypatch.setattr(settings, "ENV", "dev")
        monkeypatch.setattr(LLMClient, "complete", _fake_complete)
        resp = client.post("/api/v1/campaigns/prompt-test", json={
            "prompt_type": "briefing",
            "prompt_text": BRIEFING_PROMPT,
            "sample_input": SAMPLE_INPUT,
        })
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "success"
        assert body["output_text"] and "תדריך" in body["output_text"]
        assert body["summary_sections"] is None

    def test_llm_failure_surfaces_as_error_status(self, client, monkeypatch):
        """An LLM exception is caught → 200 with status=error, panel stays usable (FR-023)."""
        monkeypatch.setattr(settings, "ENV", "dev")

        async def _boom(self, call_data, prompt_override=None, **kwargs):
            raise RuntimeError("groq down")

        monkeypatch.setattr(LLMService, "analyze_call", _boom)
        resp = client.post("/api/v1/campaigns/prompt-test", json={
            "prompt_type": "summary",
            "prompt_text": SUMMARY_PROMPT,
            "sample_input": SAMPLE_INPUT,
        })
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "error"
        assert body["error"]

    @pytest.mark.parametrize("bad_body", [
        {"prompt_type": "summary", "prompt_text": "short", "sample_input": SAMPLE_INPUT},
        {"prompt_type": "summary", "prompt_text": "x" * 4001, "sample_input": SAMPLE_INPUT},
        {"prompt_type": "summary", "prompt_text": SUMMARY_PROMPT, "sample_input": "   "},
        {"prompt_type": "garbage", "prompt_text": SUMMARY_PROMPT, "sample_input": SAMPLE_INPUT},
    ])
    def test_validation_errors(self, client, monkeypatch, bad_body):
        monkeypatch.setattr(settings, "ENV", "dev")
        resp = client.post("/api/v1/campaigns/prompt-test", json=bad_body)
        assert resp.status_code == 422, resp.text


class TestPromptTestEnvGate:

    def test_dev_allows_anonymous(self, client, monkeypatch):
        monkeypatch.setattr(settings, "ENV", "dev")
        monkeypatch.setattr(LLMService, "analyze_call", _fake_analyze_call)
        resp = client.post("/api/v1/campaigns/prompt-test", json={
            "prompt_type": "summary",
            "prompt_text": SUMMARY_PROMPT,
            "sample_input": SAMPLE_INPUT,
        })
        assert resp.status_code == 200, resp.text

    def test_prod_blocks_anonymous(self, client, monkeypatch):
        monkeypatch.setattr(settings, "ENV", "prod")
        resp = client.post("/api/v1/campaigns/prompt-test", json={
            "prompt_type": "summary",
            "prompt_text": SUMMARY_PROMPT,
            "sample_input": SAMPLE_INPUT,
        })
        assert resp.status_code in (401, 403), resp.text

    def test_prod_blocks_non_owner(self, client, org_a, monkeypatch):
        monkeypatch.setattr(settings, "ENV", "prod")
        resp = client.post(
            "/api/v1/campaigns/prompt-test",
            json={"prompt_type": "summary", "prompt_text": SUMMARY_PROMPT, "sample_input": SAMPLE_INPUT},
            headers=org_a["nonowner_headers"],
        )
        assert resp.status_code == 403, resp.text

    def test_prod_allows_owner(self, client, org_a, monkeypatch):
        monkeypatch.setattr(settings, "ENV", "prod")
        monkeypatch.setattr(LLMService, "analyze_call", _fake_analyze_call)
        resp = client.post(
            "/api/v1/campaigns/prompt-test",
            json={"prompt_type": "summary", "prompt_text": SUMMARY_PROMPT, "sample_input": SAMPLE_INPUT},
            headers=org_a["owner_headers"],
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "success"
