# Frontend — `Frontend-voice`

The Angular 20 CRM application. Where agents and admins actually work. Hebrew-first, RTL-aware, with English and Arabic translations. Embeds the Twilio Voice SDK for in-browser calling.

## Pages

| Page | Purpose |
| --- | --- |
| [architecture.md](./architecture.md) | App structure, bootstrap, standalone-component pattern, conventions. |
| [routing-and-guards.md](./routing-and-guards.md) | Every route, every guard. |
| [pages.md](./pages.md) | Walkthrough of each feature area. |
| [services.md](./services.md) | Service inventory — Auth, Twilio, Roll, LiveEvents, etc. |
| [components.md](./components.md) | Shared UI components — header, sidebar, loading shells. |
| [twilio-integration.md](./twilio-integration.md) | How in-browser calling works end-to-end. |
| [auth-flow.md](./auth-flow.md) | Sign-in, refresh, WhatsApp gating, session persistence. |
| [live-events-client.md](./live-events-client.md) | SSE consumer with auth-aware token, backoff, reconnect. |
| [state-management.md](./state-management.md) | RxJS + Signals — the deliberate non-NgRx pattern. |
| [i18n-and-rtl.md](./i18n-and-rtl.md) | Translation files, language switching, RTL handling. |
| [styling.md](./styling.md) | Tailwind v4 setup, theme, custom variants. |
| [environment-and-build.md](./environment-and-build.md) | `generate-env.js`, Vercel, build targets. |
| [interceptors.md](./interceptors.md) | HTTP interceptors (auth + ngrok). |

## Start here

1. [architecture.md](./architecture.md) — package layout and bootstrap.
2. [routing-and-guards.md](./routing-and-guards.md) — what's at every URL.
3. [services.md](./services.md) — where the logic lives.
4. [twilio-integration.md](./twilio-integration.md) and [live-events-client.md](./live-events-client.md) — the two real-time paths.
