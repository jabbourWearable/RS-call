# Kolligent — Project Documentation

This folder is the canonical, human-readable documentation set for the **Kolligent** project (formerly *Voicely*) — a multi-tenant outbound-calling CRM built for Israeli sales teams.

The repository is a polyrepo monolith with three independently deployable applications plus a spec-driven feature design process.

## Layout

| Section | What's inside |
| --- | --- |
| [full-system/](./full-system/) | System-level architecture, deployment, CI/CD, conventions, and the feature-spec index. Read this first. |
| [backend/](./backend/) | The FastAPI service in `Voice-transcript/` — API, models, services, integrations, background jobs, caching, auth. |
| [frontend/](./frontend/) | The Angular 20 CRM app in `Frontend-voice/` — routes, services, Twilio integration, live events, i18n. |
| [landing-page/](./landing-page/) | The Angular marketing site in `Landing-page/` — pages, sections, WhatsApp integration, Vercel deployment. |

## Quick start

1. **Get the lay of the land:** [full-system/architecture.md](./full-system/architecture.md)
2. **Run the stack locally:** [full-system/local-development.md](./full-system/local-development.md)
3. **Find an endpoint:** [backend/api-reference.md](./backend/api-reference.md)
4. **Find a route or page:** [frontend/routing-and-guards.md](./frontend/routing-and-guards.md)
5. **Look up a feature:** [full-system/feature-specs-index.md](./full-system/feature-specs-index.md)

## Conventions of this documentation

- File paths in the docs use clickable relative links, e.g. [`Voice-transcript/app/main.py`](../Voice-transcript/app/main.py).
- Code snippets are **illustrative**, not generated — when implementations drift, the source code in the repo is the source of truth.
- "Backend" = `Voice-transcript/`. "Frontend" = `Frontend-voice/`. "Landing" = `Landing-page/`. Folder names are historical and have not been renamed since the Voicely → Kolligent rebrand (2026-04-23).
- All examples assume **Asia/Jerusalem** timezone and Hebrew RTL as primary locale.

## Source of truth

When this documentation conflicts with the codebase, **the codebase wins.** When it conflicts with `CLAUDE.md` files (auto-generated per-app dev guidelines), the `CLAUDE.md` files win — they are updated automatically with every shipped feature.

| Authoritative file | Scope |
| --- | --- |
| [`CLAUDE.md`](../CLAUDE.md) | Root — feature stack + dep matrix across all 20 active specs |
| [`Voice-transcript/CLAUDE.md`](../Voice-transcript/CLAUDE.md) | Backend dev guidelines |
| [`Voice-transcript/README.md`](../Voice-transcript/README.md) | Backend quick start + endpoint index |
| [`specs/`](../specs/) | One folder per feature; each has `spec.md` + `plan.md` |

---

*Documentation generated 2026-05-21. Maintained alongside the codebase.*
