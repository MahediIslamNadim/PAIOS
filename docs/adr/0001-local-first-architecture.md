# ADR-0001: Local-First Desktop Architecture with Hybrid AI Runtime

- **Status:** Accepted
- **Date:** 2026-12-29
- **Related Specs:** `02.5-System-Principles-p1.md`, `05-AI-Runtime-Architecture-p1.md`, `19-Backend-Architecture.md`, `20-Desktop-Architecture.md`

## Context
PAIOS unifies personal learning, engineering, programming, research, health, and career data into a permanent knowledge graph ("Knowledge Never Dies"). Relying exclusively on cloud-hosted databases or third-party AI APIs introduces privacy risks, recurring latency/cost barriers, and offline unavailability.

## Decision
1. **Local-First Desktop Shell:** Package PAIOS as a cross-platform desktop application using **Tauri** (Windows & Linux) with a **Next.js / React / TypeScript** frontend.
2. **Structured + Vector Storage:** Use **PostgreSQL + pgvector** (with optional embedded SQLite for lightweight single-user local mode) and **Redis** for caching/queues via **NestJS + Prisma**.
3. **Hybrid AI Runtime:** Default to **Ollama** for private, offline-capable local inference and embeddings, while supporting optional OpenAI-compatible / **OpenRouter** cloud providers when higher reasoning capacity is explicitly needed.

## Consequences
### Positive
- Sensitive personal notes, health metrics, and engineering logs remain encrypted and accessible offline.
- Zero mandatory per-token API cost for routine indexing, tutoring, and semantic search.
- Clean separation between desktop UI, API layer, and swappable AI model providers.

### Trade-offs & Mitigations
- **Hardware constraints for local LLMs:** Mitigated by configurable model selection (`OLLAMA_DEFAULT_MODEL`) and optional cloud fallback via OpenRouter.
- **Multi-device sync complexity:** Deferred to Phase 5 optional encrypted cloud sync so Phase 1–4 focus on rock-solid single-user local reliability.
