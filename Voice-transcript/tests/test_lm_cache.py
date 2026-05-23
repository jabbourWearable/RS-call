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
