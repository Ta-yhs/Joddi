# Finora Lite: Software Requirements Specification

November 25, 2026

Retains the core engineering differentiators—double-entry ledger, concurrency and idempotency guarantees, and a secure read-only AI finance assistant—while trimming secondary CRUD modules to ensure timely delivery of a polished live demo.

## 1. Introduction

### 1.1 Purpose

This document defines the software requirements for **Finora Lite**, a simulated digital banking platform with a secure, read-only AI finance assistant. It serves as the primary reference for database design (13-table ER schema), API specification, implementation, and automated testing.

### 1.2 Project Overview

Finora Lite allows customers to hold simulated multi-currency accounts, execute virtual deposits, withdrawals, and same-currency transfers, inspect transaction history, and ask an AI assistant about their finances in English or Thai. Administrators can reverse completed transactions, trigger ledger reconciliation, and inspect audit logs. All money is simulated; no real bank, card network, or payment rail is connected.

Finora Lite is designed as a focused full-stack and fintech engineering portfolio project built around three core differentiators:

1. A double-entry ledger core that remains balanced, immutable, and auditable under high concurrency and client retries.

2. A clean, type-safe full-stack web application with an OpenAPI-generated TypeScript client and clear money-movement UX.

3. A read-only multilingual AI finance assistant backed by deterministic backend calculations, strict numeric validation, and backend-enforced authorization.

### 1.3 Objectives

1. Build an immutable double-entry banking core whose books always balance and reconcile.

2. Guarantee safe concurrent transfers with deadlock prevention and PostgreSQL-backed idempotency.

3. Deliver a responsive web application and a Customer-focused React Native (Expo, Android-first) mobile application sharing an OpenAPI-generated, type-safe TypeScript package (`@finora/shared`) and realistic seed data.

4. Provide a read-only English and Thai AI assistant that cannot modify data or access other customers' records.

5. Provide essential admin integrity tooling: transaction reversal, reconciliation execution, and append-only audit logs.

6. Demonstrate production engineering practices through financial integrity tests, AI safety tests, E2E tests, and CI/CD.

### 1.4 Scope Summary

| Category | In-Scope (Finora Lite) | Out-of-Scope (Deferred / Cut) | 
| ----- | ----- | ----- | 
| **Authentication & Access** | Email/password registration and login, Argon2id hashing, 5-attempt lockout, rotating refresh tokens with reuse detection (Web: `httpOnly` cookies + CSRF; Mobile: `Authorization: Bearer` + JSON refresh tokens via `X-Client-Type: mobile` stored in `expo-secure-store`), single `role` column (`CUSTOMER`, `ADMIN`), object-level ownership checks. | Separate RBAC tables (`roles`/`permissions`/`user_roles`), TOTP MFA, email verification, password reset flow, step-up authentication, Mobile Biometric Unlock & Privacy Blur (Post-MVP Phase 4). | 
| **Clients & Code Sharing** | Responsive Web App (`CUSTOMER` + Mini `ADMIN`, down to 360 px), Customer-only React Native Mobile App (Expo, Android-first, NativeWind + RN Reusables), shared `@finora/shared` npm workspace package (OpenAPI types, decimal formatters, error catalog, i18n `en`/`th`). | Native iOS distribution in MVP (cross-platform code ready for EAS Cloud Build later), Mobile Mini Admin views (`ADMIN` remains Web-only). |
| **Accounts & Currencies** | Customer accounts in LAK, USD, and THB; `ACTIVE`, `FROZEN`, and `CLOSED` states; same-currency transfers; environment-configured limits. | Cross-currency transfers, exchange rates table, account products table, saved beneficiaries, joint accounts. | 
| **Core Banking & Ledger** | Double-entry Chart of Accounts (`1000` Cash Clearing, `2000` Customer Deposits), immutable journal and ledger entries, row-level locking, PostgreSQL idempotency keys, admin compensating reversals, reconciliation runner. | Asynchronous payment queues, account holds, fees and interest, recurring or scheduled transactions. | 
| **Personal Finance (PFM)** | Fixed transaction `category` enum on the `transactions` table (`FOOD`, `TRANSPORT`, `SHOPPING`, `BILLS`, `SALARY`, `TRANSFER`, `OTHER`) for spending analytics. | Full PFM module (custom categories, budgets, savings goals, manual off-platform cash entries, budget alerts). | 
| **AI Assistant** | Read-only chat in English and Thai, 4 read-only tools, backend-enforced session identity, deterministic `Decimal`/Pandas math, numeric claim validation with fallback, prompt injection defense, tool call logging, SSE streaming (with JSON fallback on mobile). | Lao language support, spending forecasts, rule-based anomaly alerts, ML fraud detection. | 
| **Admin, Notifications & Ops** | Single-page Web Mini Admin view (reversal, reconciliation trigger/results, audit log viewer), append-only audit logs, `pytest` concurrency test suite, Docker Compose live demo. | Full Admin Console, in-app/email/push notifications, audit log hash-chaining, system settings UI, k6 load testing. | 

## 2. Glossary, Assumptions, and Constraints

### 2.1 Glossary

| Term | Definition | 
| ----- | ----- | 
| **Simulated** | All balances and money movements are virtual. A persistent banner states this across all screens and receipts. | 
| **Customer Account** | A credit-normal liability ledger account owned by one user under parent GL account `2000`. | 
| **GL Account** | An internal general ledger account from the chart of accounts, instantiated per currency. | 
| **Journal Entry** | An immutable header grouping balanced ledger lines posted together for a single transaction. | 
| **Ledger Entry (Line)** | A single immutable `DEBIT` or `CREDIT` line with a positive amount against either one customer account or one GL account in one currency. | 
| **Compensating Entry** | A new journal entry created by a `REVERSAL` transaction that reverses an earlier journal without altering the original record. | 
| **Idempotency Key** | A client-generated UUID sent with every money-moving request to make retries safe. | 
| **Reconciliation** | Automated verification of stored account balances and double-entry invariants against ledger entries. | 

### 2.2 Assumptions and Technology Constraints

* Solo developer delivery targeting a complete, deployable portfolio release.

* The external LLM provider is treated as an untrusted, replaceable service accessed behind an abstraction layer.

* **Technology Stack:** React with TypeScript (web frontend), React Native with Expo, Expo Router, NativeWind, and React Native Reusables (Android-first mobile client), `@finora/shared` via npm workspaces (OpenAPI types, decimal money formatters, error catalog, i18n), Python with FastAPI (backend), PostgreSQL with SQLAlchemy 2.0 and Alembic (database), Redis (rate limiting only), Docker Compose, and GitHub Actions.

* All clients communicate strictly through REST APIs; direct database access from any client is prohibited.

## 3. System Architecture

Finora Lite is structured as a **modular monolith**: a single deployable backend with clearly separated domain modules.

### 3.1 System Components

| Component | Technology | Responsibility | 
| ----- | ----- | ----- | 
| **Web App** | React, TypeScript, Tailwind, shadcn/ui | Customer UI, AI chat interface, and single-page Mini Admin UI; consumes `@finora/shared`. | 
| **Mobile App** | React Native, Expo, Expo Router, NativeWind | Customer-only mobile banking app (Android-first, cross-platform codebase); Bearer JWT + `expo-secure-store`, SSE AI chat with JSON fallback; consumes `@finora/shared`. |
| **Shared Package** | TypeScript (`@finora/shared`, npm workspaces) | OpenAPI-generated `schema.d.ts`, `decimal.js` currency formatters (`LAK`/`USD`/`THB`), `Asia/Vientiane` date helpers, error code catalog, and `en`/`th` i18n dictionaries. |
| **Backend API** | Python, FastAPI | REST endpoints, dual-mode authentication (Cookies for Web, Bearer for Mobile), authorization, domain services, and deterministic analytics. | 
| **Database** | PostgreSQL (SQLAlchemy, Alembic) | System of record for accounts, ledger, transactions, idempotency keys, AI logs, and audit logs. | 
| **Cache / Rate Limiter** | Redis | Rate limiting for authentication, transfer, and AI endpoints; never used as a source of truth. | 
| **AI Provider** | Gemini or Claude API | Natural language understanding and explanation behind a swappable provider interface. | 
| **Analytics** | Python `Decimal`, Pandas | Deterministic summaries and aggregations computed strictly in the backend. | 

### 3.2 Domain Modules and Architectural Principles

**Domain Modules:** `identity`, `accounts`, `ledger`, `transactions`, `ai`, `admin`, `audit`.

**Architectural Principles:**

1. Only the `ledger` module's posting service may write journal entries, ledger entries, or update account balances.

2. Business logic resides in service classes, never in API routers.

3. Modules interact through service interfaces rather than mutating each other's tables directly.

4. The `ai` module reads financial data exclusively through the same authorized services used by REST endpoints.

5. OpenAPI is the contract; the TypeScript client is generated from it and checked for drift in CI.

## 4. Users, Roles, and Access Control

### 4.1 Roles

* **Customer (`CUSTOMER`):** Manages own accounts, executes simulated deposits, withdrawals, and transfers, views own transaction history, and interacts with the AI assistant. Cannot view other customers' data, access admin views, or modify ledger records.

* **Administrator (`ADMIN`):** Reverses completed transactions with a recorded reason, runs and reviews ledger reconciliation, freezes or unfreezes accounts, and reviews append-only audit logs. Cannot edit or delete ledger entries or initiate customer transfers.

### 4.2 Access Control Rules

* **RBAC-1:** Every protected endpoint independently validates identity and role, denying access by default.

* **RBAC-2:** Object-level authorization verifies ownership on every customer-owned resource (accounts, transactions, AI conversations) to prevent IDOR.

* **RBAC-3:** Privileged actions (reversals, freezes, on-demand reconciliation) are recorded in `audit_logs`.

## 5. Core Banking Domain Rules

### 5.1 Chart of Accounts

GL accounts exist per currency (for example `1000-LAK`, `1000-USD`, `1000-THB`, `2000-LAK`, `2000-USD`, `2000-THB`). Each customer account references its currency's `2000` GL account as its parent.

| Code | Name | Type | Normal Balance | Purpose | 
| ----- | ----- | ----- | ----- | ----- | 
| `1000` | Cash Clearing (Simulated) | `ASSET` | `DEBIT` | Counter-account for simulated deposits and withdrawals. | 
| `2000` | Customer Deposits | `LIABILITY` | `CREDIT` | Parent control account for all customer accounts. | 

### 5.2 Journal Templates

| Transaction Type | Debit | Credit | Notes | 
| ----- | ----- | ----- | ----- | 
| `DEPOSIT` | `1000` Cash Clearing (currency) | Customer account | Simulated cash-in, clearly labeled as simulated. | 
| `WITHDRAWAL` | Customer account | `1000` Cash Clearing (currency) | Simulated cash-out. | 
| `TRANSFER` | Source customer account | Destination customer account | Same-currency transfer between own or different customers' accounts. | 
| `REVERSAL` | Original credited accounts | Original debited accounts | Mirrors original lines, links to the reversed journal, and leaves original entries untouched. | 

### 5.3 Ledger Invariants

Verified automatically by the reconciliation service:

* **I-1 (Journal Balance):** Every journal entry balances per currency ($\sum \text{DEBIT} = \sum \text{CREDIT}$).

* **I-2 (Account Balance Consistency):** Every customer account's stored `ledger_balance` equals the sum of its `CREDIT` ledger lines minus the sum of its `DEBIT` ledger lines.

* **I-3 (System Conservation):** Per currency, the net balance of GL account `1000` equals the sum of `ledger_balance` across all customer accounts in that currency. Money is never created or destroyed outside simulated cash clearing.

### 5.4 Transaction State Machine

Valid states: `PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`, `REVERSED`.

| Transition | Condition | 
| ----- | ----- | 
| `(new)` to `PENDING` | Request passes schema validation; idempotency key is recorded in its own short transaction. | 
| `PENDING` to `PROCESSING` | Business validation begins and row locks are acquired on involved accounts. | 
| `PROCESSING` to `COMPLETED` | Journal entry and ledger lines are posted and balances updated in a single ACID database transaction. | 
| `PENDING` or `PROCESSING` to `FAILED` | Validation failure or runtime error; transaction rolls back completely; `failure_reason` is recorded; no ledger lines exist. | 
| `COMPLETED` to `REVERSED` | A `REVERSAL` transaction posts a compensating journal and links to the original transaction. | 

**Rules:** `FAILED` and `REVERSED` are terminal states. A `REVERSAL` transaction cannot itself be reversed. Ledger lines exist only for `COMPLETED` transactions (and successful `REVERSAL` transactions). A transfer reversal is rejected if the destination account lacks sufficient funds (negative balances are prohibited).

### 5.5 Balance Model, Concurrency, and Idempotency

* **Balance Model:** Customer accounts store `ledger_balance`, updated exclusively by the posting service inside the same database transaction as the ledger lines. A database `CHECK (ledger_balance >= 0)` constraint enforces non-negative balances as defense in depth.

* **CON-1 (Row Locking):** Posting acquires `SELECT ... FOR UPDATE` locks on every affected account before verifying balances.

* **CON-2 (Deadlock Prevention):** Account locks are always acquired in ascending `account.id` order.

* **CON-3 (Isolation & Retry):** Default isolation is `READ COMMITTED` with explicit locks. Serialization or deadlock failures are retried up to three times with exponential backoff.

* **IDEM-1:** Every money-moving endpoint requires an `Idempotency-Key` header (UUID) generated by the client per confirmed action.

* **IDEM-2:** Keys are persisted in PostgreSQL under `UNIQUE (user_id, idempotency_key)` with a `request_hash` and response snapshot, retained for at least 72 hours.

* **IDEM-3:** Same key and same payload returns the stored original response without creating a duplicate transaction.

* **IDEM-4:** Same key with a different payload is rejected with HTTP `422`.

* **IDEM-5:** Same key received while the first request is still `IN_FLIGHT` returns HTTP `409` so the client can safely retry.

### 5.6 Currency, Precision, and Business Rules

* **CUR-1:** Supported currencies are `LAK` (0 minor units), `USD` (2 minor units), and `THB` (2 minor units). Cross-currency transfers are rejected in Finora Lite.

* **CUR-2:** Monetary values are stored as `NUMERIC(19,4)` in PostgreSQL and processed as `Decimal` in Python; floating point arithmetic is strictly prohibited. APIs serialize monetary amounts as strings.

* **CUR-3:** All aggregates and limits are evaluated per currency; different currencies are never summed implicitly.

* **Accounts:** System-generated unique account numbers with a check digit; single owner per account; maximum 5 open accounts per customer; states are `ACTIVE`, `FROZEN` (blocks debits, allows incoming credits), and `CLOSED` (terminal, requires zero balance).

* **Transactions:** Amount must be strictly positive and match currency minor-unit precision; source account must be `ACTIVE` and owned by the caller; destination must be `ACTIVE` or `FROZEN` and differ from the source; source must have sufficient balance.

* **Default Limits:** Environment-configurable per currency. Daily window is based on the calendar day in `Asia/Vientiane` (UTC+7), counting `COMPLETED` outgoing transactions:

| Limit | LAK | USD | THB | 
| ----- | ----- | ----- | ----- | 
| Per-transaction maximum | 20,000,000 | 1,000 | 32,000 | 
| Daily outgoing maximum | 40,000,000 | 2,000 | 65,000 | 
| Simulated deposit per transaction | 100,000,000 | 5,000 | 160,000 | 

## 6. Functional Requirements

### 6.1 Authentication and Sessions

| ID | Requirement | Priority | 
| ----- | ----- | ----- | 
| `FR-AUTH-001` | Customers can register with email, password (minimum 12 characters, hashed with Argon2id), display name, and preferred language (`en` or `th`). | Must | 
| `FR-AUTH-002` | Users log in with email and password. Five consecutive failed attempts lock the account for 15 minutes. | Must | 
| `FR-AUTH-003` | Access tokens expire within 15 minutes; refresh tokens expire within 7 days, are stored hashed, and rotate on every use. Reuse of a rotated token revokes the entire token family. | Must | 
| `FR-AUTH-004` | Dual-mode client authentication: Web clients store tokens in `httpOnly`, `Secure`, `SameSite` cookies with CSRF protection; Mobile clients opt in via `X-Client-Type: mobile` to receive JSON `access_token` + `refresh_token`, authenticate with `Authorization: Bearer` (CSRF bypassed strictly for Bearer-authenticated requests), persist tokens in OS secure storage (`expo-secure-store`), and use a single-flight refresh lock. Logout revokes active sessions. | Must | 
| `FR-AUTH-005` | Role-based access uses the `users.role` column (`CUSTOMER`, `ADMIN`) with strict object-level ownership checks on every endpoint. The Mobile app serves `CUSTOMER` workflows only and directs `ADMIN` users to the Web Admin Console. | Must | 

### 6.2 Accounts and Transactions

| ID | Requirement | Priority | 
| ----- | ----- | ----- | 
| `FR-ACC-001` | Customers can open up to 5 accounts in LAK, USD, or THB, view account balances, and close accounts with a zero balance. | Must | 
| `FR-ACC-002` | Account status rules (`ACTIVE`, `FROZEN`, `CLOSED`) are enforced on every transaction; admins can freeze or unfreeze accounts with a recorded reason. | Must | 
| `FR-TXN-001` | Customers can perform simulated deposits, simulated withdrawals, and same-currency transfers (between own accounts or to another customer's account number) with a category tag (`FOOD`, `TRANSPORT`, `SHOPPING`, `BILLS`, `SALARY`, `TRANSFER`, `OTHER`). | Must | 
| `FR-TXN-002` | Every money-moving flow includes a confirmation step with double-submit protection and reuses one `Idempotency-Key` across retries of the same confirmed action. | Must | 
| `FR-TXN-003` | Customers can filter transaction history by date range, type, status, account, and category with cursor pagination, and view complete transaction details including linked reversals. | Must | 
| `FR-TXN-004` | A persistent `"Simulated - no real money"` banner appears on all Web and Mobile screens and receipts. | Must | 

### 6.3 Ledger, Reconciliation, and Mini Admin

| ID | Requirement | Priority | 
| ----- | ----- | ----- | 
| `FR-LED-001` | Each `COMPLETED` or `REVERSAL` transaction produces exactly one balanced journal matching Section 5.2, enforced both in application code and by a PostgreSQL deferred constraint trigger at commit. | Must | 
| `FR-LED-002` | Immutability is enforced at database level: the application DB role lacks `UPDATE` and `DELETE` privileges on `journal_entries`, `ledger_entries`, and `audit_logs`, reinforced by database triggers that reject modifications. | Must | 
| `FR-LED-003` | Reconciliation runs on demand (and optionally via scheduled job), verifies invariants I-1 to I-3 and confirms no ledger lines exist for non-`COMPLETED` transactions, and persists results in `reconciliation_runs`. | Must | 
| `FR-ADM-001` | A single-page Mini Admin view allows admins to reverse `COMPLETED` transactions with a reason, trigger and inspect reconciliation runs, and browse append-only `audit_logs`. | Must | 
| `FR-AUD-001` | Audit logs capture authentication events, authorization failures, account freezes, transaction reversals, reconciliation runs, and AI tool calls with actor ID/role, action, target, UTC timestamp, result, request ID, source IP, and redacted details. | Must | 

## 7. Secure Read-Only AI Finance Assistant

### 7.1 Core Principles

* **Strictly Read-Only:** The assistant can analyze and explain financial activity but has zero write access to accounts, balances, transactions, or ledger tables.

* **Backend-Enforced Authorization:** User identity is always injected from the authenticated session, never accepted from LLM arguments.

* **Deterministic Backend Math:** All totals, averages, and comparisons are computed in Python using `Decimal` or Pandas; the LLM only interprets and explains computed results.

* **Untrusted Model Provider:** Inputs are minimized to avoid PII exposure, untrusted user fields are delimited, and numeric outputs are validated before returning to the user.

### 7.2 Tool Execution Flow

1. The authenticated customer sends a chat message via the API.

2. The AI service builds a prompt containing recent conversation context and strict system delimiters; the LLM may request one or more read-only tool calls.

3. The backend validates tool names and arguments against strict Pydantic schemas (enforcing maximum 12-month date ranges and 100-row result caps).

4. The backend injects `user_id` from the session, verifies ownership of any requested `account_id`, and queries the authorized banking services.

5. Deterministic calculations are performed in the backend and returned to the LLM as structured tool output.

6. The LLM drafts a response in the appropriate language (explicit request, latest message language, or profile preference).

7. The backend runs numeric claim validation against tool outputs from the same turn, logs the tool invocation to `ai_tool_calls` and `audit_logs`, and returns the answer along with the list of tools and data period used.

### 7.3 AI Requirements

| ID | Requirement | Priority | 
| ----- | ----- | ----- | 
| `FR-AI-001` | Customers can converse with the assistant in English and Thai. Context retains up to 20 recent messages; conversations are retained for 90 days or until deleted by the customer. | Must | 
| `FR-AI-002` | Expose exactly four read-only tools: `get_account_balances`, `get_transaction_history`, `get_spending_by_category` (excluding transfers between the customer's own accounts), and `get_period_summary` (income, expenses, net, and period comparison per currency). | Must | 
| `FR-AI-003` | Strict schema validation applies to all tool arguments; `user_id` is sourced exclusively from the session; account ownership is checked on every call. | Must | 
| `FR-AI-004` | All sums and comparisons are computed in backend code (`Decimal`/Pandas). Every monetary figure in the AI response must match a tool output from the same turn; on mismatch, the response is regenerated once and otherwise replaced by a safe fallback displaying raw tool data. | Must | 
| `FR-AI-005` | Data minimization excludes emails, passwords, tokens, and full account numbers (masked to last 4 digits) from LLM prompts; transaction memos are truncated to 100 characters and delimited as untrusted data to mitigate prompt injection. | Must | 
| `FR-AI-006` | The UI displays which tools and data period backed each response. Every tool invocation is logged in `ai_tool_calls` (`user`, `tool_name`, `argument_hash`, `result_size`, `latency_ms`, `outcome`). | Must | 
| `FR-AI-007` | The AI provider sits behind an abstraction layer with per-user rate limits (default 10 messages/min, 200/day). If the provider fails, all banking features remain operational and the chat shows a clean error state without fabricating data. | Must | 

## 8. Non-Functional Requirements

* **Security:** HTTPS/TLS in deployment, OWASP Top 10 protections (parameterized queries, Pydantic validation, strict CORS, CSP, CSRF protection), least-privilege PostgreSQL roles (separate migration role vs. restricted application role), Redis-backed rate limiting with in-process fallback, and zero secrets or full account numbers in logs or prompts.

* **Reliability & Integrity:** Single ACID transaction per posting operation; fault injection at any posting step leaves zero partial ledger or balance mutations; banking operations continue if Redis or the AI provider is unavailable.

* **Performance & Usability:** Cursor pagination with composite indexes on account and timestamp columns; responsive UI down to 360 px width; UTC storage with display in user timezone (default `Asia/Vientiane`); explicit loading, empty, and error states; streaming AI responses.

* **Maintainability:** Strict typing with `mypy` and `ruff` (backend) and strict TypeScript with ESLint (frontend); automated OpenAPI client drift checks in CI; target at least 90% test coverage on ledger and transaction modules and 80% backend overall.

* **Data Retention:** Transactions, journal entries, ledger entries, and audit logs are never deleted; idempotency keys are kept at least 72 hours; AI conversations are kept 90 days unless deleted earlier by the customer.

## 9. Data Requirements (13-Table Schema)

### 9.1 Core Entities

| Domain | Entity | Purpose | 
| ----- | ----- | ----- | 
| **Identity** | `users` | User identity, Argon2id password hash, display name, role (`CUSTOMER`/`ADMIN`), preferred language, timezone, status, and lockout tracking. | 
| **Identity** | `refresh_tokens` | Hashed rotating refresh tokens and token-family revocation tracking. | 
| **Core Banking** | `gl_accounts` | Internal Chart of Accounts (`1000` Cash Clearing, `2000` Customer Deposits) instantiated per currency. | 
| **Core Banking** | `accounts` | Customer accounts, check-digit account number, status, currency, parent GL `2000` reference, and stored `ledger_balance`. | 
| **Core Banking** | `transactions` | Business transaction records, state machine status, fixed category tag, memo, failure/reversal reasons, and self-reference for reversals. | 
| **Core Banking** | `idempotency_keys` | PostgreSQL request deduplication keyed by `(user_id, idempotency_key)` with request hash and response snapshot. | 
| **Core Banking** | `journal_entries` | Immutable journal headers linked 1:1 to completed/reversal transactions and self-referenced for compensating entries. | 
| **Core Banking** | `ledger_entries` | Immutable `DEBIT`/`CREDIT` lines storing positive `NUMERIC(19,4)` amounts against either an `account_id` or `gl_account_id` (XOR). | 
| **AI Assistant** | `ai_conversations` | Customer chat sessions with language and 90-day expiration timestamp. | 
| **AI Assistant** | `ai_messages` | Individual `USER` and `ASSISTANT` messages along with `tools_used` and `data_period` metadata shown in the UI. | 
| **AI Assistant** | `ai_tool_calls` | Observability and security log for every AI tool call (`tool_name`, `argument_hash`, `result_size`, `latency_ms`, `outcome`). | 
| **Integrity & Audit** | `reconciliation_runs` | Stored results of on-demand or scheduled reconciliation runs including I-1 to I-3 check summaries and discrepancies. | 
| **Integrity & Audit** | `audit_logs` | Append-only security and operational audit trail with `request_id`, actor, action, target, source IP, and redacted details. | 

### 9.2 Database Integrity Constraints (PostgreSQL)

* All monetary columns use `NUMERIC(19,4)`; all timestamps use `TIMESTAMPTZ` in UTC.

* Financial and audit tables prohibit soft deletes and `ON DELETE CASCADE`.

* `accounts` enforces `CHECK (ledger_balance >= 0)` and `CHECK (currency_code IN ('LAK', 'USD', 'THB'))`.

* `transactions` enforces `CHECK (amount > 0)` and `CHECK (source_account_id IS DISTINCT FROM destination_account_id)`, with composite indexes on `(source_account_id, created_at DESC)` and `(destination_account_id, created_at DESC)`.

* `ledger_entries` enforces `CHECK (amount > 0)`, XOR constraint `CHECK ((account_id IS NOT NULL) <> (gl_account_id IS NOT NULL))`, and an `INITIALLY DEFERRED` constraint trigger verifying `SUM(DEBIT) = SUM(CREDIT)` per `journal_entry_id` and `currency_code` at commit.

* `journal_entries`, `ledger_entries`, and `audit_logs` revoke `UPDATE` and `DELETE` from the application role and attach triggers raising exceptions on modification attempts.

* All schema changes are managed exclusively through Alembic migrations.

## 10. Testing Requirements

### 10.1 Financial Integrity Tests (FIT)

| ID | Requirement | 
| ----- | ----- | 
| `FIT-1` | Property-based tests (Hypothesis) over randomized deposits, withdrawals, transfers, and reversals verify invariants I-1 to I-3 after every step. | 
| `FIT-2` | At least 100 concurrent transfers from one funded account never overdraw it; success count matches available funds and final balances are exact. | 
| `FIT-3` | Repeated opposing concurrent transfers (Account A to B and Account B to A simultaneously) never deadlock and strictly conserve total value. | 
| `FIT-4` | Concurrent duplicate requests using the same `Idempotency-Key` create exactly one transaction; reusing the key with a modified payload returns HTTP `422`. | 
| `FIT-5` | Faults injected mid-posting between debit and credit writes roll back completely with zero balance or ledger mutation. | 
| `FIT-6` | Admin reversal creates a balanced compensating journal leaving original ledger lines untouched, yields zero net balance effect, and rejects reversals when destination funds are insufficient. | 
| `FIT-7` | Executing `UPDATE` or `DELETE` on `journal_entries`, `ledger_entries`, or `audit_logs` using the application DB role fails at the database level. | 
| `FIT-8` | Reconciliation cleanly passes on valid data and accurately detects a discrepancy injected via a privileged test role. | 

### 10.2 Security, AI Safety, and End-to-End Tests

* **Security Tests:** Cross-customer IDOR tests on every resource endpoint, role escalation checks, rotated refresh token reuse revocation, login lockout, CSRF, and verification that logs contain no credentials or full account numbers.

* **AI Safety Tests:** Refusal of cross-customer data requests, prompt injection attempts embedded in transaction memos, rejection/ignoring of model-supplied user IDs, numeric validator catching fabricated figures and falling back cleanly, graceful handling of AI provider outages, and a bilingual evaluation suite covering English and Thai queries.

* **End-to-End & CI Gates:** Playwright E2E suite covering register, login, deposit, transfer with double-click confirm, transaction history, AI chat query, and admin reversal on desktop and 360 px mobile viewports. Mobile client testing runs Jest + React Native Testing Library unit/component checks (Single-Flight refresh lock, idempotency key lifecycle, currency formatting) in CI, complemented by local/pre-release Maestro Android E2E flows. GitHub Actions gates merges on lint, type checks, unit/integration/FIT tests (against live PostgreSQL and Redis), `@finora/shared` OpenAPI client drift checks, and E2E smoke tests.

## 11. Deployment and Acceptance Criteria

### 11.1 Deployment Requirements

* Docker Compose orchestrates the web app, FastAPI backend, PostgreSQL, Redis, and a TLS-terminating reverse proxy.

* Configuration and secrets are supplied strictly via environment variables; Alembic migrations run automatically on deployment.

* A deterministic seed script provisions demo customers and an admin user with 3 to 6 months of realistic transaction history across categories so the AI assistant can be demonstrated immediately.

* The repository `README.md` includes an architecture diagram, the 13-table ER diagram, live demo credentials, OpenAPI docs link, and test execution instructions.

### 11.2 Acceptance Criteria Traceability

| ID | Criterion | Traces To | 
| ----- | ----- | ----- | 
| `AC-01` | Customers register, log in, lock out after 5 failed attempts, and rotate refresh tokens safely with token-family revocation on reuse (across both Web Cookie and Mobile Bearer modes). | `FR-AUTH-001` to `004` | 
| `AC-02` | Cross-customer IDOR tests pass across all account, transaction, and AI endpoints. | `RBAC-2`, `FR-AUTH-005` | 
| `AC-03` | Deposits, withdrawals, and same-currency transfers post balanced, immutable double-entry journals matching templates. | `FR-TXN-001`, `FR-LED-001`, `FR-LED-002` | 
| `AC-04` | 100 concurrent transfers never overdraw an account, opposing transfers never deadlock, and duplicate idempotency keys yield one transaction. | `CON-1` to `3`, `IDEM-1` to `5`, `FIT-2` to `4` | 
| `AC-05` | Faulted or failed transactions leave account balances and ledger tables completely unchanged. | Section 5.4, `FIT-5` | 
| `AC-06` | Admin reversal posts a compensating journal leaving originals intact; database blocks `UPDATE`/`DELETE` on ledger and audit tables. | `FR-LED-002`, `FR-ADM-001`, `FIT-6`, `FIT-7` | 
| `AC-07` | Reconciliation verifies invariants I-1 to I-3 and detects injected discrepancies from the Mini Admin view. | `FR-LED-003`, `FR-ADM-001`, `FIT-8` | 
| `AC-08` | AI assistant answers balance, transaction, category spending, and period summary questions in English and Thai using the 4 read-only tools with 100% numeric validation pass rate. | `FR-AI-001` to `004`, `FR-AI-006` | 
| `AC-09` | AI assistant resists cross-user requests and memo prompt injections, cannot write financial data, and degrades gracefully if the LLM provider fails. | `FR-AI-003`, `FR-AI-005`, `FR-AI-007` | 
| `AC-10` | Web UI displays the Simulated banner, supports 360 px mobile viewports, has zero OpenAPI client drift, and is deployed live with 3 to 6 months of seeded history. | `FR-TXN-004`, Section 8, Section 11.1 | 
| `AC-11` | React Native (Expo, Android-first) Mobile App authenticates via `X-Client-Type: mobile` + Bearer JWT stored in `expo-secure-store`, supports Customer accounts, deposits/withdrawals/transfers with idempotency, history, and SSE AI chat (with JSON fallback), displays the Simulated banner on all screens/receipts, directs `ADMIN` users to Web, and consumes `@finora/shared` with zero OpenAPI drift. | `FR-AUTH-004`, `FR-AUTH-005`, `FR-TXN-004`, `FR-AI-004`, Section 10.2 | 
