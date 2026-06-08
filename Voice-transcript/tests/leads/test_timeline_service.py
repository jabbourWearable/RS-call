"""Unit tests for app.services.timeline_service.TimelineService.

Example test added alongside the testing-setup work (see TESTING.md) — written
in the project's preferred basic-sync / mocked style: no DB, no network, async
driven via asyncio.run(). Demonstrates the cookbook patterns (pure formatters,
patch.object on a service method, a mocked async DB session for the 404 path).
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.services.timeline_service import TimelineService


def _run(coro):
    return asyncio.run(coro)


TS = datetime(2026, 6, 7, 10, 30, 0)


# ── Event formatters (pure — no DB) ──────────────────────────────────────────

class TestEventFormatters:
    def test_call_event_summary_vs_full(self):
        uid = uuid4()
        cid = uuid4()
        call = SimpleNamespace(
            direction="outbound", duration=42, status="completed",
            destination="+972500000001", is_roll=True, created_at=TS,
            user_id=uid, call_id=cid, recording_url="https://rec", twilio_sid="CA1",
            analysis=None,
        )

        summary = TimelineService._format_call_event(call, full=False)
        assert summary["type"] == "call"
        assert summary["event_id"] == str(cid)
        assert summary["timestamp"] == TS.isoformat()
        assert summary["_user_id"] == uid            # carried for later name resolution
        assert summary["data"]["duration"] == 42
        assert "recording_url" not in summary["data"]  # full-only field absent

        full = TimelineService._format_call_event(call, full=True)
        assert full["data"]["recording_url"] == "https://rec"
        assert full["data"]["twilio_sid"] == "CA1"
        assert full["data"]["call_id"] == str(cid)

    def test_comment_event(self):
        uid = uuid4()
        comid = uuid4()
        comment = SimpleNamespace(
            content="חזרתי ללקוח", comment_id=comid, created_at=TS, user_id=uid,
        )
        ev = TimelineService._format_comment_event(comment, full=True)
        assert ev["type"] == "comment"
        assert ev["event_id"] == str(comid)
        assert ev["data"]["content"] == "חזרתי ללקוח"
        assert ev["data"]["comment_id"] == str(comid)
        assert ev["_user_id"] == uid

    def test_status_change_event_handles_null_follow_up(self):
        history = SimpleNamespace(
            old_status="new", new_status="interested", follow_up_date=None,
            comment=None, history_id=uuid4(), created_at=TS, user_id=uuid4(),
        )
        ev = TimelineService._format_status_change_event(history, full=False)
        assert ev["type"] == "status_change"
        assert ev["data"]["old_status"] == "new"
        assert ev["data"]["new_status"] == "interested"
        assert ev["data"]["follow_up_date"] is None

    def test_lead_created_event(self):
        creator = uuid4()
        lead = SimpleNamespace(
            name="John Doe", phone_number="+972500000002", lead_id=uuid4(),
            campaign_name="Spring", extra_data={"city": "Haifa"},
            created_at=TS, created_by=creator,
        )
        ev = TimelineService._format_lead_created_event(lead, full=True)
        assert ev["type"] == "lead_created"
        assert ev["data"]["name"] == "John Doe"
        assert ev["data"]["extra_data"] == {"city": "Haifa"}
        assert ev["_user_id"] == creator


# ── get_timeline pagination (patch the collector; assert slicing math) ───────

class TestGetTimelinePagination:
    @staticmethod
    def _events(n: int):
        # _collect_events already returns sorted dicts; here we just need n of them.
        return [{"event_id": str(i), "type": "call", "timestamp": f"t{i:03d}", "data": {}} for i in range(n)]

    def _call(self, total, *, page, page_size):
        db = AsyncMock()
        user = MagicMock(org_id=uuid4())
        with patch.object(TimelineService, "_get_lead", new=AsyncMock(return_value=MagicMock())), \
             patch.object(TimelineService, "_collect_events", new=AsyncMock(return_value=self._events(total))):
            return _run(TimelineService.get_timeline(db, uuid4(), user, page=page, page_size=page_size))

    def test_first_page_caps_at_page_size(self):
        res = self._call(120, page=1, page_size=50)
        assert res["total_events"] == 120
        assert res["page"] == 1
        assert res["page_size"] == 50
        assert len(res["events"]) == 50

    def test_last_partial_page(self):
        res = self._call(120, page=3, page_size=50)   # events[100:150] -> 20
        assert len(res["events"]) == 20

    def test_page_past_end_is_empty(self):
        res = self._call(10, page=5, page_size=50)
        assert res["events"] == []
        assert res["total_events"] == 10


# ── _get_lead org isolation + 404 (mocked async DB session) ──────────────────

class TestLeadNotFound:
    def test_get_timeline_raises_404_when_lead_missing(self):
        """Lead absent (or in another org) → 404, never leaks across tenants."""
        db = AsyncMock()
        result = MagicMock()
        result.scalars.return_value.first.return_value = None   # no row for this org_id
        db.execute = AsyncMock(return_value=result)
        user = MagicMock(org_id=uuid4())

        with pytest.raises(HTTPException) as exc:
            _run(TimelineService.get_timeline(db, uuid4(), user))
        assert exc.value.status_code == 404
