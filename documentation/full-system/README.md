# Full System

System-level documentation that spans all three apps.

## Pages

| Page | Purpose |
| --- | --- |
| [architecture.md](./architecture.md) | The three-app topology, how the pieces fit together, and what each is responsible for. |
| [tech-stack.md](./tech-stack.md) | A consolidated view of every framework and runtime version across the stack. |
| [data-flow-and-contracts.md](./data-flow-and-contracts.md) | How the frontend, backend, and external services exchange data. REST, SSE, Twilio webhooks, Redis. |
| [deployment-and-infrastructure.md](./deployment-and-infrastructure.md) | AWS AppRunner, ECR, Vercel, Postgres, Redis. Production topology. |
| [ci-cd.md](./ci-cd.md) | GitHub Actions pipeline, image tagging, auto-deploy. |
| [local-development.md](./local-development.md) | How to run all three apps on your machine. |
| [environment-variables.md](./environment-variables.md) | Every env var across backend, frontend, landing page. |
| [conventions.md](./conventions.md) | Multi-tenant scoping, Hebrew RTL, branding history, async patterns. |
| [feature-specs-index.md](./feature-specs-index.md) | The 20 active Spec-Kit features with a one-line summary each. |
| [glossary.md](./glossary.md) | Roll, lead, briefing, summary, org, agent, campaign — defined. |

## Start here

If you're new, read in this order:

1. [architecture.md](./architecture.md)
2. [conventions.md](./conventions.md)
3. [data-flow-and-contracts.md](./data-flow-and-contracts.md)
4. [local-development.md](./local-development.md)
