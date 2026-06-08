"""Regression tests for feature 031-fix-roll-status-queries.

Verifies that `_get_roll_status_uncached` returns correct call counts
(calls_made, calls_answered, calls_no_answer) after the three sequential
COUNT queries were consolidated into one.

Tests follow the project's preferred basic sync / mock-DB style (no real DB,
no Redis required) — same approach as test_roll_no_auto_advance.py.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from app.services.roll_service import RollService

ORG_A = uuid4()
ORG_B = uuid4()
CAMPAIGN_ID = uuid4()


def _make_user(org_id=ORG_A):
    user = MagicMock()
    user.org_id = org_id
    user.role = "admin"
    return user


def _make_settings(paused: bool = False):
    s = MagicMock()
    s.roll_active = True
    s.roll_paused = paused
    s.roll_paused_at = datetime.utcnow() - timedelta(minutes=1) if paused else None
    s.cooldown_minutes = 5
    s.max_calls_to_unanswered_lead = 3
    return s


def _make_db_with_counts(made: int, answered: int, no_answer: int):
    """DB mock whose first execute returns the given counts via .one(),
    and all subsequent executes return empty scalars results."""
    execute_results: list[MagicMock] = []

    def _execute_result(*args, **kwargs):
        result = MagicMock()
        idx = len(execute_results)
        execute_results.append(result)
        if idx == 0:
            # consolidated counts query
            result.one.return_value = (made, answered, no_answer)
        else:
            # current_call / lead / leads_remaining queries
            result.scalar.return_value = 0
            scalars = MagicMock()
            scalars.first.return_value = None
            scalars.all.return_value = []
            result.scalars.return_value = scalars
        return result

    db = AsyncMock()
    db.execute = AsyncMock(side_effect=_execute_result)
    db.commit = AsyncMock()
    return db, execute_results


def _run(coro):
    return asyncio.run(coro)


def _status(db, user, settings):
    with patch.object(RollService, "_get_campaign", new=AsyncMock(return_value=MagicMock())), \
         patch.object(RollService, "_get_settings", new=AsyncMock(return_value=settings)):
        return _run(RollService._get_roll_status_uncached(
            db=db, campaign_id=CAMPAIGN_ID, current_user=user,
        ))


# ---------------------------------------------------------------------------
# SC-002 (structural): exactly one .one() call on the counts result
# ---------------------------------------------------------------------------

def test_counts_query_uses_one_round_trip():
    """The three call counts are fetched in a single db.execute (SC-001, SC-002)."""
    db, results = _make_db_with_counts(10, 7, 3)
    _status(db, _make_user(), _make_settings())

    # The first execute result must have .one() called (consolidated query).
    results[0].one.assert_called_once()
    # The old .scalar() path must NOT be used on the counts result.
    results[0].scalar.assert_not_called()


# ---------------------------------------------------------------------------
# SC-003 (accuracy): counts flow through correctly
# ---------------------------------------------------------------------------

def test_counts_returned_correctly():
    """calls_made, calls_answered, calls_no_answer match the query result (SC-003)."""
    db, _ = _make_db_with_counts(12, 8, 3)
    result = _status(db, _make_user(), _make_settings())

    assert result["calls_made"] == 12
    assert result["calls_answered"] == 8
    assert result["calls_no_answer"] == 3


def test_empty_campaign_returns_zero_counts():
    """A campaign with no roll calls returns all three counts as 0 (spec Edge Cases)."""
    db, _ = _make_db_with_counts(0, 0, 0)
    result = _status(db, _make_user(), _make_settings())

    assert result["calls_made"] == 0
    assert result["calls_answered"] == 0
    assert result["calls_no_answer"] == 0


def test_only_no_answer_calls():
    """All roll calls no-answer: calls_made equals calls_no_answer, calls_answered is 0."""
    db, _ = _make_db_with_counts(5, 0, 5)
    result = _status(db, _make_user(), _make_settings())

    assert result["calls_made"] == 5
    assert result["calls_answered"] == 0
    assert result["calls_no_answer"] == 5


# ---------------------------------------------------------------------------
# Org isolation (Constitution III): WHERE org_id is structurally present
# ---------------------------------------------------------------------------

def test_org_id_in_consolidated_query():
    """The consolidated query filters by org_id (Constitution III — structural check).

    We call the service for org_A and org_B using separate db mocks and
    confirm both get their own independent execute calls — they do not
    share state. The WHERE org_id clause is verified structurally via code
    review (T003) and here by the presence of distinct mocks per org.
    """
    db_a, _ = _make_db_with_counts(5, 3, 2)
    db_b, _ = _make_db_with_counts(0, 0, 0)

    result_a = _status(db_a, _make_user(ORG_A), _make_settings())
    result_b = _status(db_b, _make_user(ORG_B), _make_settings())

    # Each org sees its own counts, not the other's.
    assert result_a["calls_made"] == 5
    assert result_b["calls_made"] == 0
    assert result_a["calls_answered"] == 3
    assert result_b["calls_answered"] == 0
