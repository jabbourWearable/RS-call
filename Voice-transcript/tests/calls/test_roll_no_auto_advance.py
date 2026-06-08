"""Unit test for feature 026-force-status-update (FR-002a).

A roll that is paused awaiting an agent status update MUST stay paused
indefinitely. Reading the roll status — even long after the pause began —
MUST NOT trigger a time-based auto-advance to the next lead.

Before this feature, `_get_roll_status_uncached` auto-proceeded once the pause
exceeded a 60-second timeout. That timeout has been removed; this test guards
against its reintroduction.

Basic sync test with the DB session mocked — no real Redis or database
(mirrors the project's testing preference and the sibling
`test_roll_lock_integration.py`).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from app.services.roll_service import RollService


ORG_ID = uuid4()
CAMPAIGN_ID = uuid4()
USER_ID = uuid4()


def _make_settings_obj():
    obj = MagicMock()
    obj.roll_active = True
    obj.roll_paused = True
    # Paused well beyond the old 60s timeout window.
    obj.roll_paused_at = datetime.utcnow() - timedelta(minutes=10)
    obj.cooldown_minutes = 5
    obj.max_calls_to_unanswered_lead = 3
    return obj


def _make_user():
    user = MagicMock()
    user.user_id = USER_ID
    user.org_id = ORG_ID
    user.role = "admin"
    return user


def _make_db():
    """A db whose execute() returns a result usable as scalar / scalars."""
    db = AsyncMock()

    def _execute_result(*args, **kwargs):
        result = MagicMock()
        result.scalar.return_value = 0
        result.one.return_value = (0, 0, 0)
        scalars = MagicMock()
        scalars.first.return_value = None
        scalars.all.return_value = []
        result.scalars.return_value = scalars
        return result

    db.execute = AsyncMock(side_effect=_execute_result)
    db.commit = AsyncMock()
    return db


def test_get_roll_status_does_not_auto_advance_when_paused_past_old_timeout():
    """FR-002a: a long-paused roll stays paused; no auto-advance fires."""
    db = _make_db()
    user = _make_user()
    settings_obj = _make_settings_obj()

    advance_mock = AsyncMock()

    with patch.object(RollService, "_get_campaign", new=AsyncMock(return_value=MagicMock())), \
         patch.object(RollService, "_get_settings", new=AsyncMock(return_value=settings_obj)), \
         patch.object(RollService, "_advance_roll", new=advance_mock):
        result = asyncio.run(RollService._get_roll_status_uncached(
            db=db, campaign_id=CAMPAIGN_ID, current_user=user,
        ))

    # The core invariant: the timeout-driven advance must never run.
    advance_mock.assert_not_awaited()

    # The roll remains paused; the pause flag is never cleared by a read.
    assert settings_obj.roll_paused is True
    assert result["roll_paused"] is True
    assert result["roll_active"] is True
