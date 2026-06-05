"""Sync unit tests for the generic AI "sections" envelope (feature 035).

Pure functions — no DB, no LLM. Per project testing preferences (basic sync
tests, no end-to-end flows).
"""
import json

from app.services import ai_sections


# ─── parse_json ──────────────────────────────────────────────────────────────

class TestParseJson:
    def test_parses_plain_json_object(self):
        assert ai_sections.parse_json('{"a": 1}') == {"a": 1}

    def test_strips_json_fences(self):
        raw = "```json\n{\"sections\": []}\n```"
        assert ai_sections.parse_json(raw) == {"sections": []}

    def test_greedy_braces_fallback_with_prefix(self):
        raw = 'Sure, here you go: {"sections": [{"label": "x"}]} done.'
        assert ai_sections.parse_json(raw) == {"sections": [{"label": "x"}]}

    def test_returns_empty_dict_on_garbage(self):
        assert ai_sections.parse_json("not json at all") == {}

    def test_returns_empty_dict_on_bare_list(self):
        # A top-level list is not the envelope object we expect.
        assert ai_sections.parse_json("[1, 2, 3]") == {}

    def test_returns_empty_dict_on_empty_input(self):
        assert ai_sections.parse_json("") == {}


# ─── is_envelope ──────────────────────────────────────────────────────────────

class TestIsEnvelope:
    def test_true_when_sections_list_present(self):
        assert ai_sections.is_envelope({"sections": []}) is True

    def test_false_for_legacy_dict(self):
        assert ai_sections.is_envelope({"purpose": "x"}) is False

    def test_false_for_non_dict(self):
        assert ai_sections.is_envelope([{"label": "x"}]) is False

    def test_false_when_sections_not_a_list(self):
        assert ai_sections.is_envelope({"sections": "nope"}) is False


# ─── normalize_sections ───────────────────────────────────────────────────────

class TestNormalizeSections:
    def test_valid_envelope_all_types(self):
        parsed = {
            "sections": [
                {"label": "מטרה", "type": "text", "content": "לתאם פגישה"},
                {"label": "נושאים", "type": "list", "content": ["א", "ב"]},
                {"label": "לוגיסטיקה", "type": "keyvalue",
                 "content": [{"key": "זמן", "value": "מחר"}]},
            ]
        }
        sections, status = ai_sections.normalize_sections(parsed)
        assert status == "available"
        assert len(sections) == 3
        assert sections[0] == {"label": "מטרה", "type": "text", "content": "לתאם פגישה"}
        assert sections[1]["content"] == ["א", "ב"]
        assert sections[2]["content"] == [{"key": "זמן", "value": "מחר"}]

    def test_not_an_envelope_is_failed(self):
        sections, status = ai_sections.normalize_sections({"purpose": "x"})
        assert sections is None
        assert status == "failed"

    def test_unknown_type_is_dropped(self):
        parsed = {"sections": [
            {"label": "x", "type": "chart", "content": "data"},
            {"label": "ok", "type": "text", "content": "fine"},
        ]}
        sections, status = ai_sections.normalize_sections(parsed)
        assert status == "available"
        assert len(sections) == 1
        assert sections[0]["label"] == "ok"

    def test_all_sections_dropped_is_empty(self):
        parsed = {"sections": [
            {"label": "", "type": "text", "content": "no label"},
            {"label": "x", "type": "text", "content": ""},
        ]}
        sections, status = ai_sections.normalize_sections(parsed)
        assert sections is None
        assert status == "empty"

    def test_empty_sections_list_is_empty(self):
        sections, status = ai_sections.normalize_sections({"sections": []})
        assert sections is None
        assert status == "empty"

    def test_bad_keyvalue_items_dropped(self):
        parsed = {"sections": [
            {"label": "kv", "type": "keyvalue", "content": [
                {"key": "good", "value": "v"},
                {"value": "missing key"},
                "not a dict",
            ]},
        ]}
        sections, status = ai_sections.normalize_sections(parsed)
        assert status == "available"
        assert sections[0]["content"] == [{"key": "good", "value": "v"}]

    def test_list_keeps_only_string_items(self):
        parsed = {"sections": [
            {"label": "l", "type": "list", "content": ["a", 5, {"x": 1}, "b"]},
        ]}
        sections, _ = ai_sections.normalize_sections(parsed)
        # ints are coerced to str; dicts dropped.
        assert sections[0]["content"] == ["a", "5", "b"]

    def test_truncation_caps_field_length(self):
        long = "x" * 5000
        parsed = {"sections": [{"label": "t", "type": "text", "content": long}]}
        sections, _ = ai_sections.normalize_sections(parsed)
        assert len(sections[0]["content"]) == ai_sections.MAX_FIELD_LEN

    def test_max_sections_cap(self):
        many = [{"label": f"s{i}", "type": "text", "content": "c"} for i in range(50)]
        sections, status = ai_sections.normalize_sections({"sections": many})
        assert status == "available"
        assert len(sections) == ai_sections.MAX_SECTIONS

    def test_keyvalue_null_value_becomes_empty_string(self):
        parsed = {"sections": [
            {"label": "kv", "type": "keyvalue", "content": [{"key": "k", "value": None}]},
        ]}
        sections, _ = ai_sections.normalize_sections(parsed)
        assert sections[0]["content"] == [{"key": "k", "value": ""}]
