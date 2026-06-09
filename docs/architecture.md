# Architecture

Kolligent is two deployable apps talking over HTTP + Server-Sent Events:

```
┌──────────────────────────┐         HTTPS / SSE        ┌───────────────────────────┐
│  Frontend-voice (Angular  │ ───────────────────────▶ │  Voice-transcript (FastAPI │
│  20 SPA + Twilio softphone)│ ◀─────────────────────── │  async backend)            │
└──────────────────────────┘    JWT auth, live events   └───────────┬───────────────┘
                                                                      │
        ┌──────────────────────┬───────────────────┬─────────────────┼──────────────────┐
        ▼                      ▼                   ▼                 ▼                  ▼
   ┌─────────┐          ┌─────────────┐      ┌──────────┐     ┌────────────┐     ┌──────────┐
   │ Twilio  │          │ AWS S3 +    │      │ Groq LLM │     │ PostgreSQL │     │  Redis    │
   │ (voice) │          │ Transcribe  │      │ (Hebrew  │     │ (SQLModel/ │     │ (cache +  │
   │         │          │ he-IL       │      │ summaries│     │  Alembic)  │     │ lock +    │
   │         │          │             │      │ + brief) │     │            │     │ pub/sub + │
   │         │          │             │      │          │     │            │     │ arq queue)│
   └─────────┘          └─────────────┘      └──────────┘     └────────────┘     └──────────┘
```

- **Multi-tenant.** Every query is scoped by `org_id`. Auth is JWT (access + refresh, rotated).
- **Hebrew-first.** Transcription is `he-IL`; AI summaries are generated in Hebrew; the UI supports he/en/ar with RTL.
- **Async everywhere.** The backend is fully async FastAPI; slow work (transcription, summarization) runs off the request path in a separate `arq` worker process.

---

## The 11 layers

The codebase divides cleanly into these layers (used by the knowledge graph too):

| Layer | What's in it | Entry files |
|---|---|---|
| **Frontend Feature Components** | Angular standalone screens — auth, settings, dashboards, leads/campaigns/contacts/meetings | `Frontend-voice/src/app/**/*.component.ts` |
| **Frontend State & API Services** | Injectable services + models that hold client state and call the backend | `Frontend-voice/src/app/services/**` |
| **Frontend Routing & Bootstrap** | App bootstrap, route table, guards, HTTP interceptors, env generation | `Frontend-voice/src/main.ts`, `app.routes.ts`, `app.config.ts` |
| **Backend API Layer** | FastAPI v1 route handlers (thin orchestrators) | `Voice-transcript/app/api/v1/*.py` |
| **Backend Service Layer** | Async business logic — one domain per module | `Voice-transcript/app/services/*.py` |
| **Backend Data Layer** | SQLModel models, async engine, Alembic migrations | `Voice-transcript/app/models/base.py`, `app/database.py`, `alembic/versions/` |
| **Backend Integrations** | Thin clients for Twilio, AWS, Groq, govmap, Redis | `Voice-transcript/app/integrations/*.py` |
| **Backend Core & Bootstrap** | App + worker entry, settings, plans, business types, cache, security | `Voice-transcript/app/main.py`, `app/worker.py`, `app/core/*.py` |
| **Tests** | pytest (backend) + Karma/Jasmine `.spec.ts` (frontend) | `Voice-transcript/tests/`, `**/*.spec.ts` |
| **Infrastructure** | Dockerfile, test compose, Vercel config | `Voice-transcript/Dockerfile`, `Frontend-voice/vercel.json` |
| **Config & Docs** | Build config, dependency manifests, `.env` examples, READMEs | `angular.json`, `requirements.txt`, … |

---

## The core flow: a call from dial to AI summary

This is the spine of the product. Follow it through the code:

1. **Dial.** In the browser, [`roll.service.ts`](../Frontend-voice/src/app/lead-management/roll.service.ts) (the auto-dialer "roll") or [`lead-detail.component.ts`](../Frontend-voice/src/app/lead-management/lead-detail/lead-detail.component.ts) requests a call. A Twilio access token is fetched and [`twilio-voice.service.ts`](../Frontend-voice/src/app/lead-management/twilio-voice.service.ts) places a **WebRTC call in the browser**.
2. **Backend places/bridges the call.** [`calls.py`](../Voice-transcript/app/api/v1/calls.py) → [`call_service.py`](../Voice-transcript/app/services/call_service.py) places the call via the [Twilio client](../Voice-transcript/app/integrations/twilio_client.py) and returns conference TwiML.
3. **Twilio webhooks.** Status and recording callbacks hit `calls.py` (signature-verified via [`twilio_signature.py`](../Voice-transcript/app/core/twilio_signature.py)). On recording-ready, `call_service` enqueues background jobs.
4. **Durable worker.** [`worker.py`](../Voice-transcript/app/worker.py) runs `transcribe_call` → `summarize_call` off the request path:
   - [`transcibe_service.py`](../Voice-transcript/app/services/transcibe_service.py) uploads audio to [S3](../Voice-transcript/app/integrations/aws_s3.py) and runs an [AWS Transcribe](../Voice-transcript/app/integrations/aws_transcribe.py) `he-IL` job.
   - The LLM service turns the transcript into a **structured Hebrew summary** via the [Groq client](../Voice-transcript/app/integrations/llm_client.py); result persisted to `CallAnalysis` with status `available | empty | failed | skipped`.
   - **After every status write** (`queued` at row creation, each phase transition, terminal) the worker calls `invalidate_lm_for_lead(org_id, lead_id)` so the timeline cache is never stale.
   - An **8-minute watchdog** (`summary_watchdog`) is enqueued at row creation; if the row is still non-terminal at +8 min it is force-failed, cache-invalidated, and a completion event is published — guaranteeing no infinite spinners.
   - Transient LLM errors (timeout / 429 / 5xx) are re-raised for arq to retry (up to `max_tries=3`); only permanent failures or exhausted retries write `status="failed"`.
5. **Live update.** Progress is published over Redis pub/sub and streamed to the browser via [`events.py`](../Voice-transcript/app/api/v1/events.py) (SSE) → [`live-events.service.ts`](../Frontend-voice/src/app/services/live-events/live-events.service.ts), so transcripts and summaries land in the UI live. Every `call.*` event now carries `lead_id` for per-lead attribution. The SSE service auto-recovers from 401 / `auth_expired` by refreshing the token and reopening the stream (bounded 3-attempt limit). A 30s×4 backstop poll in `lead-management.component.ts` catches any event the SSE stream missed.

### The auto-dialer "roll"

[`roll_service.py`](../Voice-transcript/app/services/roll_service.py) is the backend engine: it starts/stops/pauses a roll, picks the next eligible lead and phone number under a **distributed Redis lock** ([`lock_service.py`](../Voice-transcript/app/services/lock_service.py)), fires the call, and advances. This makes it safe to run multiple backend workers — the lock prevents two processes from dialing the same lead.

### Real-estate market briefings

For real-estate orgs, [`market_comparables_service.py`](../Voice-transcript/app/services/market_comparables_service.py) extracts the property's location, queries the govmap deals API ([`realestate_deals.py`](../Voice-transcript/app/integrations/realestate_deals.py)) for comparable transactions, and renders a briefing block surfaced next to the lead. Business-type gating lives in [`business_types.py`](../Voice-transcript/app/core/business_types.py).

---

## Data model

All 16 domain tables live in one file: [`app/models/base.py`](../Voice-transcript/app/models/base.py) — the most depended-upon file in the backend. Core entities: `Organization`, `User`, `Campaign`, `Lead`, `Call`, `CallAnalysis`, `CampaignSettings`, `LeadBriefing`, `BillingPriceList`, inbound-notification tables. Schema changes are **Alembic-only** (`alembic/versions/`); the engine and request-scoped session live in [`app/database.py`](../Voice-transcript/app/database.py).

---

## Cross-cutting concerns

- **Caching & coordination (Redis).** Cache-aside helper [`app/core/cache.py`](../Voice-transcript/app/core/cache.py) wraps hot read endpoints with bounded TTLs and a cross-org payload defense; failures fall through to the DB. The distributed lock guards the roll lead-picker.
- **Plans & quotas.** [`plans.py`](../Voice-transcript/app/core/plans.py) + [`plan_service.py`](../Voice-transcript/app/services/plan_service.py) enforce seat limits and gate AI summaries/briefings by tier.
- **Timezones.** Org-configured IANA timezone; backend [`timezone_service.py`](../Voice-transcript/app/services/timezone_service.py) and frontend [`org-date.pipe.ts`](../Frontend-voice/src/app/services/timezone/org-date.pipe.ts) keep user-visible dates correct.

For a guided 14-step walkthrough of the code in narrative order, see the knowledge-graph
tour (`/understand-anything:understand-dashboard`, or the `tour` array in
`.understand-anything/knowledge-graph.json`).
