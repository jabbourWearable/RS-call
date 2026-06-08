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


def test_get_timeline_full_uses_cache_for_default_params():
    """get_timeline_full caches when page=1, page_size>=200, event_type=None."""
    from app.services.timeline_service import TimelineService
    from app.services.dashboard_service import _lm_timeline_full_key

    fake_timeline = {
        "lead_id": LEAD_ID,
        "total_events": 3,
        "page": 1,
        "page_size": 200,
        "lead_summary": {},
        "events": [],
    }
    org_id  = UUID(ORG_ID)
    lead_id = UUID(LEAD_ID)

    user = MagicMock(org_id=org_id)
    db   = AsyncMock()
    fake_lead = MagicMock()

    async def _run():
        with patch("app.core.cache.get_or_set", new=AsyncMock(return_value=fake_timeline)) as mock_gos, \
             patch.object(TimelineService, "_get_lead", new=AsyncMock(return_value=fake_lead)):
            result = await TimelineService.get_timeline_full(db, lead_id, user, page=1, page_size=200)
        mock_gos.assert_called_once()
        call_args = mock_gos.call_args
        assert call_args[0][0] == _lm_timeline_full_key(org_id, lead_id)
        assert call_args.kwargs["ttl_seconds"] == 900
        assert result == fake_timeline

    asyncio.run(_run())


def test_get_timeline_full_bypasses_cache_for_filtered_call():
    """When event_type is set, caching is skipped entirely."""
    from app.services.timeline_service import TimelineService

    fake_lead = MagicMock()
    fake_events: list = []

    async def _run():
        with patch("app.core.cache.get_or_set", new=AsyncMock()) as mock_gos, \
             patch.object(TimelineService, "_get_lead", new=AsyncMock(return_value=fake_lead)), \
             patch.object(TimelineService, "_collect_events", new=AsyncMock(return_value=fake_events)), \
             patch.object(TimelineService, "_get_user", new=AsyncMock(return_value=None)):
            await TimelineService.get_timeline_full(
                AsyncMock(), UUID(LEAD_ID), MagicMock(org_id=UUID(ORG_ID)),
                page=1, page_size=200, event_type="call",
            )
        mock_gos.assert_not_called()

    asyncio.run(_run())


def test_list_leads_route_caches_all_mode_no_search():
    """list_leads route handler uses cache when all=True and no search query."""
    from app.api.v1.leads import list_leads
    from app.services.dashboard_service import _lm_leads_key

    org_id  = UUID(ORG_ID)
    camp_id = UUID(CAMP_ID)

    fake_page = {
        "items": [], "total": 0, "page": 1,
        "page_size": 0, "truncated": False,
    }
    user = MagicMock(org_id=org_id)
    db   = AsyncMock()

    async def _run():
        with patch("app.core.cache.get_or_set", new=AsyncMock(return_value=fake_page)) as mock_gos:
            result = await list_leads(
                campaign_id=camp_id, page=1, page_size=1000,
                all=True, q=None, db=db, current_user=user,
            )
        mock_gos.assert_called_once()
        call_args = mock_gos.call_args
        assert call_args[0][0] == _lm_leads_key(org_id, camp_id)
        assert call_args.kwargs["ttl_seconds"] == 900
        assert result == fake_page

    asyncio.run(_run())


def test_list_leads_route_skips_cache_when_search_query_present():
    """When q is set, the route handler must NOT call cache.get_or_set."""
    from app.api.v1.leads import list_leads

    user = MagicMock(org_id=UUID(ORG_ID))
    db   = AsyncMock()
    fake_items: list = []

    async def _run():
        with patch("app.core.cache.get_or_set", new=AsyncMock()) as mock_gos, \
             patch("app.services.lead_service.LeadService.list_leads",
                   new=AsyncMock(return_value=(fake_items, 0, False))):
            await list_leads(
                campaign_id=UUID(CAMP_ID), page=1, page_size=50,
                all=False, q="search", db=db, current_user=user,
            )
        mock_gos.assert_not_called()

    asyncio.run(_run())


def test_list_contacts_route_caches_default_params():
    """list_contacts route caches when page=1, page_size=50, no search, not all_mode."""
    from app.api.v1.contacts import list_contacts
    from app.services.dashboard_service import _contacts_list_key

    org_id = UUID(ORG_ID)
    fake_page = {
        "items": [], "total": 0, "page": 1,
        "page_size": 0, "truncated": False,
    }
    user = MagicMock(org_id=org_id)
    db   = AsyncMock()

    async def _run():
        with patch("app.core.cache.get_or_set", new=AsyncMock(return_value=fake_page)) as mock_gos:
            result = await list_contacts(
                page=1, page_size=50, all=False, q=None, db=db, current_user=user,
            )
        mock_gos.assert_called_once()
        call_args = mock_gos.call_args
        assert call_args[0][0] == _contacts_list_key(org_id)
        assert call_args.kwargs["ttl_seconds"] == 120
        assert result == fake_page

    asyncio.run(_run())


def test_list_contacts_route_skips_cache_when_search_present():
    """When q is provided, cache is bypassed."""
    from app.api.v1.contacts import list_contacts

    async def _run():
        with patch("app.core.cache.get_or_set", new=AsyncMock()) as mock_gos, \
             patch("app.services.contact_service.ContactService.list_contacts",
                   new=AsyncMock(return_value=([], 0, False))):
            await list_contacts(
                page=1, page_size=50, all=False, q="alice",
                db=AsyncMock(), current_user=MagicMock(org_id=UUID(ORG_ID)),
            )
        mock_gos.assert_not_called()

    asyncio.run(_run())
