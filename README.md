# Finora Lite

> **Simulated Digital Banking Platform** — Double-entry ledger core, PostgreSQL-backed idempotency & concurrency guarantees, and a read-only multilingual (EN/TH) AI finance assistant. All balances and money movements are strictly simulated.

## Documentation & Contracts

- **Software Requirements Specification:** [docs/Finora Software Requirements Specification.md](./docs/Finora%20Software%20Requirements%20Specification.md)
- **Database ER Diagram (13 Tables):** [docs/er-diagram.html](./docs/er-diagram.html)
- **REST API Specification & Design:** [docs/Finora API Specification.md](./docs/Finora%20API%20Specification.md)
- **OpenAPI 3.1.0 Contract:** [contracts/openapi.yaml](./contracts/openapi.yaml)

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Backend** | Python 3.12 (`uv`), FastAPI, Async SQLAlchemy 2.0 (`asyncpg`), Alembic, Pydantic v2, Argon2id, PyJWT, Pandas (Dual-mode Auth: Web Cookies + Mobile Bearer) |
| **Shared Package** | `@finora/shared` (npm workspaces) — OpenAPI-generated TypeScript schema (`packages/shared/src/api/schema.d.ts`), `decimal.js` money formatters, timezone helpers, error catalog, EN/TH i18n |
| **Web Frontend** | React 19, Vite, TypeScript (strict), Tailwind CSS v4, shadcn/ui, React Router, TanStack Query, `openapi-fetch` |
| **Mobile App (Phase 2+)** | React Native (Expo, Android-first, Customer-only), Expo Router, NativeWind, React Native Reusables, `expo-secure-store`, SSE AI chat |
| **Database & Cache** | PostgreSQL 16 (least-privilege `finora_migrator` & `finora_app` roles), Redis 7 (rate limiting with in-process fallback) |
| **AI Assistant** | DeepSeek API (OpenAI-compatible `openai` SDK) behind swappable `AIProvider` interface + `MockAIProvider` for CI/testing |
| **Infrastructure & CI** | Docker Compose, Caddy reverse proxy, GitHub Actions, Playwright E2E |

## Quick Start (Local Development)

### 1. Environment Variables
```bash
cp .env.example .env
```

### 2. Database Bootstrap (Choose One)

**Option A — Using Local PostgreSQL:**
```bash
sudo -u postgres psql -f infra/postgres/init.sql
```

**Option B — Using Docker Compose (PostgreSQL 16 + Redis 7):**
```bash
make docker-dev-up
```

### 3. Install Dependencies & Run Migrations
```bash
make setup
make migrate
```

### 4. Start Dev Servers
```bash
# Terminal 1 — FastAPI Backend (http://localhost:8000)
make dev-backend

# Terminal 2 — Vite React Frontend (http://localhost:5173)
make dev-frontend
```

## Common Commands

```bash
make lint           # ruff check/format + mypy --strict + @finora/shared tsc + frontend tsc/eslint
make test           # pytest backend suite + @finora/shared unit tests
make openapi-gen    # regenerate packages/shared/src/api/schema.d.ts from contracts/openapi.yaml
make openapi-check  # verify zero OpenAPI client drift
make test-e2e       # Playwright E2E tests (Desktop + 360px mobile)
```
