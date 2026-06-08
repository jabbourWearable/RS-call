"""Unit test for the feature-036 plan-capability change.

Briefings are now available on BOTH Free and Pro (the 30-minute cap, enforced
by plan_service.assert_ai_allowed, is what pauses AI for Free — not these
capability flags). Pure unit test, no DB.
"""
from app.core import plans


def test_free_is_ai_capable():
    assert plans.allows_briefing("free") is True   # changed in feature 036
    assert plans.allows_summary("free") is True


def test_pro_is_ai_capable():
    assert plans.allows_briefing("pro") is True
    assert plans.allows_summary("pro") is True


def test_free_minute_cap_is_30():
    assert plans.FREE_MINUTE_CAP == 30
