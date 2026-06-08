# Operations — deploy, environments, testing, automation

## Environments & secrets

### Backend (`Voice-transcript/`)

Configuration is centralized in [`app/core/config.py`](../Voice-transcript/app/core/config.py)
(a Pydantic settings object) and read from `.env`. See [`.env.example`](../Voice-transcript/.env.example)
for the full list (Twilio, AWS, Groq/LLM, Redis, `DATABASE_URL`, JWT secrets, govmap, `WORKERS`).

> 🚨 **The local backend `.env` points `DATABASE_URL` at the LIVE Supabase cloud Postgres**,
> not a local database. The local profile is the dev/ngrok profile, but it shares
> **production's Twilio account and database**. Be extremely careful running destructive
> DB scripts or migrations locally — you are usually pointed at prod data. To run against a
> throwaway Postgres instead, use the test compose + `.env.test` (below).

- `WORKERS > 1` enables the horizontal-scale safety path: the startup guard refuses to boot
  if Redis is unreachable, and the roll auto-pauses if it can't acquire the coordinator lock.

### Frontend (`Frontend-voice/`)

There is **no `environment.prod.ts`**. [`scripts/generate-env.js`](../Frontend-voice/scripts/generate-env.js)
generates [`src/environments/environment.ts`](../Frontend-voice/src/environments/environment.ts)
at build time (the `prebuild` npm hook) from `.env` locally or platform env vars on Vercel.

> Adding a new frontend env constant requires editing **both** the generator template
> (`generate-env.js`) and the committed `environment.ts` — otherwise the build or runtime
> will be missing the value.

## Deploy

### Backend → AWS App Runner

- Production runs on **AWS App Runner**, image pushed to **ECR**. CI builds on push to `main`.
- The container entrypoint [`start.sh`](../Voice-transcript/start.sh) runs
  **`alembic upgrade head`** (under `set -e`) before supervising `uvicorn` + the `arq` worker.
- ⚠️ Therefore a **broken Alembic migration chain = "Failed to deploy"** — App Runner can't
  start the container. The real error is in **CloudWatch application logs**, not the deploy UI.
  Keep the migration chain linear and `alembic upgrade head` green locally before pushing.
- Build image: [`Dockerfile`](../Voice-transcript/Dockerfile) (single-stage `python:3.11-slim`).

### Frontend → Vercel

- [`vercel.json`](../Frontend-voice/vercel.json) builds via `npm run build`, serves
  `dist/kolligent/browser` as an SPA with a catch-all rewrite to `index.html`.

## Testing

Conventions, the mocking cookbook, and the DB-target switch live in
[`Voice-transcript/TESTING.md`](../Voice-transcript/TESTING.md).

```bash
cd Voice-transcript
pip install -r requirements-dev.txt
pytest -m "not integration"     # fast: pure/mocked, no DB needed
pytest                          # full suite (integration tests need a DB)

# Run integration tests against a throwaway Postgres (NOT the live cloud DB):
docker compose -f docker-compose.test.yml up -d
cp .env.test.example .env.test
pytest
```

- **Definition of Done for a feature:** ships with at least one
  `tests/<area>/test_<feature>.py` (basic-sync style, named by spec ID) and a green
  `Voice-transcript tests` CI job. Prefer basic sync tests over end-to-end.
- Frontend: `npm test` (Karma/Jasmine, `*.spec.ts`).

## Contributing / git

- PRs are raised from the **`jabbourdan`** GitHub account (admin on this repo);
  `gh auth switch --user jabbourdan`. The `jabbourWearable` account is read-only.
- Default branch is `main`. Branch before committing; never commit straight to `main`.
- Keep the matching `spec.md` in sync with the implementation when behavior changes.

## Documentation automation

These `docs/` files are kept in sync with the code by a GitHub Action:

- **Workflow:** [`.github/workflows/docs-sync.yml`](../.github/workflows/docs-sync.yml)
- **Trigger:** push to `main` (including PR merges) that touches backend or frontend source.
- **What it does:** installs Claude Code, runs it headless against the diff with the prompt in
  [`.github/prompts/update-docs.md`](../.github/prompts/update-docs.md), and — if any doc
  changed — opens a **`docs: sync` pull request** for review (it never commits straight to
  `main`, which also prevents an infinite trigger loop).
- **Auth:** uses a **Claude subscription (Max/Pro)** via an OAuth token — no Anthropic API key
  needed. Runs consume your subscription quota, not API credits.
- **One-time setup required:**
  1. On your machine (already logged in to Claude Code), run **`claude setup-token`**. It opens a
     browser, then prints a long-lived (~1-year) OAuth token. Requires a paid Max/Pro plan.
  2. Add that token as a repository secret named **`CLAUDE_CODE_OAUTH_TOKEN`**
     (Settings → Secrets and variables → Actions).
  3. Enable **Settings → Actions → General → "Allow GitHub Actions to create and approve pull
     requests"** — otherwise the `GITHUB_TOKEN` can't open the `docs: sync` PR.

  > The workflow runs `claude -p` **without** `--bare`, because bare mode skips OAuth-token auth.
  > Rotate the token (~yearly) by re-running `claude setup-token` and updating the secret.

To refresh docs manually instead, run Claude Code locally with the same prompt, or rebuild the
knowledge graph first with `/understand-anything:understand --full` and re-generate.
