"""CR-4 — the roll-lock lease must survive a full advance.

The per-lead-pick lock (feature 021 Phase 3) is acquired with a deliberately
short 10 s lease so a crashed holder is reclaimable quickly. But a real advance
fans out conference teardown + two Twilio REST round-trips, which can exceed
10 s. If the lease lapses mid-advance, a second worker (WORKERS>1) can acquire
the lock and dial the same lead → double dial.

The fix keeps the short lease but renews it with a heartbeat
(``_renew_roll_lock``) that compare-and-extends the lease for as long as the
advance is in flight, then is cancelled in the caller's ``finally``.

These tests assert (1) the heartbeat extends repeatedly until cancelled, and
(2) ``_advance_roll`` actually wires the heartbeat around a slow advance and
still releases the lock exactly once at the end. Drives async via
``asyncio.run`` + ``unittest.mock``, per the suite convention.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from app.services import lock_service
from app.services import roll_service


def test_renew_roll_lock_extends_until_cancelled():
    """The heartbeat calls extend() on its cadence and stops cleanly on cancel,
    always forwarding the full lease (not the renew interval)."""
    calls: list = []

    async def fake_extend(key, token, lease_seconds=10):
        calls.append((key, token, lease_seconds))
        return True

    async def _run():
        with patch.object(roll_service, "ROLL_LOCK_RENEW_SECONDS", 0.02), \
             patch.object(lock_service, "extend", fake_extend):
            task = asyncio.create_task(roll_service._renew_roll_lock("lock-key", "tok"))
            await asyncio.sleep(0.07)  # ~3 renew cadences
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    asyncio.run(_run())

    assert len(calls) >= 2, f"expected repeated renewals, got {calls!r}"
    assert all(c[0] == "lock-key" and c[1] == "tok" for c in calls)
    # The renewal always resets to the FULL lease, never the short renew tick.
    assert all(c[2] == roll_service.ROLL_LOCK_LEASE_SECONDS for c in calls)


def test_renew_roll_lock_keeps_beating_through_transient_failures():
    """A renewal returning False (e.g. transient RedisError) must NOT stop the
    heartbeat — the loop keeps trying so a brief Redis blip doesn't drop the
    lease."""
    results = iter([False, True, True])
    calls: list = []

    async def flaky_extend(key, token, lease_seconds=10):
        calls.append(token)
        try:
            return next(results)
        except StopIteration:
            return True

    async def _run():
        with patch.object(roll_service, "ROLL_LOCK_RENEW_SECONDS", 0.02), \
             patch.object(lock_service, "extend", flaky_extend):
            task = asyncio.create_task(roll_service._renew_roll_lock("k", "t"))
            await asyncio.sleep(0.09)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    asyncio.run(_run())

    # First beat failed, yet later beats still ran → heartbeat did not give up.
    assert len(calls) >= 3


def test_advance_roll_renews_lease_during_slow_advance_then_releases():
    """End-to-end wiring: _advance_roll spins up the heartbeat around a slow
    body, the lease is renewed at least once mid-advance, and the lock is
    released exactly once (with the held token) at the end."""
    org_id = uuid4()
    campaign_id = uuid4()
    current_user = SimpleNamespace(org_id=org_id)
    settings_obj = SimpleNamespace(roll_paused=False)

    extend_calls: list = []

    async def slow_body(*args, **kwargs):
        # Longer than the (patched) renew cadence so the heartbeat fires.
        await asyncio.sleep(0.12)

    async def fake_extend(key, token, lease_seconds=10):
        extend_calls.append((key, token, lease_seconds))
        return True

    acquire_mock = AsyncMock(return_value="tok-123")
    release_mock = AsyncMock(return_value=True)

    async def _run():
        with patch.object(roll_service, "ROLL_LOCK_RENEW_SECONDS", 0.03), \
             patch.object(roll_service.RollService, "_get_settings",
                          new=AsyncMock(return_value=settings_obj)), \
             patch.object(roll_service.RollService, "_advance_roll_body", new=slow_body), \
             patch.object(lock_service, "acquire", acquire_mock), \
             patch.object(lock_service, "extend", fake_extend), \
             patch.object(lock_service, "release", release_mock):
            await roll_service.RollService._advance_roll(
                db=object(),
                campaign_id=campaign_id,
                current_user=current_user,
            )

    asyncio.run(_run())

    # Acquired once with the short lease.
    acquire_mock.assert_awaited_once()
    # Renewed at least once during the slow advance, always with the held token
    # and the full lease.
    assert len(extend_calls) >= 1, "lease was never renewed mid-advance"
    assert extend_calls[0][1] == "tok-123"
    assert extend_calls[0][2] == roll_service.ROLL_LOCK_LEASE_SECONDS
    # Released exactly once, with the token we held (heartbeat was torn down).
    release_mock.assert_awaited_once()
    rel_args, _ = release_mock.call_args
    assert rel_args[1] == "tok-123"


def test_advance_roll_does_not_renew_when_lock_unavailable_single_worker():
    """When acquire() returns None (Redis down, WORKERS==1 falls through) there
    is no token to renew — the heartbeat must not run, and release is skipped."""
    current_user = SimpleNamespace(org_id=uuid4())
    settings_obj = SimpleNamespace(roll_paused=False)

    extend_mock = AsyncMock(return_value=True)
    release_mock = AsyncMock(return_value=True)

    async def body(*args, **kwargs):
        await asyncio.sleep(0.05)

    async def _run():
        with patch.object(roll_service, "ROLL_LOCK_RENEW_SECONDS", 0.01), \
             patch.object(roll_service.settings, "WORKERS", 1), \
             patch.object(roll_service.RollService, "_get_settings",
                          new=AsyncMock(return_value=settings_obj)), \
             patch.object(roll_service.RollService, "_advance_roll_body", new=body), \
             patch.object(lock_service, "acquire", AsyncMock(return_value=None)), \
             patch.object(lock_service, "extend", extend_mock), \
             patch.object(lock_service, "release", release_mock):
            await roll_service.RollService._advance_roll(
                db=object(),
                campaign_id=uuid4(),
                current_user=current_user,
            )

    asyncio.run(_run())

    extend_mock.assert_not_awaited()   # no token → no heartbeat
    release_mock.assert_not_awaited()  # nothing to release
