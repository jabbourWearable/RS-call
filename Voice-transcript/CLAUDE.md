# Voice-transcript Development Guidelines

Auto-generated from feature plans. Last updated: 2026-05-16

## Active Technologies

- Python 3.10+ (FastAPI, async handlers)
- SQLModel + SQLAlchemy (async, asyncpg driver)
- PostgreSQL (schema changes via Alembic only)
- Pydantic 2.x (request/response schemas)
- Twilio REST API + Voice SDK
- AWS S3, AWS Transcribe (he-IL)
- Groq API (LLM)
- JWT auth (access + refresh tokens)
- Redis 5.x async client (pub/sub + transient state, logical DB 0)
- arq 0.26+ (durable async job queue, logical DB 1, separate worker process)
- sse-starlette 2.x (Server-Sent-Events response for live event channel)
- Cache-aside helper (`app/core/cache.py`) over Redis with bounded TTLs + per-org defense-in-depth (feature 021)
- Distributed lock service (`app/services/lock_service.py`) — atomic `SET NX EX` + Lua-script compare-and-release (feature 021)

## Project Structure

```text
app/
├── models/base.py          # All SQLModel models
├── services/               # Business logic (one domain per module)
├── api/v1/                 # FastAPI route handlers (thin orchestrators)
├── core/                   # Config, security, dependencies
├── integrations/           # Twilio, AWS clients
├── database.py             # Async session management
└── main.py                 # App entry point, router registration

alembic/versions/           # Database migrations
tests/                      # Test files
```

## Commands

```bash
# Run server
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# Run arq worker (durable post-call jobs — feature 020-redis-integration)
arq app.worker.WorkerSettings

# Run migrations
alembic upgrade head

# Generate migration
alembic revision --autogenerate -m "description"

# Install test deps (pinned), then run tests — see TESTING.md
pip install -r requirements-dev.txt
pytest -m "not integration"          # fast: pure/mocked, no DB needed
pytest                                # full suite (integration tests need a DB)

# Run integration tests against a throwaway Postgres instead of the live DB:
#   docker compose -f docker-compose.test.yml up -d && cp .env.test.example .env.test && pytest
```

**Testing**: conventions, the mocking cookbook, and the DB-target switch live in
[`TESTING.md`](./TESTING.md). **Definition of Done for any feature**: it ships
with at least one `tests/<area>/test_<feature>.py` (basic-sync style, named by
spec ID; folders are grouped by feature) and the `Voice-transcript tests` CI job
is green.

## Code Style

- All route handlers: `async def`
- Business logic in `app/services/` only (Constitution Principle II)
- All queries scoped by `org_id` for tenant isolation (Principle III)
- Pydantic schemas defined in router files alongside endpoints
- E.164 format for all phone numbers
- Hebrew JSON via custom `HebrewJSON` SQLAlchemy type
- `Asia/Jerusalem` timezone for user-visible dates

## Active Feature: 021-redis-cache-and-lock — Phases 2 + 3 (Read Caching & Horizontal-Scale Safety)

Spec: `specs/021-redis-cache-and-lock/spec.md`
Plan: `specs/021-redis-cache-and-lock/plan.md`

Bundled Phase 2 + Phase 3 of the redis-plan rollout on top of Phase 1 (020-redis-integration).

**Phase 2 — Read caching**: cache-aside on six hot endpoints (`roll-status`, `dashboard/overview`, `campaigns/{id}/overview`, `campaigns/all-overviews`, `calls/inbound-notifications`, `calls/token`). Explicit invalidation on campaign create/update/delete and (when those write paths ship) on user-record edits. TTLs range from 2 s (roll-status) to 3300 s (Twilio token). Cache failures are silent fall-through to the DB-computed path.

**Phase 3 — Horizontal-scale safety**: per-lead-pick distributed lock `roll:lock:{org_id}:{campaign_id}` with a 10 s atomic lease wraps the roll lead-picker. Config-time startup guard refuses to boot when `WORKERS>1` and Redis is unreachable. Runtime auto-pause flips `roll_paused=True` when the lock cannot be acquired in multi-process mode; the frontend surfaces this via a new `pause_reason: 'manual' | 'coordinator_unavailable' | null` field on the roll-status response.

Key new modules:
- `app/core/cache.py` — `get_or_set(key, ttl, loader, *, model, expected_org_id)` + `invalidate(*keys)`. Cross-org defense-in-depth check at every read site.
- `app/services/lock_service.py` — `acquire(key, lease_seconds)` + `release(key, token)` (Lua compare-and-release).
- New `WORKERS` setting (default `1`) drives the startup guard and the runtime auto-pause policy.

Frontend: one new TS field (`pause_reason` → `pauseReason`), one new i18n key `ROLL.PAUSED_COORDINATOR_UNAVAILABLE` in en/he/ar, and the inbound-notifications backstop poll cadence drops from 3 min to 10 min (`environment.inboundNotificationsPollIntervalMs = 600_000`).

Phase 4 (Twilio webhook rate limiting + LLM summary dedup) is explicitly out of scope; tracked as future work.

<!-- MANUAL ADDITIONS START -->
<!-- MANUAL ADDITIONS END -->
