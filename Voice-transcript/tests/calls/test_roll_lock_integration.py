"""Integration test for the roll lead-picker distributed lock.

Covers (per spec 021-redis-cache-and-lock task T021):
  When `lock_service.acquire` returns None (lock held by another process)
  AND `settings.WORKERS > 1`, calling `_advance_roll`:
    * MUST NOT enter the lead-pick body (no `_get_next_lead` call, no
      `_fire_call` call).
    * MUST set `campaign_settings.roll_paused = True` so the cross-process
      pause signal carries the auto-pause state.
    * MUST record a lock-failure timestamp so `get_roll_status` can derive
      pause_reason='coordinator_unavailable'.

This is a unit test with the DB session and lock_service mocked — it does
NOT require a real Redis or a real database. Mirrors the project's testing
preference (basic sync tests over end-to-end).
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.services import roll_service
from app.services.roll_service import RollService


ORG_ID = uuid4()
CAMPAIGN_ID = uuid4()
USER_ID = uuid4()


def _make_settings_obj():
    """Build a minimal CampaignSettings stand-in with the fields the picker reads."""
    obj = MagicMock()
    obj.roll_paused = False
    obj.roll_paused_at = None
    obj.roll_active = True
    return obj


def _make_user():
    user = MagicMock()
    user.user_id = USER_ID
    user.org_id = ORG_ID
    user.role = "admin"
    return user


def test_advance_roll_yields_without_dialing_when_lock_unavailable_and_workers_gt_1():
    """SC-005 invariant: no duplicate dials under multi-process operation.

    When the lock cannot be acquired (lock held elsewhere OR RedisError) AND
    WORKERS>1, the picker MUST pause the roll instead of falling through to
    dial.
    """
    db = AsyncMock()
    db.commit = AsyncMock()
    user = _make_user()
    settings_obj = _make_settings_obj()

    # Track whether the dialing path was reached.
    dialing_path_calls = {"n": 0}

    async def _fail_if_called(*args, **kwargs):
        dialing_path_calls["n"] += 1
        return None

    with patch.object(RollService, "_get_settings", new=AsyncMock(return_value=settings_obj)), \
         patch.object(RollService, "_get_next_lead", new=AsyncMock(side_effect=_fail_if_called)), \
         patch.object(RollService, "_fire_call", new=AsyncMock(side_effect=_fail_if_called)), \
         patch.object(roll_service.lock_service, "acquire", new=AsyncMock(return_value=None)), \
         patch.object(roll_service.lock_service, "release", new=AsyncMock(return_value=False)), \
         patch.object(roll_service.settings, "WORKERS", 2):
        asyncio.run(RollService._advance_roll(
            db=db, campaign_id=CAMPAIGN_ID, current_user=user,
        ))

    # Critical invariant: no dialing path was reached.
    assert dialing_path_calls["n"] == 0, (
        "Lead-pick body MUST NOT run when the lock is unavailable and WORKERS>1"
    )

    # The picker MUST flip roll_paused to True so the cross-process pause
    # signal carries the auto-pause state.
    assert settings_obj.roll_paused is True
    assert isinstance(settings_obj.roll_paused_at, datetime)
    db.commit.assert_awaited()

    # And the failure timestamp must be recorded so get_roll_status can derive
    # pause_reason='coordinator_unavailable'.
    assert roll_service._was_recent_lock_failure(ORG_ID, CAMPAIGN_ID) is True

    # Cleanup: drop the entry so other tests in the same suite do not see it.
    roll_service._RECENT_LOCK_FAILURES.pop((ORG_ID, CAMPAIGN_ID), None)


def test_advance_roll_proceeds_when_lock_acquired():
    """Happy path: lock acquired → dialing body runs → lock released in finally."""
    db = AsyncMock()
    db.commit = AsyncMock()
    user = _make_user()
    settings_obj = _make_settings_obj()
    fake_lead = MagicMock()
    fake_lead.name = "Alice"
    fake_lead.phone_number = "+972500000001"

    release_mock = AsyncMock(return_value=True)
    acquire_mock = AsyncMock(return_value="deadbeef" * 4)  # 32-char token
    fire_mock = AsyncMock()

    with patch.object(RollService, "_get_settings", new=AsyncMock(return_value=settings_obj)), \
         patch.object(RollService, "_get_next_lead", new=AsyncMock(return_value=fake_lead)), \
         patch.object(RollService, "_fire_call", new=fire_mock), \
         patch.object(roll_service.lock_service, "acquire", new=acquire_mock), \
         patch.object(roll_service.lock_service, "release", new=release_mock), \
         patch.object(roll_service.settings, "WORKERS", 2):
        asyncio.run(RollService._advance_roll(
            db=db, campaign_id=CAMPAIGN_ID, current_user=user,
        ))

    # Dialed exactly once.
    fire_mock.assert_awaited_once()
    # Released the lock we acquired.
    release_mock.assert_awaited_once()
    args, _ = release_mock.call_args
    assert args[1] == "deadbeef" * 4  # released with the same token


def test_advance_roll_skips_when_paused_flag_is_already_set():
    """Cross-process pause signal (Clarifications Q4): when another process
    flipped `roll_paused=True`, the lock holder MUST NOT proceed."""
    db = AsyncMock()
    user = _make_user()
    settings_obj = _make_settings_obj()
    settings_obj.roll_paused = True  # someone else flipped it

    acquire_mock = AsyncMock(return_value="should-not-be-called")
    fire_mock = AsyncMock()

    with patch.object(RollService, "_get_settings", new=AsyncMock(return_value=settings_obj)), \
         patch.object(RollService, "_fire_call", new=fire_mock), \
         patch.object(roll_service.lock_service, "acquire", new=acquire_mock):
        asyncio.run(RollService._advance_roll(
            db=db, campaign_id=CAMPAIGN_ID, current_user=user,
        ))

    # Picker returned early; no acquire attempted; no dial fired.
    acquire_mock.assert_not_awaited()
    fire_mock.assert_not_awaited()


def test_advance_roll_falls_through_without_lock_in_single_process_mode():
    """WORKERS=1: lock unavailable is tolerated (single-writer assumption
    already holds). The picker proceeds with the dialing body."""
    db = AsyncMock()
    db.commit = AsyncMock()
    user = _make_user()
    settings_obj = _make_settings_obj()
    fake_lead = MagicMock()
    fake_lead.name = "Bob"
    fake_lead.phone_number = "+972500000002"

    acquire_mock = AsyncMock(return_value=None)
    release_mock = AsyncMock()
    fire_mock = AsyncMock()

    with patch.object(RollService, "_get_settings", new=AsyncMock(return_value=settings_obj)), \
         patch.object(RollService, "_get_next_lead", new=AsyncMock(return_value=fake_lead)), \
         patch.object(RollService, "_fire_call", new=fire_mock), \
         patch.object(roll_service.lock_service, "acquire", new=acquire_mock), \
         patch.object(roll_service.lock_service, "release", new=release_mock), \
         patch.object(roll_service.settings, "WORKERS", 1):
        asyncio.run(RollService._advance_roll(
            db=db, campaign_id=CAMPAIGN_ID, current_user=user,
        ))

    # Dialed once even though we did not hold a token.
    fire_mock.assert_awaited_once()
    # No release attempt — we never held the lock.
    release_mock.assert_not_awaited()
    # Pause flag NOT flipped in single-process mode.
    assert settings_obj.roll_paused is False
