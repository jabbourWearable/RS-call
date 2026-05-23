# Backend — `Voice-transcript`

The FastAPI service is the source of truth for every piece of business state. Multi-tenant, async-everywhere, Postgres + Redis + Twilio + AWS + Groq.

## Pages

| Page | Purpose |
| --- | --- |
| [architecture.md](./architecture.md) | App structure, entry point, package layout, principles. |
| [api-reference.md](./api-reference.md) | Every HTTP endpoint, grouped by router. |
| [domain-models.md](./domain-models.md) | The SQLModel tables and their relationships. |
| [services.md](./services.md) | The business-logic services in `app/services/`. |
| [integrations.md](./integrations.md) | Twilio, AWS S3 + Transcribe, Groq, Redis clients. |
| [database-and-migrations.md](./database-and-migrations.md) | Alembic, async sessions, notable migrations. |
| [authentication.md](./authentication.md) | JWT, refresh tokens, multi-tenant scoping, WhatsApp gating. |
| [background-jobs.md](./background-jobs.md) | The arq worker and its three job types. |
| [live-events.md](./live-events.md) | SSE stream, Redis pub/sub, event taxonomy. |
| [caching-and-locking.md](./caching-and-locking.md) | Cache-aside helper, distributed lock, startup guard. |
| [testing.md](./testing.md) | pytest layout, what's covered. |
| [configuration.md](./configuration.md) | Settings, env vars, deployment knobs. |

## Existing per-app docs

Two more living documents live inside the backend itself and are kept in sync by convention:

- [`Voice-transcript/README.md`](../../Voice-transcript/README.md) — quick start + endpoint index.
- [`Voice-transcript/CLAUDE.md`](../../Voice-transcript/CLAUDE.md) — dev guidelines and active feature.
- `Voice-transcript/BACKEND_DOCS.md` and `Voice-transcript/FRONTEND_INTEGRATION.md` may also exist — those are kept by the per-feature commit discipline established in the README's "Documentation Maintenance Rule".

This `documentation/backend/` folder is the **system-level overview**. The per-app docs go deeper on specific endpoints and contracts.
