# Backend — `Voice-transcript/`

Async **FastAPI** application: the calling engine, transcription/AI pipeline, and the CRM API.

- **Stack:** Python 3.10+, FastAPI, SQLModel + SQLAlchemy (async, `asyncpg`), Pydantic 2.x, PostgreSQL (Alembic-only schema), JWT auth, Twilio REST + Voice, AWS S3 + Transcribe (he-IL), Groq LLM, Redis 5.x (cache + lock + pub/sub), `arq` durable job queue, `sse-starlette`.
- **Entry point:** [`app/main.py`](../Voice-transcript/app/main.py) — configures the app, registers all v1 routers, sets CORS + a custom OpenAPI security schema, mounts static test consoles, and runs a lifespan hook that initializes/tears down Redis.
- **Local README:** [`Voice-transcript/README.md`](../Voice-transcript/README.md). **Per-app agent guide:** [`Voice-transcript/CLAUDE.md`](../Voice-transcript/CLAUDE.md). **Testing:** [`Voice-transcript/TESTING.md`](../Voice-transcript/TESTING.md).

## Layout

```
app/
├── main.py            App entry, router registration, lifespan (Redis init/teardown)
├── worker.py          arq worker — transcribe_call, summarize_call, process_inbound_call
├── database.py        Async engine + request-scoped session dependency
├── models/base.py     ALL SQLModel tables (16 domain tables) — highest fan-in file
├── api/v1/            FastAPI route handlers (thin orchestrators; Pydantic schemas inline)
├── services/          Business logic — one domain per module
├── core/              config, security, dependencies, cache, plans, business_types, twilio_signature
└── integrations/      Twilio, AWS S3, AWS Transcribe, Groq LLM, govmap deals, Redis clients
alembic/versions/      Database migrations (applied on every container boot)
tests/                 pytest suites grouped by feature area
```

## API layer (`app/api/v1/`)

Routers are **thin** — they validate input and delegate to services. Key routers:

| Router | Responsibility |
|---|---|
| [`calls.py`](../Voice-transcript/app/api/v1/calls.py) | Broadest router: outbound call start/token, Twilio voice/status/recording webhooks, conference TwiML, inbound notifications, roll start/stop/proceed |
| [`lead_management.py`](../Voice-transcript/app/api/v1/lead_management.py) | The calling workflow: next lead, initiate call, status updates, comments, timeline |
| [`leads.py`](../Voice-transcript/app/api/v1/leads.py) | CSV upload/preview, manual lead creation, paginated listing, AI lead briefings |
| [`campaigns.py`](../Voice-transcript/app/api/v1/campaigns.py) | Campaign CRUD, settings, overviews, default AI prompt resolution |
| [`contacts.py`](../Voice-transcript/app/api/v1/contacts.py) · [`org_phone_numbers.py`](../Voice-transcript/app/api/v1/org_phone_numbers.py) | Contacts CRUD; Twilio numbers + org-settings |
| [`billing.py`](../Voice-transcript/app/api/v1/billing.py) · [`admin.py`](../Voice-transcript/app/api/v1/admin.py) | Usage summaries + price list; platform-admin plan assignment |
| [`events.py`](../Voice-transcript/app/api/v1/events.py) | SSE stream of call/transcription/summary events + Redis health probe |
| [`scheduled_meetings.py`](../Voice-transcript/app/api/v1/scheduled_meetings.py) · [`dashboard.py`](../Voice-transcript/app/api/v1/dashboard.py) | Meetings; home-dashboard overview aggregate |

`calls_test.py` is a developer-facing diagnostics router (test calls, ad-hoc transcription/analysis).

## Service layer (`app/services/`)

Where the real orchestration lives. Highlights:

- [`call_service.py`](../Voice-transcript/app/services/call_service.py) — places calls via Twilio, handles status/recording webhooks, kicks off transcription/summary, updates state.
- [`roll_service.py`](../Voice-transcript/app/services/roll_service.py) — auto-dialer engine; picks next lead + phone under a distributed lock and advances.
- [`lead_service.py`](../Voice-transcript/app/services/lead_service.py) — Israeli phone normalization (E.164), CSV upload, search/pagination, status, meetings.
- [`transcibe_service.py`](../Voice-transcript/app/services/transcibe_service.py) — S3 upload → AWS Transcribe job → persist transcript + LLM insights. *(Note the historical misspelling `transcibe`.)*
- [`lead_briefing_service.py`](../Voice-transcript/app/services/lead_briefing_service.py) + [`market_comparables_service.py`](../Voice-transcript/app/services/market_comparables_service.py) — AI lead briefings; real-estate market comparables via govmap.
- [`billing_service.py`](../Voice-transcript/app/services/billing_service.py) · [`plan_service.py`](../Voice-transcript/app/services/plan_service.py) — usage/cost rollups; plan entitlement enforcement.
- [`dashboard_service.py`](../Voice-transcript/app/services/dashboard_service.py) · [`campaign_service.py`](../Voice-transcript/app/services/campaign_service.py) · [`timeline_service.py`](../Voice-transcript/app/services/timeline_service.py) · [`inbound_call_service.py`](../Voice-transcript/app/services/inbound_call_service.py) · [`realtime_service.py`](../Voice-transcript/app/services/realtime_service.py).

## Conventions (enforced)

- **All route handlers are `async def`.** Business logic lives in `app/services/` only.
- **Every query is scoped by `org_id`** for tenant isolation.
- **Pydantic schemas** are defined in the router files alongside their endpoints.
- **Phone numbers** are stored E.164. Hebrew JSON goes through a custom `HebrewJSON` SQLAlchemy type. User-visible dates use the org's IANA timezone.
- **Schema changes are Alembic-only** — never hand-edit tables; add a migration.

## Background jobs (`arq`)

[`worker.py`](../Voice-transcript/app/worker.py) runs in a **separate process** from the API. It defines `transcribe_call`, `summarize_call`, and `process_inbound_call`. The job pool is bootstrapped alongside the Redis client in [`integrations/redis_client.py`](../Voice-transcript/app/integrations/redis_client.py). In production, `start.sh` supervises both `uvicorn` and the `arq` worker in one container.

## Running it

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000   # API
arq app.worker.WorkerSettings                                 # durable worker
alembic upgrade head                                          # migrations
alembic revision --autogenerate -m "description"              # new migration
```

See [operations.md](./operations.md) for environment variables, the **local-`.env`-points-at-the-live-cloud-DB** warning, and deploy details. See [`TESTING.md`](../Voice-transcript/TESTING.md) for the test conventions and the throwaway-Postgres switch.
