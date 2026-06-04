"""Stateless prompt-testing service for feature 035-campaign-prompt-studio (US3).

Runs an owner-supplied (sandbox) prompt against sample input and returns the AI
output WITHOUT reading or writing any stored campaign data. Used by the inline
"Test this prompt" studio so owners can iterate on the AI Summary / Lead
Briefing prompts before saving them to a campaign.

The summary path reuses ``LLMService.analyze_call`` (so the test mirrors the
exact production summary pipeline, including JSON section parsing); the briefing
path uses a raw ``LLMClient.complete`` (the briefing generator is a free-text
completion). Any LLM/transport failure is caught and surfaced as a structured
``status="error"`` payload so the panel stays usable (FR-023).
"""
from app.services.llm_service import LLMService
from app.integrations.llm_client import LLMClient


async def run_prompt_test(prompt_type: str, prompt_text: str, sample_input: str) -> dict:
    """Execute one prompt test. Returns a dict shaped like PromptTestResponse."""
    try:
        if prompt_type == "summary":
            result = await LLMService(model="fast").analyze_call(
                sample_input, prompt_override=prompt_text
            )
            return {
                "prompt_type": "summary",
                "status": "success",
                "summary_sections": result.get("summary_sections"),
                "output_text": None,
                "input_tokens": result.get("input_tokens"),
                "output_tokens": result.get("output_tokens"),
                "error": None,
            }

        # briefing — raw free-text completion (D4/D5).
        output_text = LLMClient(model="fast").complete(
            system_prompt=prompt_text,
            user_prompt=sample_input,
            temperature=0.3,
            max_tokens=400,
        )
        return {
            "prompt_type": "briefing",
            "status": "success",
            "summary_sections": None,
            "output_text": output_text,
            "input_tokens": None,
            "output_tokens": None,
            "error": None,
        }
    except Exception:  # noqa: BLE001 — any AI/transport failure must not 500 the panel.
        return {
            "prompt_type": prompt_type,
            "status": "error",
            "summary_sections": None,
            "output_text": None,
            "input_tokens": None,
            "output_tokens": None,
            "error": "AI service unavailable",
        }
