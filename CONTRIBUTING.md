# Contributing to PAIOS

Thank you for contributing to **PAIOS (Personal AI Operating System)**. This guide operationalizes the standards defined in [23-Development-Rules.md](./23-Development-Rules.md).

## Git Workflow

### Branch Naming
Create a focused branch from `main` using one of these prefixes:
- `feature/<short-description>` — new module, feature, or specification section
- `fix/<short-description>` — bug fix or documentation correction
- `chore/<short-description>` — tooling, config, dependency, or housekeeping updates

### Commit Messages
Follow [Conventional Commits](https://www.conventionalcommits.org/):
- `feat:` — new capability or module
- `fix:` — bug fix
- `docs:` — architecture specs, READMEs, or ADRs
- `test:` — unit, integration, E2E, or AI evaluation tests
- `chore:` — build, CI, linting, or maintenance

### Pull Requests
- Fill out `.github/PULL_REQUEST_TEMPLATE.md` completely (summary, screenshots/logs where applicable, and testing notes).
- Never commit `.env` files, API keys, or local credentials. Use `.env.example` for new configuration variables.
- Every PR requires review plus passing lint, test, and build checks once code workspaces are initialized.

## Code & Documentation Standards

- **TypeScript:** Enable `strict` mode across frontend (`Next.js`) and backend (`NestJS`).
- **Formatting & Linting:** Use ESLint and Prettier consistently.
- **Naming Conventions:** `camelCase` for variables/functions, `PascalCase` for classes/types/components, and `kebab-case` for file names.
- **Module Docs:** Every code module should include a concise `README.md`, and every REST endpoint should carry Swagger/OpenAPI decorators (`/api/docs`).
- **Architecture Decisions:** Record significant technical or architectural trade-offs as numbered ADRs in [`docs/adr/`](./docs/adr/) using [`docs/adr/0000-template.md`](./docs/adr/0000-template.md).

## Testing Expectations

Align test coverage with [21-Testing-Strategy.md](./21-Testing-Strategy.md):
- **Unit & Integration:** Jest (target 80%+ unit coverage; cover all API endpoints)
- **End-to-End:** Playwright for critical user flows
- **Performance & AI Eval:** k6 latency benchmarks and repeatable prompt/accuracy checks
