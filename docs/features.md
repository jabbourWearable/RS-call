# Features & history

Features are developed spec-first using **speckit**. Each feature has a numbered folder under
`specs/NNN-name/` containing `spec.md`, `plan.md`, `tasks.md`, and supporting artifacts
(`research.md`, `data-model.md`, `contracts/`, `checklists/`).

> ⚠️ **`specs/` is gitignored** — the spec folders are local-only and do **not** ship with a
> clone. This file is the shared, version-controlled index of what was built. To make the
> specs themselves shared, remove `specs/` from `.gitignore`.

The per-app agent guides ([`Voice-transcript/CLAUDE.md`](../Voice-transcript/CLAUDE.md),
root [`CLAUDE.md`](../CLAUDE.md)) are also auto-generated from these feature plans and capture
the active tech stack per feature.

## Feature index

| # | Feature | Area |
|---|---|---|
| 001 | Calls-tab status gate / fix roll status gate | Calls |
| 002 | Fix rollup call bugs | Calls |
| 004 | Campaign settings audit | Campaigns |
| 005 | Edit LLM summary prompt | AI summaries |
| 006 | Lead timeline summary | Leads |
| 007 | WhatsApp-gated auth | Auth |
| 008 | Settings admin edit | Settings |
| 009 | Inbound call follow-up | Calls (inbound) |
| 010 | Org timezone sync | Timezones |
| 011 | Billing & usage dashboard | Billing |
| 012 | Landing page | Marketing |
| 013 | Tab loading indicators | Frontend UX |
| 014 | Polling efficiency | Frontend perf |
| 015 | Polling optimizations | Frontend perf |
| 019 | Realtime call summary | AI / realtime |
| 020 | Redis integration | Infra (Redis) |
| 021 | Redis cache & lock | Infra (Redis) |
| 022 | Extended Redis cache | Infra (Redis) |
| 023 | Leads/contacts pagination | Leads/Contacts |
| 024 | Fix campaign refresh | Campaigns |
| 025 | Fix call-action timing | Calls (realtime) |
| 026 | Force status update | Calls |
| 027 | Keep roll active in background tabs | Calls (softphone) |
| 028 | Instant call end | Calls (softphone) |
| 029 | Hangup optimistic UI | Calls (softphone) |
| 030 | Dashboard cache | Dashboard |
| 031 | Fix roll status queries | Calls |
| 032 | Subscription plan tiers | Billing/Plans |
| 033 | Lead meeting calendar | Meetings |
| 034 | Scheduled meeting calendar | Meetings |
| 035 | Campaign prompt studio | AI prompts |
| 036 | Real-estate market briefing | Real estate |

## Themes

- **Calling & the auto-dialer "roll"** (001, 002, 025–031) — the core dial → call → advance loop, softphone UX (instant end, optimistic hangup, background-tab resilience), and status correctness.
- **AI intelligence** (005, 006, 019, 035, 036) — Hebrew call summaries, editable/customizable summary & briefing prompts, lead timelines, and the real-estate market briefing.
- **Redis & scale** (020–022, 030) — pub/sub for live events, cache-aside on hot endpoints, distributed lock for horizontal-scale safety, dashboard caching.
- **Billing & plans** (011, 032) — usage/cost rollups, the price list, and plan-tier entitlement gating.
- **CRM surface** (004, 008, 010, 023, 033, 034) — campaigns, settings, timezones, pagination, and the meeting calendar.
- **Auth & onboarding** (007, 009) — WhatsApp-gated auth and inbound-call follow-up.

> When you ship a change, keep the matching `spec.md` in sync with the implementation
> (not just the code) — see the project's working conventions.
