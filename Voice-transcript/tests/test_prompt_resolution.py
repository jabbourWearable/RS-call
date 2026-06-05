"""Sync unit tests for the 3-level prompt resolver (feature 035).

Pure functions — no DB, no LLM.
"""
from app.services.prompt_resolution import (
    resolve_summary_prompt,
    resolve_briefing_prompt,
    substitute_placeholders,
)

SYS = "SYSTEM DEFAULT"


class TestResolveSummaryPrompt:
    def test_campaign_override_wins(self):
        prompt, version = resolve_summary_prompt("CAMPAIGN", "ORG", system_default=SYS)
        assert prompt == "CAMPAIGN"
        assert version == "campaign_override"

    def test_org_default_when_no_campaign(self):
        prompt, version = resolve_summary_prompt(None, "ORG", system_default=SYS)
        assert prompt == "ORG"
        assert version == "org_default"

    def test_system_default_when_neither(self):
        prompt, version = resolve_summary_prompt(None, None, system_default=SYS)
        assert prompt == SYS
        assert version == "default"

    def test_empty_string_counts_as_unset(self):
        prompt, version = resolve_summary_prompt("   ", "  ", system_default=SYS)
        assert prompt == SYS
        assert version == "default"

    def test_whitespace_campaign_falls_through_to_org(self):
        prompt, version = resolve_summary_prompt("  ", "ORG", system_default=SYS)
        assert prompt == "ORG"
        assert version == "org_default"

    def test_override_is_stripped(self):
        prompt, _ = resolve_summary_prompt("  CAMPAIGN  ", None, system_default=SYS)
        assert prompt == "CAMPAIGN"


class TestResolveBriefingPrompt:
    def test_same_precedence_as_summary(self):
        assert resolve_briefing_prompt("C", "O", system_default=SYS) == ("C", "campaign_override")
        assert resolve_briefing_prompt(None, "O", system_default=SYS) == ("O", "org_default")
        assert resolve_briefing_prompt(None, None, system_default=SYS) == (SYS, "default")


class TestSubstitutePlaceholders:
    def test_replaces_known_tokens(self):
        out = substitute_placeholders(
            "Hello {campaign_name} — {campaign_description}",
            campaign_name="Acme",
            campaign_description="real estate",
        )
        assert out == "Hello Acme — real estate"

    def test_leaves_unknown_tokens_untouched(self):
        out = substitute_placeholders("{transcript} and {unknown}", transcript="T")
        assert out == "T and {unknown}"

    def test_none_value_becomes_empty(self):
        out = substitute_placeholders("[{campaign_description}]", campaign_description=None)
        assert out == "[]"
