# Frontend

- **`Frontend-voice/`** — the product: the CRM dashboard + in-browser Twilio softphone. Angular 20.
- **`Landing-page/`** — the marketing/landing site. A **static HTML/CSS** page (no framework, no build); not covered by the knowledge graph.

---

## `Frontend-voice/` — the app

- **Stack:** Angular 20 (standalone components), TypeScript ~5.8 strict, RxJS 7, `@ngx-translate/core` (he/en/ar, RTL), TailwindCSS 4, `@twilio/voice-sdk` (WebRTC softphone), `@microsoft/fetch-event-source` (SSE), FullCalendar (meetings), ApexCharts (dashboards), jsPDF + xlsx (exports).
- **npm package:** `kolligent` v4.x. *(The Angular CLI project name is still the template's `trezo`; the stock README is also unchanged from the template.)*
- **Entry:** [`src/main.ts`](../Frontend-voice/src/main.ts) → [`app.ts`](../Frontend-voice/src/app/app.ts) (root component) wired by [`app.config.ts`](../Frontend-voice/src/app/app.config.ts).

### Layout

```
src/app/
├── app.routes.ts        Central route table (highest fan-out) → standalone components
├── app.config.ts        Router, HttpClient + interceptors, animations, ngx-translate
├── guards/              auth.guard.ts, admin.guard.ts (functional guards)
├── interceptors/        auth.interceptor.ts (bearer + 401 refresh), ngrok.interceptor.ts
├── services/            HTTP/SSE clients + client state (see below)
├── lead-management/     Smart container: list/detail/timeline + the auto-dialer roll + softphone
├── campaigns/ · leads/ · contacts/ · scheduled-meetings/   CRM feature screens
├── main-dashboard/      Dashboards (incl. real-estate-agent overview)
├── app-settings/        Org settings: general, phone-numbers, user-management, billing
├── authentication/      Sign-in, WhatsApp-gated auth/recovery, lock screen, confirm-email
└── common/              Header, sidebar, footer, loading shells, toasts, directives, pipes
```

### Services & state (`src/app/services/` + feature services)

Angular standalone services hold client state and talk to the backend:

| Service | Role |
|---|---|
| [`auth/auth.service.ts`](../Frontend-voice/src/app/services/auth/auth.service.ts) | Central auth — sign-in/out, token refresh, current-user **signal** state, org users/timezone (highest fan-in) |
| [`lead-management/roll.service.ts`](../Frontend-voice/src/app/lead-management/roll.service.ts) | Auto-dialer roll lifecycle, status polling, optimistic-hangup UI, call-end retries |
| [`lead-management/twilio-voice.service.ts`](../Frontend-voice/src/app/lead-management/twilio-voice.service.ts) | Wraps the `@twilio/voice-sdk` Device for in-browser WebRTC calling |
| [`services/live-events/live-events.service.ts`](../Frontend-voice/src/app/services/live-events/live-events.service.ts) | SSE client with token auth + exponential-backoff reconnect |
| [`services/data-cache/data-cache.service.ts`](../Frontend-voice/src/app/services/data-cache/data-cache.service.ts) | In-memory TTL cache enabling stale-while-revalidate (`peek`) |
| [`common/loading/loading-state.service.ts`](../Frontend-voice/src/app/common/loading/loading-state.service.ts) | Per-route loading state machine (debounced reveal / still-working / timeout / offline) |
| [`services/notifications/inbound-notifications.service.ts`](../Frontend-voice/src/app/services/notifications/inbound-notifications.service.ts) | Inbound-call notifications: visibility-gated polling + live stream |
| `campaigns/`, `leads/`, `billing/`, `org-settings/`, `timezone/` services | Thin HTTP clients per domain; `org-date.pipe.ts` formats dates in the org timezone |

### Conventions & patterns

- **Standalone components** (no NgModules); routes lazy-map to components in [`app.routes.ts`](../Frontend-voice/src/app/app.routes.ts).
- **Signals** for reactive state (e.g. current user in `AuthService`); **RxJS** for streams (debounced search triggers, SSE).
- **Auth pipeline:** `auth.interceptor.ts` attaches the bearer token and transparently refreshes on 401 with a single shared in-flight refresh; `auth.guard.ts` / `admin.guard.ts` gate routes.
- **i18n + RTL:** `@ngx-translate` with he/en/ar; theme + text direction managed by `toggle.service.ts` and persisted to `localStorage`. Translation dictionaries live in `public/i18n/` (excluded from analysis for size).
- **Polling is visibility-gated** to stay cheap in background tabs (page-visibility + tab-flash services).

### Environment generation (important)

There is **no `environment.prod.ts`**. [`src/environments/environment.ts`](../Frontend-voice/src/environments/environment.ts) is **auto-generated at build time** by [`scripts/generate-env.js`](../Frontend-voice/scripts/generate-env.js) (the `prebuild` npm hook), reading `.env` locally (dotenv) or platform env vars on Vercel. **A new env constant must be added in both the generator template and any committed `environment.ts`.** See [operations.md](./operations.md#environments--secrets).

### Running it

```bash
npm install
npm start          # ng serve (runs prebuild → generates environment.ts)
npm run build      # production build → dist/kolligent/browser
npm test           # Karma/Jasmine unit tests
```

---

## `Landing-page/`

A self-contained **static** marketing site: a single [`index.html`](../Landing-page/index.html) + [`styles.css`](../Landing-page/styles.css), no framework and no build step. It **does not call the backend or authenticate**. Trilingual (he default / en / ar) via inline `data-he`/`data-ar` attributes and a small language-switcher script; the choice is persisted in `localStorage['kolligent_lang']`. The sign-up modal submits via EmailJS. Vercel deploys the folder as static (`vercel.json` → `framework: null`, no build); CI serves it and runs k6 smoke + load tests. It is intentionally excluded from the knowledge graph (`.understandignore`) so analysis stays focused on the product app.
