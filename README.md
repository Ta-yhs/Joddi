# Joddi Lite

> **Simulated Digital Banking Platform** — Double-entry ledger core, PostgreSQL-backed idempotency & concurrency guarantees, TOTP MFA & step-up authorization, cross-currency FX transfers, saved beneficiaries, scheduled transfers, holds/fees/interest, and a read-only multilingual (EN/TH) AI finance assistant. All balances and money movements are strictly simulated.

## Documentation & Contracts

- **Software Requirements Specification:** [docs/Joddi Software Requirements Specification.md](./docs/Joddi%20Software%20Requirements%20Specification.md)
- **Database ER Diagram (22 Tables):** [docs/er-diagram.html](./docs/er-diagram.html)
- **REST API Specification & Design:** [docs/Joddi API Specification.md](./docs/Joddi%20API%20Specification.md)
- **OpenAPI 3.1.0 Contract:** [contracts/openapi.yaml](./contracts/openapi.yaml) (interactive Swagger UI at `/docs` and schema at `/openapi.json` when `APP_ENV!=production`)

## Architecture Overview

```mermaid
flowchart LR
    Web["React 19 Web App (Customer + Mini Admin)"] -->|httpOnly Cookies + CSRF| Proxy["Caddy Reverse Proxy"]
    Mobile["Expo React Native App (Android-first Customer)"] -->|Bearer JWT + X-Client-Type: mobile| Proxy
    Shared["@joddi/shared (OpenAPI Types, Decimal Formatters, EN/TH i18n)"] -.-> Web
    Shared -.-> Mobile
    Proxy --> API["FastAPI Modular Monolith (12 Domain Modules)"]
    API --> PG["PostgreSQL 16 (22 Tables, Least-Privilege Roles)"]
    API --> Redis["Redis 7 (Rate Limiting + In-Process Fallback)"]
    API -->|Swappable Read-Only Tools| LLM["AI Provider (DeepSeek / Gemini / NVIDIA / Mock)"]
```

## Implemented Capabilities

- **Core Banking & Ledger:** Multi-currency customer accounts (`LAK`, `USD`, `THB`, max 5 open), double-entry immutable ledger (`1000` Cash Clearing, `1100` FX Clearing, `2000` Customer Deposits, `4000` Fee Income, `5000` Interest Expense), `SELECT ... FOR UPDATE` ascending-ID deadlock prevention, PostgreSQL idempotency keys, admin reversals, and invariant reconciliation (`I-1` to `I-3`).
- **Identity & Security:** Dual-mode auth (Web `httpOnly` cookies + CSRF; Mobile `Bearer` JWT in `expo-secure-store` with single-flight refresh rotation & reuse detection), TOTP MFA with backup codes & high-value step-up tokens, email verification & password reset flows, plus Mobile biometric unlock & background privacy blur shield.
- **Transfers, FX & Scheduling:** Same-currency and cross-currency FX transfers (with slippage checks and admin-managed rates/spreads), saved favorite beneficiaries, one-time and monthly recurring scheduled transfers with background worker execution, account holds (`available_balance = ledger_balance - active_holds`), fee charging, and period interest accrual.
- **Read-Only AI Copilot:** Bilingual (`en`/`th`) SSE-streaming assistant backed by 7 strictly read-only tools (accounts/balances, transactions, spending summary, FX rates, active holds, scheduled transfers), deterministic Python `Decimal` math, prompt-injection memo delimiting, and numeric claim validation.

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Backend** | Python 3.12 (`uv`), FastAPI, Async SQLAlchemy 2.0 (`asyncpg`), Alembic, Pydantic v2, Argon2id, PyJWT, PyOTP, Cryptography (Dual-mode Auth: Web Cookies + Mobile Bearer) |
| **Shared Package** | `@joddi/shared` (npm workspaces) — OpenAPI-generated TypeScript schema (`packages/shared/src/api/schema.d.ts`), `decimal.js` money formatters, timezone helpers, error catalog, EN/TH i18n |
| **Web Frontend** | React 19, Vite, TypeScript (strict), Tailwind CSS v4, React Router, TanStack Query, `openapi-fetch`, Vitest, Playwright |
| **Mobile App** | React Native (Expo, Android-first, Customer-only), Expo Router, NativeWind, `expo-secure-store`, `expo-local-authentication`, SSE AI chat, Jest + Maestro |
| **Database & Cache** | PostgreSQL 16 (least-privilege `joddi_migrator` & `joddi_app` roles + immutability triggers), Redis 7 (rate limiting with in-process fallback) |
| **AI Assistant** | DeepSeek / Gemini / NVIDIA NIM (OpenAI-compatible `openai` SDK) behind swappable `AIProvider` interface + `MockAIProvider` for CI/testing |
| **Infrastructure & CI** | Docker Compose, Caddy reverse proxy, GitHub Actions, Playwright E2E (Desktop + 360px Mobile) |

## Demo Credentials (Deterministic Seed)

Run `make seed` after `make migrate` to populate 3 users, 5 multi-currency accounts, ~69 transactions across 4 months, and 1 admin reversal:

| Role | Email | Password |
| :--- | :--- | :--- |
| **Customer (EN)** | `somchai@joddi.demo` | `DemoCustomer!2026` |
| **Customer (TH)** | `nattapong@joddi.demo` | `DemoCustomer!2026` |
| **Administrator (Web only)** | `admin@joddi.demo` | `DemoAdmin!2026` |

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

### 3. Install Dependencies, Migrate & Seed
```bash
make setup
make migrate
make seed
```

### 4. Start Dev Servers
```bash
# Terminal 1 — FastAPI Backend (http://localhost:8000, Swagger UI at /docs)
make dev-backend

# Terminal 2 — Vite React Frontend (http://localhost:5173)
make dev-frontend

# Terminal 3 (Optional) — Expo Metro Mobile Dev Server
make dev-mobile
```

### 5. Full Stack via Docker Compose
```bash
make docker-up      # Starts Postgres, Redis, Backend (auto-migrates), Frontend, and Caddy on :8080

# Live DeepSeek MVP Demo (Production Mode — requires AI_API_KEY, JWT_SECRET_KEY, MFA_ENCRYPTION_KEY in .env)
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

Mobile EAS build profiles (`development`, `preview`, `production`) are defined in [mobile/eas.json](mobile/eas.json).

## Common Commands

```bash
make lint             # ruff check/format + mypy --strict + @joddi/shared, frontend, and mobile tsc/eslint
make test             # pytest backend suite + @joddi/shared + frontend Vitest + mobile Jest tests
make test-e2e         # Playwright E2E tests (Desktop + 360px mobile)
make test-mobile-e2e  # Maestro Android E2E flows (mobile/.maestro/)
make openapi-gen      # regenerate packages/shared/src/api/schema.d.ts from contracts/openapi.yaml
make openapi-check    # verify zero OpenAPI client drift
```
