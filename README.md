# PAIOS — Personal AI Operating System

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Version](https://img.shields.io/badge/Version-1.0.0--Planning-orange)
![Documentation](https://img.shields.io/badge/Spec%20Docs-129%20Files-brightgreen)

> **Learn Everything. Remember Forever. Build Without Limits.**

**Personal AI Operating System (PAIOS)** is the architecture and design specification for an AI-first, local-first desktop platform that unifies learning, research, engineering, programming, productivity, analytics, health, career, and startup workflows into one connected ecosystem.

## Core Philosophy

1. **Everything is Connected** — Books, notes, code, research, projects, and career records cross-reference automatically.
2. **AI First** — Proactive revision recommendations, study planning, tutoring, coding assistance, and knowledge synthesis.
3. **Knowledge Never Dies** — Permanent structured memory across books, mistakes, experiments, and decisions.
4. **Learn Once, Use Forever** — Concepts mastered in one domain automatically link across related engineering and research work.
5. **AI Digital Twin** — Tracks what you know, what is fading, and what to study or build next.
6. **Local First** — Offline-capable local database, encrypted storage, and local AI support with optional cloud sync.

## Planned Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | Next.js, React, TypeScript, Tailwind CSS, shadcn/ui |
| **Desktop** | Tauri (Windows & Linux) |
| **Backend** | NestJS, Prisma, PostgreSQL, Redis |
| **AI Runtime** | Ollama (local), OpenRouter, OpenAI-compatible APIs |
| **Vision / OCR / Speech** | OpenCV, MediaPipe, Tesseract, Whisper |

## Documentation Index

Start with [00-README.md](./00-README.md) for the full executive introduction, or jump directly to any specification module below:

### Foundation & Core Architecture
| # | Section | Parts | Entry Document |
| :--- | :--- | :---: | :--- |
| 00 | Overview & Manifesto | 1 | [00-README.md](./00-README.md) |
| 01 | Vision & Product Goals | 3 | [01-Vision-p1.md](./01-Vision-p1.md) |
| 02 | System Overview | 3 | [02-System-Overview-p1.md](./02-System-Overview-p1.md) |
| 02.5 | System Principles | 2 | [02.5-System-Principles-p1.md](./02.5-System-Principles-p1.md) |
| 03 | System Architecture | 15 | [03-System-Architecture-p1.md](./03-System-Architecture-p1.md) |
| 04 | Unified Data Platform | 14 | [04-Unified-Data-Platform-p1.md](./04-Unified-Data-Platform-p1.md) |
| 05 | AI Runtime Architecture | 17 | [05-AI-Runtime-Architecture-p1.md](./05-AI-Runtime-Architecture-p1.md) |

### Domain Workspaces & Modules
| # | Section | Parts | Entry Document |
| :--- | :--- | :---: | :--- |
| 06 | Learning System | 12 | [06-Learning-System-p1.md](./06-Learning-System-p1.md) |
| 07 | Engineering Workspace | 10 | [07-Engineering-Workspace-p1.md](./07-Engineering-Workspace-p1.md) |
| 08 | Programming Workspace | 10 | [08-Programming-Workspace-p1.md](./08-Programming-Workspace-p1.md) |
| 09 | Research Workspace | 8 | [09-Research-Workspace-p1.md](./09-Research-Workspace-p1.md) |
| 10 | Productivity | 8 | [10-Productivity-p1.md](./10-Productivity-p1.md) |
| 11 | Monitoring & Focus Detection | 7 | [11-Monitoring-p1.md](./11-Monitoring-p1.md) |
| 12 | Analytics | 6 | [12-Analytics-p1.md](./12-Analytics-p1.md) |
| 13 | Health | 2 | [13-Health-p1.md](./13-Health-p1.md) |
| 14 | Career | 1 | [14-Career-p1.md](./14-Career-p1.md) |
| 15 | Startup | 1 | [15-Startup-p1.md](./15-Startup-p1.md) |

### Implementation Blueprints
| # | Section | Document |
| :--- | :--- | :--- |
| 16 | Database Schema | [16-Database-Schema.md](./16-Database-Schema.md) |
| 17 | API Architecture | [17-API-Architecture.md](./17-API-Architecture.md) |
| 18 | Frontend Architecture | [18-Frontend-Architecture.md](./18-Frontend-Architecture.md) |
| 19 | Backend Architecture | [19-Backend-Architecture.md](./19-Backend-Architecture.md) |
| 20 | Desktop Architecture | [20-Desktop-Architecture.md](./20-Desktop-Architecture.md) |
| 21 | Testing Strategy | [21-Testing-Strategy.md](./21-Testing-Strategy.md) |
| 22 | Deployment Guide | [22-Deployment-Guide.md](./22-Deployment-Guide.md) |
| 23 | Development Rules | [23-Development-Rules.md](./23-Development-Rules.md) |
| 24 | Future Roadmap | [24-Roadmap.md](./24-Roadmap.md) |

## Contributor & Setup Resources

- **Environment Configuration:** Copy [`.env.example`](./.env.example) to `.env` when setting up local services (PostgreSQL/pgvector, Redis, Ollama, and optional cloud AI fallback).
- **Contribution Guide:** See [CONTRIBUTING.md](./CONTRIBUTING.md) for branch naming, Conventional Commits, TypeScript strictness, and testing targets.
- **PR Checklist:** Standardized in [`.github/PULL_REQUEST_TEMPLATE.md`](./.github/PULL_REQUEST_TEMPLATE.md).
- **Architecture Decision Records (ADRs):** Tracked in [`docs/adr/`](./docs/adr/) (starting with [ADR-0001](./docs/adr/0001-local-first-architecture.md) and [ADR Template](./docs/adr/0000-template.md)).

## Project Roadmap

- **Phase 1 — Foundation (Current):** Architecture documentation (complete), monorepo setup, Core System & Learning System.
- **Phase 2 — Core Modules:** Productivity, Programming Workspace, Engineering Workspace (drone/embedded), Research Workspace.
- **Phase 3 — AI Integration:** AI Runtime, Tutor, Planner, Coding Assistant, Recommendation & Prediction engines.
- **Phase 4 — Advanced Features:** Focus monitoring, analytics dashboards, Health, Career, and Startup modules.
- **Phase 5 — Polish & Scale:** Mobile companion app, optional cloud sync, collaboration, and experimental AR/VR learning.

## Author & License

Created by **Mahedi Islam Nadim**. Licensed under the MIT License — see [LICENSE](./LICENSE) for details.
