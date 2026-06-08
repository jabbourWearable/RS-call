# Kolligent — Project Documentation

> **Kolligent** is an AI-powered outbound-calling platform and CRM for Israeli sales teams.
> It auto-dials lead lists (Twilio), transcribes every call (AWS Transcribe, he-IL),
> generates Hebrew AI call summaries (Groq) the moment a call ends, and organizes leads,
> contacts, calls, and campaigns in one Hebrew-first dashboard — with a standout
> real-estate market-briefing feature.

For the non-technical product pitch, see [`../PRODUCT.md`](../PRODUCT.md).

---

## Start here

| If you want to… | Read |
|---|---|
| Understand how the whole system fits together | [architecture.md](./architecture.md) |
| Work on the FastAPI backend | [backend.md](./backend.md) |
| Work on the Angular frontend(s) | [frontend.md](./frontend.md) |
| Know what features exist and their history | [features.md](./features.md) |
| Deploy, configure, test, or debug an environment | [operations.md](./operations.md) |

---

## Repository map

This is a multi-app monorepo. Folder names predate the **Voicely → Kolligent** rebrand, so they don't match the product name.

```
RS-call/
├── Voice-transcript/   FastAPI backend — calls, transcription, AI summaries, CRM API   ← see backend.md
├── Frontend-voice/     Angular 20 web app — the CRM dashboard + in-browser softphone   ← see frontend.md
├── Landing-page/       Angular 20 marketing/landing site (separate slim app)
├── AWS/                Infrastructure notes/config
├── docs/               ← you are here (high-level documentation)
├── PRODUCT.md          Plain-English product overview
├── CLAUDE.md           Instructions for AI coding agents (auto-generated)
└── redis-plan/ · analys-promt/ · instagram-launch/ · videos/   Supporting material
```

Only **Voice-transcript** and **Frontend-voice** are the product. The knowledge graph
(`.understand-anything/`) and these docs focus on those two apps.

---

## Where everything "lives" (in-repo vs. local-only)

A frequent point of confusion: most of the AI-tooling artifacts are **not** shared via
git. Three different homes, three different scopes:

| Artifact | Location | Shared via git? |
|---|---|---|
| **Application code** | `Voice-transcript/`, `Frontend-voice/`, `Landing-page/` | ✅ yes |
| **High-level docs** | `docs/`, `PRODUCT.md`, `CLAUDE.md` | ✅ yes |
| **Feature specs** | `specs/001…036/` (speckit) | 🚫 **gitignored — local only** |
| **Knowledge graph** | `.understand-anything/knowledge-graph.json` | 🚫 gitignored |
| **Repo-scoped skills + settings** | `.claude/` | 🚫 gitignored |
| **AI memory** | `~/.claude/projects/-Users-jabbour-Personal-dev-RS-call/memory/` | ❌ outside the repo, machine-local |
| **Global skills / agents / plugins** | `~/.claude/skills`, `~/.claude/agents`, `~/.claude/plugins` | ❌ machine-local |

> ⚠️ Because `specs/` is gitignored, the feature specs do **not** travel with a clone.
> [features.md](./features.md) is the shared, version-controlled index of that history.
> If you want the specs themselves shared, un-ignore `specs/` in `.gitignore`.

---

## Keeping these docs current

These docs are regenerated from the codebase. When source files change and you push/merge
to `main`, a GitHub Action (`.github/workflows/docs-sync.yml`) refreshes the affected docs
and opens a `docs: sync` pull request for review. See
[operations.md → Documentation automation](./operations.md#documentation-automation).
