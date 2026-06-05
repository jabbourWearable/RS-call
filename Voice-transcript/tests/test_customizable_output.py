"""Sync tests for customizable AI summary output (feature 035).

Exercises LLMService.analyze_call with the new generic "sections" envelope, the
legacy 6-key fallback, and the {campaign_description} placeholder. The LLM
transport (LLMClient.complete_with_usage) is mocked — no network, no DB.
"""
import asyncio
import json
from unittest.mock import patch

from app.services.llm_service import LLMService


SAMPLE_TRANSCRIPT = "אליאס: שלום. לקוח: אני מעוניין למכור דירה."

ENVELOPE_JSON = json.dumps({
    "sections": [
        {"label": "מטרת השיחה", "type": "text", "content": "הלקוח רוצה למכור דירה."},
        {"label": "תקציב", "type": "text", "content": "1.8 מיליון ש\"ח."},
        {"label": "צעדים הבאים", "type": "list", "content": ["לתאם פגישה", "לשלוח הצעה"]},
    ]
}, ensure_ascii=False)

LEGACY_JSON = json.dumps({
    "purpose": "הלקוח רוצה למכור דירה.",
    "main_topics": [{"title": "מחיר", "detail": "1.8 מיליון"}],
    "resolution": "נקבעה פגישה.",
    "follow_ups": [],
    "logistics": {"meeting_time": None, "location": None, "notes": None},
    "action_items": ["לשלוח הצעה"],
}, ensure_ascii=False)


def _run(coro):
    return asyncio.run(coro)


def _mock_usage(text):
    """Return a complete_with_usage side-effect that yields (text, in, out)."""
    def _impl(system_prompt, user_prompt, **kwargs):
        _impl.captured = {"system": system_prompt, "user": user_prompt}
        return text, 10, 20
    return _impl


class TestEnvelopeOutput:
    def test_generic_envelope_stored_as_list(self):
        service = LLMService()
        with patch.object(service.client, "complete_with_usage", side_effect=_mock_usage(ENVELOPE_JSON)):
            result = _run(service.analyze_call(SAMPLE_TRANSCRIPT))

        assert result["summary_status"] == "available"
        sections = result["summary_sections"]
        assert isinstance(sections, list)          # NEW shape is a list, not a dict
        labels = [s["label"] for s in sections]
        assert labels == ["מטרת השיחה", "תקציב", "צעדים הבאים"]
        assert sections[2]["type"] == "list"

    def test_legacy_six_key_json_still_parsed(self):
        """An override emitting the old 6-key shape keeps working (dict result)."""
        service = LLMService()
        with patch.object(service.client, "complete_with_usage", side_effect=_mock_usage(LEGACY_JSON)):
            result = _run(service.analyze_call(SAMPLE_TRANSCRIPT))

        assert result["summary_status"] == "available"
        sections = result["summary_sections"]
        assert isinstance(sections, dict)          # legacy shape stays a dict
        assert "purpose" in sections

    def test_malformed_output_fails_cleanly(self):
        service = LLMService()
        with patch.object(service.client, "complete_with_usage", side_effect=_mock_usage("not json")):
            result = _run(service.analyze_call(SAMPLE_TRANSCRIPT))
        assert result["summary_status"] == "failed"
        assert result["summary_sections"] is None


class TestPromptVersionPassthrough:
    def test_prompt_version_is_passed_through(self):
        service = LLMService()
        with patch.object(service.client, "complete_with_usage", side_effect=_mock_usage(ENVELOPE_JSON)):
            result = _run(service.analyze_call(
                SAMPLE_TRANSCRIPT, prompt_override="custom", prompt_version="org_default"
            ))
        assert result["prompt_version_used"] == "org_default"


class TestCampaignDescriptionSubstitution:
    def test_campaign_description_substituted(self):
        service = LLMService()
        mock = _mock_usage(ENVELOPE_JSON)
        prompt = "קמפיין: {campaign_name} — {campaign_description}\n{transcript}"
        with patch.object(service.client, "complete_with_usage", side_effect=mock):
            _run(service.analyze_call(
                SAMPLE_TRANSCRIPT,
                prompt_override=prompt,
                campaign_name="מכירת דירות",
                campaign_description="מתמחה בנדל\"ן יוקרה",
            ))
        assert "מתמחה בנדל\"ן יוקרה" in mock.captured["user"]
        assert "מכירת דירות" in mock.captured["user"]
        assert "{campaign_description}" not in mock.captured["user"]
