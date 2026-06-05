import json
from typing import Any, Optional
from app.integrations.llm_client import LLMClient
from app.services import ai_sections
from app.services.prompt_resolution import substitute_placeholders

_KNOWN_SECTION_KEYS = {"purpose", "main_topics", "resolution", "follow_ups", "logistics", "action_items"}
_MAX_FIELD_LEN = 1000


class LLMService:
    SYSTEM_PROMPT = (
        "You are an expert CRM Call Analyst. "
        "Analyze sales calls and return ONLY a valid JSON object. "
        "All text values must be written in Hebrew."
    )

    # The default prompt produces the generic "sections" envelope (feature 035 —
    # customizable AI output) with the same six sections users saw before, so the
    # out-of-the-box experience is visually unchanged. An owner override is free to
    # return any sections it likes; the frontend renders whatever survives
    # normalization. See app/services/ai_sections.py for the envelope contract.
    DEFAULT_SUMMARY_PROMPT = (
        "נתח את תמליל השיחה הבא והפק תובנות בפורמט JSON בלבד בעברית.\n\n"
        "החזר אך ורק JSON תקין עם מערך 'sections' של סעיפים. לכל סעיף יש 'label' "
        "(כותרת בעברית), 'type' (אחד מ: text / list / keyvalue) ו-'content' המתאים לסוג:\n"
        "{\n"
        '  "sections": [\n'
        '    {"label": "מטרת השיחה", "type": "text", "content": "מטרת השיחה ב-1-2 משפטים"},\n'
        '    {"label": "נושאים עיקריים", "type": "keyvalue", "content": [{"key": "כותרת הנושא", "value": "פירוט"}]},\n'
        '    {"label": "תוצאת השיחה", "type": "text", "content": "הפתרון או התוצאה"},\n'
        '    {"label": "מעקבים", "type": "list", "content": ["פעולת המשך 1", "פעולת המשך 2"]},\n'
        '    {"label": "לוגיסטיקה", "type": "keyvalue", "content": [{"key": "זמן הפגישה", "value": "..."}, {"key": "מיקום", "value": "..."}, {"key": "הערות", "value": "..."}]},\n'
        '    {"label": "משימות לביצוע", "type": "list", "content": ["משימה 1"]}\n'
        "  ]\n"
        "}\n\n"
        "כללים חשובים:\n"
        "- 'type' חייב להיות אחד מ: text, list, keyvalue בלבד.\n"
        "- 'content' עבור text הוא מחרוזת; עבור list מערך מחרוזות; עבור keyvalue מערך של {key, value}.\n"
        "- אם אין מידע לסעיף מסוים, השמט את הסעיף כולו (אל תכלול אותו ב-sections).\n"
        "- אל תמציא מידע שלא נמצא בתמליל.\n"
        "- כל הטקסטים חייבים להיות בעברית.\n\n"
        "תמליל השיחה:\n{transcript}"
    )

    def __init__(self, model: str = "fast"):
        self.client = LLMClient(model=model)

    async def analyze_call(
        self,
        call_data: Any,
        prompt_override: Optional[str] = None,
        *,
        prompt_version: str = "default",
        agent_name: str = "",
        customer_name: str = "",
        campaign_name: str = "",
        campaign_description: str = "",
        call_duration: str = "",
    ) -> dict:
        if not call_data:
            return self._empty_call_result(prompt_version=prompt_version)

        if isinstance(call_data, str):
            transcript_text = call_data
        else:
            transcript_text = json.dumps(call_data, ensure_ascii=False, indent=2)

        is_override = bool(prompt_override and prompt_override.strip())
        base_prompt = prompt_override.strip() if is_override else self.DEFAULT_SUMMARY_PROMPT

        if "{transcript}" in base_prompt:
            user_prompt = base_prompt.replace("{transcript}", transcript_text)
        else:
            user_prompt = base_prompt + "\n\nתמליל השיחה:\n" + transcript_text

        user_prompt = substitute_placeholders(
            user_prompt,
            agent_name=agent_name or "לא ידוע",
            customer_name=customer_name or "לא ידוע",
            campaign_name=campaign_name or "לא ידוע",
            campaign_description=campaign_description or "לא ידוע",
            call_duration=call_duration or "לא ידוע",
        )

        try:
            raw, input_tokens, output_tokens = self.client.complete_with_usage(
                system_prompt=self.SYSTEM_PROMPT,
                user_prompt=user_prompt,
                temperature=0.2,
                max_tokens=3000,
            )
            print(f"🤖 LLM raw response:\n{raw}")

            parsed = ai_sections.parse_json(raw)
            if ai_sections.is_envelope(parsed):
                # New generic envelope — render-anything path.
                sections, status = ai_sections.normalize_sections(parsed)
            else:
                # Legacy 6-key JSON (an override still emitting the old shape, or a
                # model that ignored the envelope instruction). Keep it working.
                sections, status = self._validate_sections(parsed)

            if status == "empty":
                return {
                    "summary_sections": None,
                    "summary_status": "empty",
                    "prompt_version_used": prompt_version,
                    "summary": raw or None,
                    "sentiment": "neutral",
                    "key_points": [],
                    "next_action": None,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                }

            if status == "failed":
                return self._failed_result(raw, prompt_version, input_tokens, output_tokens)

            return {
                "summary_sections": sections,
                "summary_status": "available",
                "prompt_version_used": prompt_version,
                "summary": None,
                "sentiment": "neutral",
                "key_points": [],
                "next_action": None,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
            }

        except Exception as e:
            print(f"❌ LLMService Error: {e}")
            return self._failed_result("", prompt_version)

    def _validate_sections(self, parsed: dict) -> tuple[Optional[dict], str]:
        """Return (sections, status) where status is one of:
        - "available": sections has meaningful content
        - "empty":     parsed JSON matches the schema but every field is null/empty
        - "failed":    JSON could not be parsed or didn't match the schema at all
        """
        if not parsed:
            return None, "failed"

        known = {k: v for k, v in parsed.items() if k in _KNOWN_SECTION_KEYS}
        if not known:
            return None, "failed"

        has_content = (
            known.get("purpose")
            or known.get("resolution")
            or (known.get("main_topics") and len(known["main_topics"]) > 0)
            or (known.get("action_items") and len(known["action_items"]) > 0)
        )
        if not has_content:
            return None, "empty"

        return self._truncate_sections(known), "available"

    def _truncate_sections(self, sections: dict) -> dict:
        result = {}
        for key, value in sections.items():
            if isinstance(value, str):
                result[key] = value[:_MAX_FIELD_LEN] if value else value
            elif isinstance(value, list):
                cleaned = []
                for item in value:
                    if isinstance(item, str):
                        cleaned.append(item[:_MAX_FIELD_LEN])
                    elif isinstance(item, dict):
                        cleaned.append({k: (v[:_MAX_FIELD_LEN] if isinstance(v, str) and v else v)
                                        for k, v in item.items()})
                result[key] = cleaned
            elif isinstance(value, dict):
                result[key] = {k: (v[:_MAX_FIELD_LEN] if isinstance(v, str) and v else v)
                               for k, v in value.items()}
            else:
                result[key] = value
        return result

    def _failed_result(self, raw_text: str, prompt_version: str,
                       input_tokens: int = 0, output_tokens: int = 0) -> dict:
        return {
            "summary_sections": None,
            "summary_status": "failed",
            "prompt_version_used": prompt_version,
            "summary": raw_text or None,
            "sentiment": "neutral",
            "key_points": [],
            "next_action": None,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        }

    def _empty_call_result(self, prompt_version: str) -> dict:
        return {
            "summary_sections": None,
            "summary_status": "empty",
            "prompt_version_used": prompt_version,
            "summary": None,
            "sentiment": "neutral",
            "key_points": [],
            "next_action": None,
            "input_tokens": 0,
            "output_tokens": 0,
        }
