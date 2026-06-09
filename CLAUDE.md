# RS-call Development Guidelines

Auto-generated from all feature plans. Last updated: 2026-06-09

> The section below ("Documentation — read this first") is **manually maintained** — keep it
> when regenerating this file from feature plans. Everything from "Active Technologies" down is
> auto-generated.

## 📖 Documentation — read this first

High-level project documentation lives in [`docs/`](./docs/) and is the **canonical technical
reference**. Read it before making changes, and **keep it in sync when you do** — these files
are followed, not ignored.

- [`docs/README.md`](./docs/README.md) — start here: repo map + where everything lives
- [`docs/architecture.md`](./docs/architecture.md) — system design, the 11 layers, the core call→transcribe→summarize flow
- [`docs/backend.md`](./docs/backend.md) — Voice-transcript (FastAPI backend)
- [`docs/frontend.md`](./docs/frontend.md) — Frontend-voice (Angular 20) / Landing-page (static HTML/CSS)
- [`docs/features.md`](./docs/features.md) — feature & spec index (001–036)
- [`docs/operations.md`](./docs/operations.md) — deploy, environments, testing, gotchas
- [`PRODUCT.md`](./PRODUCT.md) — plain-English product overview

**Docs auto-sync is ON.** When source changes land on `main`, the
[`docs-sync`](./.github/workflows/docs-sync.yml) workflow regenerates the affected docs and
opens a `docs: sync` PR for review. `docs/`, this file, and `PRODUCT.md` are living
documentation maintained by that automation — update them alongside code, never let them drift.

## Active Technologies
- TypeScript ~5.8 (strict) — Angular 20 standalone components + Angular 20, @ngx-translate/core, RxJS 7, @twilio/voice-sdk (001-calls-tab-status-gate)
- N/A — no backend or schema changes (001-calls-tab-status-gate)
- Python 3.10+ (backend), TypeScript ~5.8 strict (frontend) + FastAPI + SQLModel + asyncpg (backend), Angular 20 standalone + RxJS 7 (frontend) (001-calls-tab-status-gate)
- PostgreSQL — schema changes via Alembic only (001-calls-tab-status-gate)
- Python 3.10+ (backend), TypeScript ~5.8 strict (frontend) + FastAPI + SQLModel + asyncpg (backend), Angular 20 standalone + RxJS 7 (frontend), @twilio/voice-sdk v2.18.x, Twilio REST API (002-fix-rollup-call-bugs)
- PostgreSQL — Alembic migrations only (002-fix-rollup-call-bugs)
- Python 3.10+ (Voice-transcript backend), TypeScript ~5.8 strict (Frontend-voice) + FastAPI, SQLModel + SQLAlchemy (async), asyncpg, pydantic-settings, Alembic (backend); Angular 20 standalone, RxJS 7, @ngx-translate/core, TailwindCSS 4 (frontend) (004-campaign-settings-audit)
- PostgreSQL — no schema change this feature; one-time Alembic data migration updates existing `calling_algorithm` string values (004-campaign-settings-audit)
- Python 3.10+ (backend), TypeScript ~5.8 strict (frontend) + FastAPI, SQLModel + SQLAlchemy async (asyncpg), pydantic-settings, Alembic, Groq API (existing `LLMClient`); Angular 20 standalone, RxJS 7, @ngx-translate/core, TailwindCSS 4 (005-edit-llm-summary-prompt)
- PostgreSQL — schema change via Alembic (new columns on `callanalysis` and `campaignsettings`, no new tables, no data migration beyond default-null backfill) (005-edit-llm-summary-prompt)
- PostgreSQL — one new table (`leadbriefing`) plus one new nullable column on `campaignsettings`, via Alembic. (006-lead-timeline-summary)
- TypeScript ~5.8 (strict), Angular 20 (standalone components) + Angular 20, `@ngx-translate/core`, RxJS 7, TailwindCSS 4 (no new deps) (007-whatsapp-gated-auth)
- N/A — no persistence; admin WhatsApp number lives in `environment.ts` (007-whatsapp-gated-auth)
- Python 3.10+ (backend), TypeScript ~5.8 strict (frontend) + FastAPI, SQLModel + SQLAlchemy async (asyncpg), pydantic 2.x, Alembic (backend); Angular 20 standalone, RxJS 7, `@ngx-translate/core`, TailwindCSS 4 (frontend). Reuses existing `WhatsappLinkService` and `AuthService`. (008-settings-admin-edit)
- PostgreSQL — **no schema change required**. The `last_login_at` column on `user` already exists; the `Organization` table already carries `org_name`, `bus_type`, `plan`, `max_phone_numbers`, `num_agents`. (008-settings-admin-edit)
- Python 3.10+ (backend), TypeScript ~5.8 strict (frontend) + FastAPI, SQLModel + SQLAlchemy async (asyncpg), pydantic 2.x, Alembic, `zoneinfo` (stdlib) on backend; Angular 20 standalone, RxJS 7, `@ngx-translate/core`, TailwindCSS 4 on frontend. **No new runtime dependencies** — backend uses stdlib `zoneinfo`; frontend uses native `Intl.DateTimeFormat` with `timeZone` option. (010-org-timezone-sync)
- PostgreSQL — schema change via Alembic: one new nullable column `timezone` on the existing `organization` table (server-side default `'Asia/Jerusalem'`). One-time data backfill sets the column for any rows that pre-date the migration. (010-org-timezone-sync)
- Python 3.10+ (backend), TypeScript ~5.8 strict (frontend) + FastAPI, SQLModel + SQLAlchemy async (asyncpg), Pydantic 2.x, Alembic (backend); Angular 20 standalone, RxJS 7, `@ngx-translate/core`, TailwindCSS 4 (frontend). Reuses existing `AuthService`, `authGuard`, role-check pattern, and `zoneinfo` from feature 010. (011-billing-usage-dashboard)
- PostgreSQL — schema change via Alembic: one new table `billingpricelist` (one row per org), and two new nullable columns on existing `callanalysis` (`input_tokens INT`, `output_tokens INT`). One-time data migration seeds a `billingpricelist` row for every existing organization with placeholder zero values; finance fills in real numbers via the admin UI before launch. (011-billing-usage-dashboard)
- TypeScript ~5.8 (strict) + Angular 20 (standalone components), `@ngx-translate/core` + `@ngx-translate/http-loader`, TailwindCSS 4 (via PostCSS), RxJS 7. No new runtime dependencies beyond what `Frontend-voice` already uses; the landing page is a slim Angular app reusing the same conventions. (012-landing-page)
- N/A — the landing page does not call the backend, does not authenticate visitors, and does not persist server-side state. The visitor's chosen language is persisted in `localStorage` only. (012-landing-page)
- TypeScript ~5.8 (strict) + Angular 20 (standalone components), `@ngx-translate/core`, RxJS 7, TailwindCSS 4. **No new runtime dependencies.** (013-tab-loading-indicators)
- N/A — feature is frontend-only and stores no persistent data. Per-tab loading state lives in memory (a service keyed by route path) and is intentionally not persisted across reloads. (013-tab-loading-indicators)
- TypeScript ~5.8 (strict), Angular 20 standalone components + Angular 20, RxJS 7, `@ngx-translate/core` (existing keys + at most one new key per language for the roll loading indicator) (014-polling-efficiency)
- N/A — feature is frontend-only, no persistence. Per-roll terminal flag and per-service "active" flag live in component/service memory only. (014-polling-efficiency)
- TypeScript ~5.8 (strict) + Angular 20 (standalone), RxJS 7, `@ngx-translate/core`. No new runtime deps. (015-polling-optimizations)
- N/A — runtime state only (visibility flag in a small service; existing `pollSub` / `pollTimer` fields on the two pollers). (015-polling-optimizations)
- Python 3.10+ (backend), TypeScript ~5.8 strict (frontend) + FastAPI + SQLModel + SQLAlchemy async (asyncpg) + Pydantic 2.x + Alembic on the backend; Angular 20 standalone + RxJS 7 + `@ngx-translate/core` + TailwindCSS 4 on the frontend. Reuses the existing `redis-py` async client (`app/integrations/redis_client.py`) and the cache-aside helper (`app/core/cache.py`) from spec 021. Reuses the existing live-events SSE client (`Frontend-voice/src/app/services/live-events/live-events.service.ts`) from spec 020. (022-extended-redis-cache)
- PostgreSQL (system of record, unchanged by this feature) + Redis (coordination layer, already provisioned by spec 020). **No schema change** — this feature does not add or modify any column. (022-extended-redis-cache)
- Python 3.10+ (backend), TypeScript ~5.8 strict (frontend) + FastAPI + SQLModel + SQLAlchemy async (`asyncpg`) + Pydantic 2.x on the backend; Angular 20 standalone + RxJS 7 + `@ngx-translate/core` + TailwindCSS 4 on the frontend. **No new runtime dependencies.** Reuses the existing `LeadService` / `ContactService` modules on both stacks. (023-leads-contacts-pagination)
- PostgreSQL. **No schema change.** No new tables, columns, or indexes. The 1,000-row cap (per [spec FR-009](./spec.md#functional-requirements)) keeps the worst-case sort small enough that the existing FK indexes on `lead.campaign_id` / `lead.org_id` / `contact.org_id` plus an in-memory sort on `created_at DESC` are fast for the realistic data volumes this product handles. (023-leads-contacts-pagination)
- Python 3.10+ (backend), TypeScript ~5.8 strict (frontend) + FastAPI + SQLModel + SQLAlchemy async (asyncpg) + Pydantic 2.x (backend); Angular 20 standalone + RxJS 7 + `@ngx-translate/core` + TailwindCSS 4 (frontend). Reuses existing `realtime_service.publish_event()` and `LiveEventsService` from spec 020. (025-fix-call-action-timing)
- PostgreSQL (system of record, no schema change) + Redis (pub/sub for SSE delivery, already provisioned). (025-fix-call-action-timing)
- Python 3.10+ (backend), TypeScript ~5.8 strict (frontend) + FastAPI, SQLModel + SQLAlchemy async (asyncpg), Pydantic 2.x (backend); Angular 20 standalone, RxJS 7, `@ngx-translate/core`, TailwindCSS 4 (frontend). **No new runtime dependencies.** (026-force-status-update)
- PostgreSQL — **no schema change**. The `roll_paused` / `roll_paused_at` columns on `campaignsettings` already exist (added in migration `c5456f871f86`). `roll_paused_at` simply stops driving an auto-advance. (026-force-status-update)
- TypeScript ~5.8 strict (frontend only) + Angular 20 standalone, RxJS 7, `@ngx-translate/core`, `@twilio/voice-sdk` v2.18.x (already present). No new runtime dependencies. (027-keep-roll-active-background-tabs)
- N/A — runtime state only (no persistence). (027-keep-roll-active-background-tabs)
- TypeScript ~5.8 (strict), Angular 20 (standalone components) + RxJS 7, `@twilio/voice-sdk` v2.18.x, `@ngx-translate/core` (all already present — no new runtime dependencies) (028-instant-call-end)
- N/A — runtime state only (in-memory RxJS subjects in `RollService`); no persistence, no DB change (028-instant-call-end)
- TypeScript ~5.8 (strict) + Angular 20 (standalone components), RxJS 7, `@ngx-translate/core`, `@twilio/voice-sdk` v2.18.x — all already present. **No new runtime dependencies.** (029-hangup-optimistic-ui)
- N/A — runtime state only (in-memory RxJS subjects in `RollService` and local component fields). No persistence, no DB change. (029-hangup-optimistic-ui)
- Python 3.10+ (backend, async FastAPI), TypeScript ~5.8 strict (frontend, Angular 20 standalone) + FastAPI, SQLModel + SQLAlchemy async (asyncpg), Pydantic 2.x, Alembic; Groq API via existing `LLMClient`; existing Redis cache-aside helper (`app/core/cache.py`); **`httpx==0.28.1`** (already present) for the async govmap client; Angular 20, RxJS 7, `@ngx-translate/core`, TailwindCSS 4. **No new runtime dependencies.** (036-realestate-market-briefing)
- PostgreSQL (system of record) + Redis (coordination + cache, already provisioned). **No new tables and no DDL.** `Organization.bus_type` stays a nullable string column; a data-only Alembic migration normalizes existing values to the canonical set. Comparable transactions are **transient** — fetched at briefing time and cached in Redis only; never persisted to PostgreSQL. (036-realestate-market-briefing)
- Python 3.10+ (backend), TypeScript ~5.8 strict (frontend) + FastAPI, SQLModel + SQLAlchemy async (`asyncpg`), Pydantic 2.x, **arq** (Redis task queue — the established background-work mechanism, `app/worker.py`), `redis-py` async (`app/integrations/redis_client.py`), Groq via `LLMService`; Angular 20 standalone, RxJS 7, `@ngx-translate/core`, `@microsoft/fetch-event-source` (SSE client), TailwindCSS 4. **No new runtime dependencies.** (037-ai-summary-live-status)
- PostgreSQL (system of record) + Redis (pub/sub for SSE on `org:{org_id}:call-events`, and cache-aside for the timeline). **No schema change, no new column, no Alembic migration** — `CallAnalysis` already carries `transcription_status`, `summary_status`, `created_at`, `updated_at`, `input_tokens`, `output_tokens`. (037-ai-summary-live-status)

- (001-calls-tab-status-gate)

## Project Structure

```text
src/
tests/
```

## Commands

# Add commands for 

## Code Style

: Follow standard conventions

## Recent Changes
- 037-ai-summary-live-status: Added Python 3.10+ (backend), TypeScript ~5.8 strict (frontend) + FastAPI, SQLModel + SQLAlchemy async (`asyncpg`), Pydantic 2.x, **arq** (Redis task queue — the established background-work mechanism, `app/worker.py`), `redis-py` async (`app/integrations/redis_client.py`), Groq via `LLMService`; Angular 20 standalone, RxJS 7, `@ngx-translate/core`, `@microsoft/fetch-event-source` (SSE client), TailwindCSS 4. **No new runtime dependencies.**
- 036-realestate-market-briefing: Added Python 3.10+ (backend, async FastAPI), TypeScript ~5.8 strict (frontend, Angular 20 standalone) + FastAPI, SQLModel + SQLAlchemy async (asyncpg), Pydantic 2.x, Alembic; Groq API via existing `LLMClient`; existing Redis cache-aside helper (`app/core/cache.py`); **`httpx==0.28.1`** (already present) for the async govmap client; Angular 20, RxJS 7, `@ngx-translate/core`, TailwindCSS 4. **No new runtime dependencies.**
- 029-hangup-optimistic-ui: Added TypeScript ~5.8 (strict) + Angular 20 (standalone components), RxJS 7, `@ngx-translate/core`, `@twilio/voice-sdk` v2.18.x — all already present. **No new runtime dependencies.**


<!-- MANUAL ADDITIONS START -->
<!-- MANUAL ADDITIONS END -->

<!-- SPECKIT START -->
For additional context about technologies to be used, project structure,
shell commands, and other important information, read the current plan:
`specs/037-ai-summary-live-status/plan.md`
<!-- SPECKIT END -->
