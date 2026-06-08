# Task: keep `docs/` in sync with the code

You are running **headless in GitHub Actions CI**, on a fresh checkout of the `main` branch
of the Kolligent monorepo, right after a push merged source changes. Your only job is to
update the high-level documentation in the `docs/` folder so it stays accurate.

## What to do

1. The changed source files in this push are listed at the end of this prompt. Use
   `git diff` / `git log` to inspect the actual changes if it helps you understand them.
2. Read the current docs in `docs/` (`README.md`, `architecture.md`, `backend.md`,
   `frontend.md`, `features.md`, `operations.md`), the root `PRODUCT.md` and `CLAUDE.md`, and
   the changed source files.
3. Update **only** the docs that need it, so they reflect the new reality. Typical triggers
   for a doc edit:
   - A **new feature** (e.g. a new `specs/NNN-*` area, new service/router/component) → add it
     to `features.md` and, if it changes the architecture, to `architecture.md` /
     `backend.md` / `frontend.md`.
   - A **new or removed module/file**, a renamed service, a new integration, a new layer.
   - A **changed run/deploy/test command, env var, or operational gotcha** → `operations.md`.
   - A changed data-model entity or core flow → `architecture.md`.

## Files you may edit

You may edit **only** these, and nothing else (never application code, configs, or workflows):

- Any file under **`docs/`**.
- Root **`PRODUCT.md`** — only its plain-English content, and only when a real, user-facing
  product capability changed (a new customer-visible feature, a removed one). Preserve its
  marketing tone. Do **not** edit it for internal/technical changes. Leave the `## Documentation`
  pointer section and the closing link untouched.
- Root **`CLAUDE.md`** — only the manually-maintained `## 📖 Documentation — read this first`
  section (e.g. if a `docs/` file is added/removed/renamed). **Never touch** the auto-generated
  `## Active Technologies` / `## Recent Changes` sections or anything below them — speckit owns
  those.
- **Be surgical and conservative.** Make the smallest edits that keep the docs correct. If a
  change is internal/cosmetic and doesn't affect the high-level docs, **make no edit at all** —
  an empty diff is the correct, expected outcome for most pushes.
- **Don't invent.** Only document what you can see in the code. Don't add speculative content.
- **Preserve the existing structure, tone, tables, and link style.** Internal links are
  repo-relative and clickable, e.g. `[file](../Voice-transcript/app/main.py)`. New code
  references must use the same `../<path>` style and point at files that actually exist.
- Keep Kolligent's framing: AI outbound-calling platform + CRM for Israeli sales teams,
  FastAPI backend (`Voice-transcript/`) + Angular 20 frontend (`Frontend-voice/`), Hebrew-first.

Do not commit, push, or open a PR — the workflow handles that. Just edit the doc files.

---
