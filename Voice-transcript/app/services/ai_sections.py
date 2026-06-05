"""Generic AI-output "sections" envelope (feature 035 — customizable AI output).

The summary prompt is told to return a JSON envelope:

    {"sections": [
        {"label": "מטרת השיחה", "type": "text",     "content": "..."},
        {"label": "נושאים",     "type": "list",     "content": ["...", "..."]},
        {"label": "לוגיסטיקה",  "type": "keyvalue", "content": [{"key": "...", "value": "..."}]}
    ]}

This module is the single place that extracts JSON from a raw LLM completion and
normalizes it into a clean, render-safe sections list. It is pure (no DB / no I/O)
so it is trivially unit-testable. The frontend renders whatever sections survive
normalization, in order — that is what lets each client return "whatever they want".
"""
import json
import re
from typing import Any, Optional

# Closed set of section types the frontend knows how to render. Anything else is
# dropped during normalization so a stray/invented type can never reach the UI.
ALLOWED_TYPES = {"text", "list", "keyvalue"}

# Defensive caps so a runaway completion can't bloat a row or the timeline.
MAX_SECTIONS = 20
MAX_LIST_ITEMS = 50
MAX_FIELD_LEN = 1000  # matches the legacy LLMService cap


def parse_json(raw: str) -> dict:
    """Best-effort extract a JSON object from a raw LLM completion.

    Handles ```json fenced blocks and a greedy ``{...}`` fallback. Returns ``{}``
    when nothing parseable is found (callers treat that as "failed"). Always
    returns a dict — a bare-list / scalar completion yields ``{}``.
    """
    if not raw or not isinstance(raw, str):
        return {}
    try:
        clean = raw.strip().replace("```json", "").replace("```", "").strip()
        parsed = json.loads(clean)
        return parsed if isinstance(parsed, dict) else {}
    except (json.JSONDecodeError, ValueError):
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if match:
            try:
                parsed = json.loads(match.group())
                return parsed if isinstance(parsed, dict) else {}
            except (json.JSONDecodeError, ValueError):
                pass
        return {}


def is_envelope(parsed: Any) -> bool:
    """True iff ``parsed`` looks like the generic sections envelope.

    Used to branch between the new generic path and the legacy 6-key path: an
    override still emitting old-style JSON has no ``sections`` list and falls back.
    """
    return isinstance(parsed, dict) and isinstance(parsed.get("sections"), list)


def normalize_sections(parsed: dict) -> tuple[Optional[list], str]:
    """Validate + clean a sections envelope.

    Returns ``(sections, status)`` where status is:
      - ``"available"``: at least one well-formed section survived
      - ``"empty"``:     it was a sections envelope but nothing survived
      - ``"failed"``:    not a sections envelope at all
    """
    if not is_envelope(parsed):
        return None, "failed"

    cleaned: list = []
    for section in parsed["sections"][:MAX_SECTIONS]:
        norm = _normalize_one(section)
        if norm is not None:
            cleaned.append(norm)

    if not cleaned:
        return None, "empty"
    return cleaned, "available"


def _truncate(value: Any) -> str:
    return str(value).strip()[:MAX_FIELD_LEN]


def _normalize_one(section: Any) -> Optional[dict]:
    """Normalize a single section, or return None if it is malformed."""
    if not isinstance(section, dict):
        return None

    label = section.get("label")
    stype = section.get("type")
    content = section.get("content")

    if not isinstance(label, str) or not label.strip():
        return None
    if stype not in ALLOWED_TYPES:
        return None
    label = _truncate(label)

    if stype == "text":
        if not isinstance(content, str) or not content.strip():
            return None
        return {"label": label, "type": "text", "content": _truncate(content)}

    if stype == "list":
        if not isinstance(content, list):
            return None
        items = [
            _truncate(item)
            for item in content[:MAX_LIST_ITEMS]
            if isinstance(item, (str, int, float)) and str(item).strip()
        ]
        if not items:
            return None
        return {"label": label, "type": "list", "content": items}

    if stype == "keyvalue":
        if not isinstance(content, list):
            return None
        pairs = []
        for item in content[:MAX_LIST_ITEMS]:
            if not isinstance(item, dict):
                continue
            key = item.get("key")
            if not isinstance(key, str) or not key.strip():
                continue
            value = item.get("value")
            value_str = "" if value is None else _truncate(value)
            pairs.append({"key": _truncate(key), "value": value_str})
        if not pairs:
            return None
        return {"label": label, "type": "keyvalue", "content": pairs}

    return None
