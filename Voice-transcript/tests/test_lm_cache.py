"""Tests for new LM/contacts cache key helpers and invalidation helpers (spec 022)."""
from uuid import UUID

ORG_ID  = "11111111-1111-1111-1111-111111111111"
CAMP_ID = "22222222-2222-2222-2222-222222222222"
LEAD_ID = "33333333-3333-3333-3333-333333333333"


def test_lm_leads_key_format():
    from app.services.dashboard_service import _lm_leads_key
    assert _lm_leads_key(ORG_ID, CAMP_ID) == f"lm:leads:{ORG_ID}:{CAMP_ID}"


def test_lm_stats_key_format():
    from app.services.dashboard_service import _lm_stats_key
    assert _lm_stats_key(ORG_ID, CAMP_ID) == f"lm:stats:{ORG_ID}:{CAMP_ID}"


def test_lm_timeline_key_format():
    from app.services.dashboard_service import _lm_timeline_key
    assert _lm_timeline_key(ORG_ID, LEAD_ID) == f"lm:timeline:{ORG_ID}:{LEAD_ID}"


def test_lm_timeline_full_key_format():
    from app.services.dashboard_service import _lm_timeline_full_key
    assert _lm_timeline_full_key(ORG_ID, LEAD_ID) == f"lm:timeline_full:{ORG_ID}:{LEAD_ID}"


def test_contacts_list_key_format():
    from app.services.dashboard_service import _contacts_list_key
    assert _contacts_list_key(ORG_ID) == f"contacts:list:{ORG_ID}"


# ── Async tests (use asyncio.run — no pytest-asyncio in this project) ─────────

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch


def test_get_campaign_stats_calls_get_or_set_with_correct_key():
    """get_campaign_stats must delegate to cache.get_or_set with the lm:stats key."""
    from app.services.lead_management_service import LeadManagementService
    from app.services.dashboard_service import _lm_stats_key

    fake_stats = {
        "total_leads": 10, "pending": 5, "answered": 2,
        "not_relevant": 1, "closed_deals": 1, "follow_up": 1, "do_not_call": 0,
    }
    org_id  = UUID(ORG_ID)
    camp_id = UUID(CAMP_ID)

    user = MagicMock(org_id=org_id)
    db   = AsyncMock()

    async def _run():
        with patch("app.core.cache.get_or_set", new=AsyncMock(return_value=fake_stats)) as mock_gos, \
             patch.object(LeadManagementService, "_get_campaign", new=AsyncMock()):
            result = await LeadManagementService.get_campaign_stats(db, camp_id, user)
        mock_gos.assert_called_once()
        call_args = mock_gos.call_args
        # cache_key is positional arg 0; ttl_seconds is a keyword arg
        assert call_args[0][0] == _lm_stats_key(org_id, camp_id)
        assert call_args.kwargs["ttl_seconds"] == 900
        assert result == fake_stats

    asyncio.run(_run())
