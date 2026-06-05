"""Shared AI-prompt resolution (feature 035 — customizable AI output).

Three independent code paths produce a summary, plus the briefing service. Each
must resolve the effective prompt the same way, so the precedence lives here once:

    campaign override  ->  org-level default  ->  system default

An empty / whitespace-only string counts as "not set" (matches the existing
``if override and override.strip()`` checks scattered through the codebase).
These functions are pure (no DB / no I/O) so they are trivially unit-testable.
"""
from typing import Optional


def _resolve(
    campaign_override: Optional[str],
    org_default: Optional[str],
    system_default: str,
) -> tuple[str, str]:
    """Return ``(effective_prompt, version)``.

    version ∈ ``campaign_override`` | ``org_default`` | ``default``.
    """
    if campaign_override and campaign_override.strip():
        return campaign_override.strip(), "campaign_override"
    if org_default and org_default.strip():
        return org_default.strip(), "org_default"
    return system_default, "default"


def resolve_summary_prompt(
    campaign_override: Optional[str],
    org_default: Optional[str],
    *,
    system_default: str,
) -> tuple[str, str]:
    return _resolve(campaign_override, org_default, system_default)


def resolve_briefing_prompt(
    campaign_override: Optional[str],
    org_default: Optional[str],
    *,
    system_default: str,
) -> tuple[str, str]:
    return _resolve(campaign_override, org_default, system_default)


def substitute_placeholders(prompt: str, **values: str) -> str:
    """Replace ``{key}`` tokens with the provided string values.

    Each value must already be the final string the caller wants substituted
    (callers supply their own fallbacks, e.g. ``campaign_name or "לא ידוע"``).
    Tokens with no matching value are left untouched.
    """
    result = prompt
    for key, value in values.items():
        result = result.replace("{" + key + "}", value if value is not None else "")
    return result
