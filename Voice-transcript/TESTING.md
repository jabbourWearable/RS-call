# Testing — Voice-transcript backend

How we write and run backend tests. The suite is deliberately lightweight: plain
`pytest`, `unittest.mock`, and `asyncio.run()` — **no `pytest-asyncio`**, no
factory libraries. Keep new tests in the same style.

---

## Quick start

```bash
cd Voice-transcript
pip install -r requirements-dev.txt

# Fast feedback — pure/mocked tests only, no database needed:
pytest -m "not integration"

# Everything. Integration tests SKIP unless TEST_DATABASE_URL is set
# (they need a disposable DB — see "Database target" below).
pytest
```

Other handy invocations:

```bash
pytest tests/infra/test_lock_service.py        # one file
pytest -k "comparables"                   # match by name
pytest --cov=app --cov-report=term-missing
```

---

## Database target (and safety)

Integration tests drive the real app through FastAPI's `TestClient`, so they need
a Postgres database. The target is **switchable** via `TEST_DATABASE_URL` (wired in
[tests/conftest.py](tests/conftest.py)); everything else (Twilio/AWS/LLM creds)
comes from your real `.env` — you don't duplicate any vars.

| Situation | What happens |
|-----------|--------------|
| **No `TEST_DATABASE_URL`** | Unit tests run normally. **Integration tests SKIP** — they register orgs through the platform-admin-gated `/auth/register` (feature 032) and the real cloud DB's admin password is unknown to the suite. conftest also ⚠️-warns if `DATABASE_URL` points at a non-local DB. |
| **`TEST_DATABASE_URL` set** (CI, or a local `.env.test`) | Integration tests run against that throwaway DB. conftest builds the schema from the models (`SQLModel.metadata.create_all`) and seeds a platform admin. The real DB is never touched. |

**To run the full suite locally against a disposable DB:**

```bash
docker compose -f docker-compose.test.yml up -d     # Postgres on :5433
cp .env.test.example .env.test                        # uncomment TEST_DATABASE_URL
pytest
docker compose -f docker-compose.test.yml down
```

`.env.test` is git-ignored. **CI always uses an ephemeral Postgres** — it never
touches the cloud DB (see [.github/workflows/voice-transcript-tests.yml](../.github/workflows/voice-transcript-tests.yml)).

### Why `create_all`, not `alembic upgrade head`

The Alembic chain is **not** a from-scratch genesis — the base tables were
originally bootstrapped via `create_all`, and migrations only layer incremental
changes on top (the genesis revision has no `create_table` ops). So a fresh DB is
built from the models. Keep the models faithful to the migration-built prod schema
— e.g. FK `ondelete="CASCADE"` clauses must live on the SQLModel `Field`, not only
in a migration, or `create_all` will omit them and lead-delete paths break only on
the test DB.

### `live` tests

Tests marked `live` (e.g. [tests/calls/test_twilio_live.py](tests/calls/test_twilio_live.py))
place **real** outbound calls / hit live APIs. They're excluded from CI and skip
unless their env var is set:

```bash
TWILIO_TEST_TO_NUMBER=+9725XXXXXXXX pytest tests/calls/test_twilio_live.py -m live -s
```

---

## Two test styles

### 1. Unit / mocked — **preferred** (project rule: "basic sync tests over end-to-end")

No DB, no network. Mock the dependencies, drive async with `asyncio.run()`.
Exemplars: [tests/infra/test_lock_service.py](tests/infra/test_lock_service.py),
[tests/calls/test_roll_status_counts.py](tests/calls/test_roll_status_counts.py),
[tests/leads/test_market_comparables.py](tests/leads/test_market_comparables.py),
[tests/calls/test_structured_summary.py](tests/calls/test_structured_summary.py).

### 2. Integration — when behavior only exists end-to-end

`TestClient` + the `org_a` / `campaign_a` fixtures, against the test DB. Create
unique data, assert over the HTTP response, clean up in teardown. Use for
auth/role gating, request validation, and tenant isolation that the route layer
enforces. Exemplar: [tests/campaigns/test_campaigns.py](tests/campaigns/test_campaigns.py).
These are auto-marked `integration` (any test using a DB fixture), so
`-m "not integration"` skips them.

---

## Mocking cookbook

**Async DB session** — stub `db.execute(...)` and shape the result object the
service calls (`.scalars().first()/.all()`, `.one()`, `.scalar()`):

```python
from unittest.mock import AsyncMock, MagicMock

db = AsyncMock()
result = MagicMock()
result.scalars.return_value.first.return_value = None   # or .all.return_value = [...]
db.execute = AsyncMock(return_value=result)
db.commit = AsyncMock()
```

**Fake authenticated user** (unit tests pass this straight into a service):

```python
user = MagicMock(org_id=some_uuid, role="admin")
```

**Redis** — patch the module-level client; services read `redis_client.redis`:

```python
from unittest.mock import AsyncMock, patch
from app.integrations import redis_client

with patch.object(redis_client, "redis", AsyncMock()) as fake:
    fake.set = AsyncMock(return_value=True)
    ...
# patch.object(redis_client, "redis", None) simulates Redis being down.
```

**LLM (Groq)** — `LLMClient.complete` is a sync instance method:

```python
# Unit (you hold the service instance):
service = LLMService()
with patch.object(service.client, "complete", return_value=FAKE_JSON):
    ...

# Integration (instance is created inside the request) — patch the class:
from app.integrations.llm_client import LLMClient
with patch.object(LLMClient, "complete", return_value=FAKE_JSON):
    ...
# If you use monkeypatch.setattr(LLMClient, "complete", fn), `fn` must take
# `self` as its first arg (it's bound on the class).
```

**govmap (real-estate deals)** — mock the async fetcher with `monkeypatch`:

```python
async def _fake_fetch(query, **kwargs):
    return [ {...deal...} ]
monkeypatch.setattr(realestate_deals, "fetch_comparable_deals", _fake_fetch)
```

**Run an async function under test** (no `pytest-asyncio`):

```python
import asyncio
def _run(coro): return asyncio.run(coro)
result = _run(service.do_something(...))
```

---

## Conventions

- **Tests are grouped by feature folder** under `tests/`, so related tests are
  easy to find and run together. `tests/conftest.py` (shared fixtures) stays at
  the root and applies to every folder:

  | Folder | Covers |
  |--------|--------|
  | `tests/org/` | org settings, phone numbers, business types, timezone |
  | `tests/campaigns/` | campaigns + campaign settings |
  | `tests/contacts/` | contacts |
  | `tests/leads/` | leads, pagination, meetings, briefings (incl. real-estate), timeline, LM cache |
  | `tests/calls/` | roll/call flow, transcription, LLM summary, worker, Twilio (live) |
  | `tests/billing/` | billing service + plan tiers |
  | `tests/infra/` | Redis cache / lock / realtime pub-sub |

  Run one area with `pytest tests/leads`. New feature → add `tests/<area>/test_<feature>.py`.
- **One domain per file**: `test_<area>.py`.
- **Name tests after spec IDs** so they trace back to the spec (`V01`, `SC-002`,
  `T013`); a docstring referencing the requirement is encouraged.
- **Assert `org_id` isolation** (Constitution Principle III) wherever a service
  or endpoint reads tenant data — at least structurally (separate orgs see only
  their own rows).
- **Async via `asyncio.run()`** — do not add `pytest-asyncio`.
- **No real external calls** — Redis, Groq, Twilio, AWS, and govmap are always
  mocked. Integration tests may hit the DB (the test DB), nothing else.

---

## Every feature ships with tests (Definition of Done)

A feature is **not done** until:

1. It has at least one `tests/test_<feature>.py` in the unit/mocked style,
   covering the spec's success criteria, named by spec/SC IDs.
2. `pytest` is **green in CI** (the `Voice-transcript tests` workflow runs on the
   PR, against an ephemeral Postgres).

This is the same thing the speckit `tasks.md` already encodes — each feature's
task list includes test tasks (e.g. 036's T004/T012/T013/T016/T027). Keep that
habit: add the test task alongside the implementation task, not after.

---

## For Claude Code

- **Default to `pytest -m "not integration"`** while iterating — fast, needs no DB.
- **Keep the existing style**: `asyncio.run()`, `unittest.mock`, spec-ID names.
  Mirror a nearby exemplar rather than inventing a new pattern.
- **Add a `test_<feature>.py` for every new feature** (Definition of Done above).
- **To run integration tests**, bring up the throwaway DB and set `TEST_DATABASE_URL`
  (they skip otherwise — they never touch the live cloud DB). Never edit `.env`.
- **Keep models faithful to migrations** (e.g. FK `ondelete`), or the `create_all`
  test schema diverges from prod. Don't add `pytest-asyncio`.
