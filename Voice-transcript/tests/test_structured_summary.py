"""
Sync tests for structured call summary generation.
Tests run against the real LLMService logic with a mocked LLMClient.
Per project testing preferences: basic sync tests, no end-to-end flows.

NOTE: analyze_call uses LLMClient.complete_with_usage (feature 011 added token
tracking), so the mock targets that method and returns a (text, in, out) tuple.
The generic-envelope path is covered by tests/test_customizable_output.py; this
file pins the legacy 6-key fallback (feature 035 back-compat).
"""
import asyncio
import json
from unittest.mock import patch

import pytest

from app.services.llm_service import LLMService


VALID_SECTIONS_JSON = json.dumps({
    "purpose": "הלקוח התקשר לתאם פגישה.",
    "main_topics": [
        {"title": "תיאום פגישה", "detail": "הלקוח ביקש להגיע מחר בשעה 15:00."},
        {"title": "מהות העסקה", "detail": "שכירות או קנייה — יידון בפגישה."},
    ],
    "resolution": "נקבעה פגישה למחר בשעה 15:00.",
    "follow_ups": ["אליאס יעדכן את הלקוח אם יהיו שינויים."],
    "logistics": {"meeting_time": "מחר 15:00", "location": "הנכס", "notes": None},
    "action_items": ["ייפגשו בנכס מחר ב-15:00.", "עדכון אם יהיו שינויים."],
}, ensure_ascii=False)

SAMPLE_TRANSCRIPT = "אליאס: שלום, מתי נוכל להיפגש? לקוח: מחר בצהריים."


def _run(coro):
    return asyncio.run(coro)


def _usage(text):
    """complete_with_usage side-effect returning (text, in, out) and capturing args."""
    def _impl(system_prompt, user_prompt, **kwargs):
        _impl.captured = {"system": system_prompt, "user": user_prompt}
        return text, 10, 20
    return _impl


class TestParsesStructuredLLMResponse:
    """Legacy 6-key JSON from an override still parses into the dict shape."""

    def test_parses_structured_llm_response(self):
        service = LLMService()
        with patch.object(service.client, "complete_with_usage", side_effect=_usage(VALID_SECTIONS_JSON)):
            result = _run(service.analyze_call(SAMPLE_TRANSCRIPT, prompt_override="legacy"))

        assert result["summary_status"] == "available"
        sections = result["summary_sections"]
        assert sections is not None
        assert "purpose" in sections
        assert "main_topics" in sections
        assert isinstance(sections["main_topics"], list)
        assert len(sections["main_topics"]) > 0
        assert "resolution" in sections
        assert "action_items" in sections
        assert isinstance(sections["action_items"], list)

    def test_preserves_legacy_fields_alongside_sections(self):
        service = LLMService()
        with patch.object(service.client, "complete_with_usage", side_effect=_usage(VALID_SECTIONS_JSON)):
            result = _run(service.analyze_call(SAMPLE_TRANSCRIPT, prompt_override="legacy"))

        assert "summary" in result
        assert "sentiment" in result
        assert "key_points" in result
        assert "next_action" in result


class TestFallsBackOnMalformedResponse:
    """Unparseable LLM output → failed status."""

    def test_falls_back_to_failed_on_malformed_response(self):
        service = LLMService()
        with patch.object(service.client, "complete_with_usage", side_effect=_usage("שלום, לא הצלחתי לנתח.")):
            result = _run(service.analyze_call(SAMPLE_TRANSCRIPT))

        assert result["summary_status"] == "failed"
        assert result["summary_sections"] is None
        assert result["summary"] == "שלום, לא הצלחתי לנתח."

    def test_falls_back_on_empty_response(self):
        service = LLMService()
        with patch.object(service.client, "complete_with_usage", side_effect=_usage("")):
            result = _run(service.analyze_call(SAMPLE_TRANSCRIPT))

        assert result["summary_status"] == "failed"
        assert result["summary_sections"] is None

    def test_falls_back_on_json_missing_required_sections(self):
        """Valid JSON with none of the meaningful section keys → failed."""
        service = LLMService()
        empty_json = json.dumps({"unrelated_key": "value"})
        with patch.object(service.client, "complete_with_usage", side_effect=_usage(empty_json)):
            result = _run(service.analyze_call(SAMPLE_TRANSCRIPT))

        assert result["summary_status"] == "failed"


class TestCampaignPromptOverride:
    """A prompt override is used instead of the default."""

    def test_uses_campaign_override_when_present(self):
        service = LLMService()
        custom_prompt = "סכם את השיחה בדגש על מחיר הנכס בלבד."
        mock = _usage(VALID_SECTIONS_JSON)
        with patch.object(service.client, "complete_with_usage", side_effect=mock):
            result = _run(service.analyze_call(
                SAMPLE_TRANSCRIPT, prompt_override=custom_prompt, prompt_version="campaign_override"
            ))

        assert result["prompt_version_used"] == "campaign_override"
        assert custom_prompt in mock.captured["user"]

    def test_uses_default_prompt_when_no_override(self):
        service = LLMService()
        mock = _usage(VALID_SECTIONS_JSON)
        with patch.object(service.client, "complete_with_usage", side_effect=mock):
            result = _run(service.analyze_call(SAMPLE_TRANSCRIPT, prompt_override=None))

        assert result["prompt_version_used"] == "default"
        # The default (envelope) prompt still mentions this section label.
        assert "מטרת השיחה" in mock.captured["user"]


class TestProductionAndTestPathParity:
    def test_section_keys_are_consistent_across_calls(self):
        service = LLMService()
        with patch.object(service.client, "complete_with_usage", side_effect=_usage(VALID_SECTIONS_JSON)):
            result_a = _run(service.analyze_call(SAMPLE_TRANSCRIPT, prompt_override="legacy"))
            result_b = _run(service.analyze_call(SAMPLE_TRANSCRIPT, prompt_override="legacy"))

        assert set(result_a["summary_sections"].keys()) == set(result_b["summary_sections"].keys())
        assert result_a["summary_status"] == result_b["summary_status"]
