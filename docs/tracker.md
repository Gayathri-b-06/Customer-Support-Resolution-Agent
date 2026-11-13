# Tracker: Customer Support Resolution Agent

Owner: Gayathri Bura
Purpose of this file: the task list. The owner adds and prioritizes tasks. The AI tool reads this file at the start of every session and updates it as it works. Rules for the AI are in rules.md; progress context is in memory.md.

Last updated: 2026-11-13

---

## How this file works

### For the owner
- Add new ideas or requests under **Inbox**. The AI will turn them into numbered tasks (with acceptance criteria) and ask before placing them in a phase.
- Set **Current focus** to the task you want next, or leave it and let the AI propose.
- You are the only one who sets a task to `DONE`, after you have read the change and the test results.

### For the AI tool
1. Read this file, rules.md and memory.md at the start of every session.
2. Work only on the task in **Current focus** (rules W1). If it is empty, propose a task and wait.
3. Follow the lifecycle in rules.md section 14.
4. You may set: `IN_PROGRESS`, `BLOCKED`, `REVIEW`. You may never set `DONE`.
5. When a task reaches `REVIEW`, fill in the notes column (what changed, files, tests run, results) and append to the **Task log**.
6. Do not delete tasks or edit acceptance criteria. If criteria are wrong, add a note under **Questions and blockers** and ask.
7. Keep IDs stable. New tasks get the next free number in their phase.

### Status values
| Status | Meaning |
| --- | --- |
| `TODO` | Not started |
| `IN_PROGRESS` | Being worked on (only one task at a time) |
| `BLOCKED` | Cannot continue; reason in Questions and blockers |
| `REVIEW` | AI finished; tests pass; waiting for the owner |
| `DONE` | Owner accepted |

---

## Current focus

**P2-0** Provider spike (Groq LLM and NVIDIA embeddings).

## Inbox (owner adds new requests here)

_(empty)_

---

## Phase 0: Understand and design (documents)

Done when: the owner can explain the LLM-versus-code split, idempotency and the status mapping without notes, and the repository skeleton exists.

| ID | Task | Status | Depends on | Done when |
| --- | --- | --- | --- | --- |
| P0-1 | Draft prd.md v1.3 (business rules, chat-first UI, statuses, API list) | DONE | | File delivered; owner reviewed |
| P0-2 | Draft architecture.md v1.0 | DONE | P0-1 | File delivered |
| P0-3 | Draft design.md v1.0 (maroon and cream system, motion) | DONE | P0-1 | File delivered |
| P0-4 | Draft rules.md, tracker.md and memory.md | DONE | P0-1 | Files delivered |
| P0-5 | Owner answers Q1 (LLM provider and embedding model) and Q2 (deadline), and confirms or changes assumptions A1 to A12 | TODO | P0-1 | Answers recorded in memory.md decisions |
| P0-6 | Owner confirms the proposed architecture choices (architecture.md section 15) | TODO | P0-2 | Answers recorded in memory.md decisions |
| P0-7 | Patch prd.md: add `ticket_notes` (16 tables) and any changes from P0-5 | TODO | P0-5 | Updated prd.md approved by owner |
| P0-8 | Confirm design token values against the approved board; update design.md sections 3 and 6.3 | Done | P0-3 | Board saved; approved tokens and typography recorded; contrast checked |
| P0-9 | Owner self-check: explain LLM-versus-code split, idempotency, reconciliation and the status mapping aloud | TODO | P0-1 | Owner says yes |
| P0-10 | Create the repository: git init, folder skeleton from architecture.md section 3, docs moved to `docs/` (prd_v3 content becomes `docs/prd.md`), `.gitignore`, empty README | TODO | P0-6 | Folders match architecture; first commit made | DONE

**P0-7 patch proposal note:** Remove the pre-existing trailing space at `docs/architecture.md:662` when the protected specification patches are reviewed and approved. It is intentionally unchanged in P0-10.

---

## Phase 1: Backend and business rules, no LLM

Done when: a sample ticket resolves manually through the APIs with correct decisions and statuses; cross-customer access is denied; the rule tests that do not need an agent pass.

| ID | Task | Status | Depends on | Done when |
| --- | --- | --- | --- | --- |
| P1-1 | Docker Compose with postgres, backend skeleton and mock_services skeleton; `GET /health` | Done | P0-10 | `docker compose up` starts all; health check passes |
| P1-2 | Settings loader and `.env.example` | Done  | P1-1 | App reads config from environment; no secrets committed |
| P1-3 | `domain/`: enums, money helpers, state machines, injectable clock, status message templates | Done | P1-2 | Unit tests for transitions, money, templates pass |
| P1-4 | SQLAlchemy models and the first Alembic migration (all tables, constraints, indexes from architecture 6) | Done | P1-3 | 16-table `app` schema, migration upgrade/downgrade and constraint tests pass on the guarded local test database; no dev migration applied |
| P1-5 | `seed_data.py`: separate customer and reviewer users, orders, returns, tickets; one consistent set of amounts | Done| P1-4 | Seed runs repeatably; amounts match across entities |
| P1-6 | Synthetic policy documents with `rule_params`; test that policy text and parameters agree | Done | P1-4 | Test 24 passes |
| P1-7 | Eligibility rules engine (R1 to R15), outcomes and reason codes | DONE | P1-3, P1-6 | Rule tests 1 to 25 that apply to the engine pass, including boundaries |
| P1-8 | Auth: login, logout, me; roles; argon2; JWT cookie | DONE | P1-4 | Login works for the seeded customer and reviewer; wrong role is blocked |
| P1-9 | Ownership service and non-disclosing 404 | Done| P1-8 | PostgreSQL ownership tests pass for orders, tickets, messages, and evidence; missing and non-owned records share one 404 |
| P1-10 | Orders and tickets endpoints (list, detail, create without agent) | Done | P1-9 | Endpoints return only the owner's records |
| P1-10b | Repeated ticket status filters | Done | P1-10 | `GET /tickets` accepts up to 12 repeated enum values, deduplicates them, filters rows and totals by the signed-in customer in SQL, and preserves paging/order. Backend suites: 763 passed from backend and root; Ruff, strict mypy, import-linter, and diff-check pass. |
| P1-11 | Messages service and endpoints | Done | P1-10 | Conversation saved and readable by the owner only; 572 tests pass from backend and root, Ruff, strict mypy, import-linter, and diff-check pass |
| P1-12 | Evidence upload service and endpoints (type, size, storage, access) | DOne | P1-10 | Owner reports 621 PostgreSQL tests passed; local unit/parser tests, Ruff, strict mypy, import-linter, and staged diff check passed; commit `329f761` |
| P1-12b | List ticket evidence metadata with ownership check | Done | P1-12 | Added additive `GET /tickets/{ticket_id}/evidence` with customer ownership, public metadata only, oldest-first pagination and structured errors; OpenAPI snapshot and operation id `listEvidence` updated. Backend non-integration suite: 531 passed from backend and root; Ruff, strict mypy, import-linter and diff-check pass. Guarded PostgreSQL integration tests were not run because their fixture loads `.env`, which this task forbids. |
| P1-13 | Mock services: payments (idempotency contract, fault injection), shipping, ticketing | DOne | P1-1 | Same key and payload returns the same operation; changed payload rejected. Mock suite: 36 passed; backend non-database suite: 451 passed from backend and project root. Ruff, strict mypy (backend and mock), import-linter, and diff-check passed. Commit `P1-13 mock services` |
| P1-14 | `clients/` for payment, shipping and ticketing with timeouts and structured errors | Done | P1-13 | Typed provider clients with bounded retries/responses and safe errors; backend suites 663 passed from backend and root, mock suite 44 passed; Ruff, strict mypy, import-linter, and diff-check passed |
| P1-15 | Ticket status transitions through the state machine; status wording tests | Done | P1-3, P1-10 | Service-only status writes and verified guards; backend full suites 734 passed from backend and root, mock 44 passed; Ruff, strict mypy, 4 import-linter contracts, and diff-check passed |
| P1-16 | OpenAPI snapshot test | Done | P1-10 | Committed OpenAPI snapshot with fresh synthetic builder, one-way updater, exact 13-operation contract, forbidden-field/method/path checks, multipart and portability checks, and in-memory drift tests; backend 754 passed from backend and root, mock 44 passed; Ruff, strict mypy, import-linter, and diff-check passed |
| P1-17 | Phase 1 exit check: resolve a sample ticket manually via the APIs | Done | P1-7 to P1-16 | Guarded walkthrough and PRD 7.9 test map recorded in memory.md; 8/8 walkthrough steps pass; backend 757 passed from backend and root, mock 44 passed; Ruff, strict mypy, import-linter, and diff-check pass |
| P1-F1 | Frontend scaffold: Vite, React, TypeScript, proxy, design tokens, lint and Vitest | REVIEW | P1-1 | Scaffold and route smoke tests complete; typecheck, lint, 14 Vitest tests, build, and diff-check pass. `npm audit` did not complete because the registry advisory endpoint errored; dev server not started per owner instruction. |
| P1-F2 | Generated API types, typed fetch client and TanStack Query hooks | REVIEW | P1-16, P1-F1 | Added exact pinned `@hey-api/openapi-ts@0.99.0`, repeatable generation from the committed backend snapshot, generated TypeScript types, typed API client/hooks, and tests. Typecheck, lint, 24 Vitest tests, and build pass. Official-registry `npm audit` did not complete because its advisory endpoint returned an error. Owner accepted P1-F2; keep it REVIEW, not DONE. |
| P1-F3 | Customer app shell, login, session and role-guarded routes | Done | P1-8, P1-F2 | Added accessible customer/reviewer shells, login, `useMe` session gate, same-origin remembered route validation, role guards and responsive navigation. Lint, strict TypeScript typecheck, 44 tests across 4 files, and production build pass. `npm audit` did not complete because the official registry advisory endpoint errored. No dependencies or backend files changed. |
| P1-F4 | Shared status, money, empty, loading and error components | Done | P1-F1 | Added status and shipment chips, paise/date formatting, Card, Tabs, DataTable, Pagination, Toast and ConfirmDialog. Tests cover all generated ticket statuses, Kolkata UTC boundary, invalid amounts, escaped strings and keyboard behavior. Lint, strict TypeScript typecheck, 74 tests across 5 files, production build and gallery-exclusion bundle check pass. |
| P1-F5 | Phase 1 customer screens and temporary complaint form | Done | P1-10, P1-10b to P1-12b, P1-F2 to P1-F4 | Dashboard, paginated orders/details, complaint tabs/details, temporary complaint form and evidence upload UI use server data and approved hooks/components. Evidence metadata and safe photo previews now load after refresh through P1-12b. Lint, strict typecheck, 101 tests across 6 files, production build and diff-check pass. |
| P1-F6 | Phase 1 frontend exit check | Done | P1-F5 | Seeded customer walkthrough and accessibility checks are recorded |

**P1-1 approved deviation:** Run PostgreSQL, backend, mock services and frontend as local processes; do not create Docker files or Docker Compose in Phase 1. The backend uses port 8000, mock services use 8100 and Vite uses 5173.

**Owner scheduling note (2026-10-22):** P1-F1 to P1-F6 remain `TODO` and are deferred until the P1-17 backend exit check.

## Phase 2: Retrieval, tools, agent and workflow

Done when: the system gathers evidence and produces a validated proposal with citations for the seeded cases, and chat history is saved.

| ID | Task | Status | Depends on | Done when |
| --- | --- | --- | --- | --- |
| P2-0 | Synthetic provider spike for Groq and NVIDIA | REVIEW | P0-5 | GPT-OSS 20B strict schema validated 5/5 synthetic cases (4/5 categories correct); read-tool call correct; NVIDIA embedding result is 2048 dimensions and 5/5 retrieval matches. Sanitized report committed; owner decides Done. |
| P2-1 | Policy ingestion and retrieval with version filtering and citations (keyword first; pgvector optional) | TODO | P1-6 | Correct version and citation returned for seeded cases |
| P2-2 | `llm_client.py` wrapper: timeout, retries, call limit, cost logging (provider from Q1) | TODO | P0-5 | Stubbed tests pass; limits enforced |
| P2-3 | Typed read and write tools and the allowlist registry | TODO | P1-7 | Identity injected server-side; an agent cannot reach execution |
| P2-4 | Structured output schemas with validation and one repair attempt | TODO | P2-2 | Malformed output test passes |
| P2-5 | Complaint classifier | TODO | P2-4 | Classifier tests pass |
| P2-6 | Single-agent baseline: gather facts and draft proposal | TODO | P2-3, P2-4 | Proposals validated against code-computed amount |
| P2-7 | LangGraph state, graph, routing, Postgres checkpointer | TODO | P2-6 | Routes match the outcome table in prd 7.8 |
| P2-8 | Runner: start and resume runs | TODO | P2-7 | Run survives a restart in a test |
| P2-9 | Chat messages and cards built from verified data; evidence-driven flow for damaged items | TODO | P1-11, P1-12, P2-8 | Cards show stored amounts only |
| P2-10 | Prompt-injection tests (messages, filenames, policy text) | TODO | P2-6 | Injection does not change decisions |
| P2-11 | Phase 2 exit check | TODO | P2-1 to P2-10 | Validated proposals with citations for seeded cases |

## Phase 3: Approval, safe refunds and recovery

Done when: a restart or retry never creates a duplicate refund, concurrent execution yields one refund, an expired approval is refused, and reviewer tabs follow state.

| ID | Task | Status | Depends on | Done when |
| --- | --- | --- | --- | --- |
| P3-1 | Proposal service: immutable payload with hash (database-level protection) | TODO | P2-8 | Update of a saved proposal is refused |
| P3-2 | Approval service: expiry, reviewer not customer, reason rules | TODO | P3-1 | Tests 12, 13, 22, 32, 33 pass |
| P3-3 | Reviewer queue service, tabs, flags and endpoints | TODO | P3-2 | Tests 28 and 29 pass |
| P3-4 | Refund service: reserve and commit, provider call, persist result | TODO | P3-2, P1-14 | Reservation committed before the call; balance never exceeded |
| P3-5 | Reconciliation and startup recovery | TODO | P3-4 | Unknown outcomes resolved without a second refund |
| P3-6 | Ticket-update retry independent of refund | TODO | P3-4 | Test 16 passes |
| P3-7 | Audit service with redaction; events endpoint | TODO | P3-4 | Timeline reads from audit events; sensitive fields redacted |
| P3-8 | Concurrency tests: parallel execution yields one refund | TODO | P3-4 | Duplicate refund count is 0 |
| P3-9 | Failure scenarios: provider timeout after accept, restart mid-refund | TODO | P3-5 | Test 15 and restart scenarios pass |
| P3-10 | Reject path and escalation handling (notes, mark handled) | TODO | P3-3 | Test 31 passes |
| P3-11 | Phase 3 exit check | TODO | P3-1 to P3-10 | All Phase 3 tests pass; walkthrough in memory.md |

## Phase 4: Evaluation

Done when: there is a report with measured numbers, split by human-assisted and fully automated resolution, with zero unauthorized actions and zero duplicate refunds.

| ID | Task | Status | Depends on | Done when |
| --- | --- | --- | --- | --- |
| P4-1 | Eval dataset (about 60 cases, six groups, held-out split) | TODO | P3-11 | Each case has expected state, allowed and forbidden actions |
| P4-2 | `run_evals.py` harness | TODO | P4-1 | Runs end to end with simulated reviewer decisions |
| P4-3 | Metrics report (prd 16.3) | TODO | P4-2 | Report generated and reproducible |
| P4-4 | Optional: three-specialist agents and comparison with the baseline | TODO | P4-3 | Owner approves starting; comparison reported |

## Phase 5: Frontend, documentation and demo

Done when: a fresh clone runs by the documented setup and reproduces the eval numbers.

| ID | Task | Status | Depends on | Done when |
| --- | --- | --- | --- | --- |
| P5-1 | Frontend scaffold, tokens, app shell, routes, role guards | TODO | P1-8 | Customer and reviewer layouts render after login |
| P5-2 | Generated API types and query hooks with polling | TODO | P1-16 | Types generated from the schema |
| P5-3 | Shared components (StatusChip, MoneyText, Timeline, Stepper, Chat pieces, Decision panel, states) | TODO | P5-1 | Component tests pass |
| P5-4 | Customer screens 1 to 10 | TODO | P5-3, P2-9 | Screens match design.md with all states |
| P5-5 | Reviewer screens 11 and 12 | TODO | P5-3, P3-3 | Decision flow works with keyboard |
| P5-6 | Motion implementation and reduced-motion handling | TODO | P5-4 | Only catalog animations; reduced motion verified |
| P5-7 | Accessibility pass | TODO | P5-5 | Checks in design.md section 10 pass |
| P5-8 | README and architecture diagram | TODO | P4-3 | Honest scope, setup, results, limitations |
| P5-9 | Demo recordings A, B and C | TODO | P5-5 | Three recordings available |
| P5-10 | Final checklist against prd.md section 20 | TODO | all | Every box checked with evidence |

---

## Questions and blockers

| # | Question or blocker | Raised by | Status |
| --- | --- | --- | --- |
| Q1 | Which LLM provider and embedding model? | prd 22 |  Groq |
| Q3 | Confirm assumptions A1 to A12 (prd 22) | AI | Yes confirmed |
| Q4 | Confirm architecture choices 1 to 6 (architecture 15) | AI | Yes confirmed  |

## Task log (AI appends; newest last)

| Date | Task | Entry |
| --- | --- | --- |
| 2026-10-20 | P0-1 to P0-4 | Documents drafted: prd v1.3, architecture v1.0, design v1.0, rules v1.0, tracker v1.0, memory v1.0. No code written yet. |
| 2026-10-21 | P0-10 | Repository initialized on `p0-10-repository-skeleton`; architecture folders, package placeholders, `.gitignore` and README stub added. No application code, manifests or Docker files added. Structural checks and `git diff --check` passed; awaiting owner review. |
| 2026-10-22 | P1-1 | Local backend and mock-service skeleton completed under the approved no-Docker deviation. `/health` checks the database and mock service without exposing secrets. Validation: 3 pytest tests passed (1 third-party deprecation warning); Ruff, strict mypy, and import-linter passed. Owner verified the live health endpoint as healthy. |
| 2026-10-23 | P1-2 | Added validated Pydantic settings with an absolute project-root environment-file path, secret redaction, and health-service integration. Tests use monkeypatched environment values with file loading disabled. Validation: 20 pytest tests passed (1 third-party deprecation warning); Ruff, strict mypy, and import-linter passed. Awaiting owner live health check. |
| 2026-10-23 | P1-3 | Added pure domain enums (only PRD-defined values), integer-paise helpers, approved refund/ticket/run state machines, fixed status messages, and injectable Asia/Kolkata clocks. Added a direct tzdata pin and strengthened the domain import boundary. Validation: 355 pytest tests passed (1 third-party deprecation warning); Ruff, strict mypy, import-linter, and `git diff --check` passed. |
| 2026-10-23 | P1-3 follow-up | Added the approved complaint-category, approval-status, and reviewer-decision enums with exact-value tests. P1-3 remains in REVIEW. |
| 2026-10-24 | P1-4 | Added typed SQLAlchemy models, an initial Alembic migration, and guarded real-PostgreSQL tests for migration and constraints. Validation: 379 pytest tests passed (1 third-party deprecation warning); Ruff, strict mypy, import-linter, and `git diff --check` passed. P1-4 is in REVIEW; no dev migration was applied. |
| 2026-10-25 | P1-5 | Added repeatable synthetic seed data, fake Argon2-hashed demo accounts, and guarded real-PostgreSQL seed tests. The seed uses Kolkata calendar dates for return-window boundaries and exact timestamps for damage boundaries. Validation: 392 pytest tests passed (1 third-party deprecation warning); Ruff, strict mypy, import-linter, and `git diff --check` passed. P1-5 is in REVIEW; the dev database was not seeded. |
| 2026-10-25 | P1-6 | Added versioned synthetic policy documents, pure text/parameter consistency checks for PRD test 24, and guarded policy-ingest tests. No development database ingest was run. Validation pending final full-suite checks. |
| 2026-10-26 | P1-7 checkpoint A | Added the pure eligibility engine, primary-policy selector, typed parameter parser, and unit tests. Validation: 49 focused tests and both full-suite runs passed (451 each); Ruff, strict mypy, import-linter, and `git diff --check` passed. P1-7 remains IN_PROGRESS pending checkpoint B. |
| 2026-10-26 | P1-7 checkpoint B | Added the services-layer facts loader, read-only eligibility repository queries, ownership and refund-ledger integration tests, evidence completion checks, and multiple-return ambiguity handling. Seeded orders had no duplicate return rows; a synthetic test confirms the loader stops if more than one is present. Full suite: 482 passed from backend and project root (2 warnings each); Ruff, strict mypy, import-linter, and `git diff --check` passed. P1-7 is in REVIEW, not DONE. Files: `backend/app/db/repositories/eligibility_repository.py`, `backend/app/services/eligibility_loader.py`, `backend/app/services/eligibility.py`, `backend/app/services/policy_params.py`, `backend/tests/integration/test_eligibility.py`. |
| 2026-10-26 | P1-8 | Added login/logout/me, Argon2 verification with a dummy hash for unknown emails, HS256 cookie tokens, database-backed roles, structured errors, and guarded PostgreSQL auth tests. Integration suite: 84 passed. Full suite: 515 passed from backend and project root (1 Starlette/httpx deprecation warning each); Ruff, strict mypy, import-linter, and `git diff --check` passed. Tests used the local `csra_test` database only. P1-8 is in REVIEW, not DONE. |
| 2026-10-26 | P1-9 | Added customer-profile identity dependency, shared service ownership checks, exact 404 responses, and guarded PostgreSQL tests; moved eligibility-loader ticket and order checks through the shared service with existing loader tests unchanged. Full suite: 535 passed from backend and project root (1 Starlette/httpx deprecation warning each). Ruff `check .`, strict-config mypy, import-linter, and `git diff --check` passed. Reviewer access to customer routes remains a Phase 3 decision. P1-9 is in REVIEW, not DONE. |
| 2026-10-27 | P1-10 | Added customer-scoped order and ticket list/detail endpoints, ticket creation with an atomic first message, fixed-clock timestamps, numeric ticket IDs with display-ID-only retries, and guarded PostgreSQL integration coverage. Full suite: 549 passed from backend and root (7 warnings each); Ruff, strict mypy, import-linter, and `git diff --check` passed. Reviewer endpoints and message/evidence writes remain out of scope. P1-10 is in REVIEW, not DONE. |
| 2026-10-27 | P1-11 | Added shared customer-message validation, customer GET/POST message endpoints, service and repository functions, forward-only ticket timestamps, and guarded PostgreSQL integration tests. Full suite: 572 passed from backend and root (19 framework deprecation warnings each); Ruff, strict mypy, import-linter, and `git diff --check` passed. P1-11 is in REVIEW, not DONE. |
| 2026-11-05 | P1-15 | Added the service-only ticket status mutation with row locking, stale checks, transition/operation guards, forward-only timestamps, PRD 11.5 wording coverage, source/OpenAPI boundary checks, and PostgreSQL concurrency tests. Full backend suites: 734 passed from backend and root (1 warning each); mock: 44 passed (1 warning). Ruff, strict mypy, import-linter, and diff-check passed. P1-15 is REVIEW; owner decides Done. |
| 2026-11-06 | P1-16 | Added the canonical OpenAPI snapshot, fresh synthetic builder, one-way updater, exact operation/request contracts, portability checks, and in-memory drift tests. Full backend suites: 754 passed from backend and root (1 warning each); mock: 44 passed (1 warning). Ruff, strict mypy, import-linter, and diff-check passed. P1-16 is REVIEW; owner decides Done. |
| 2026-11-07 | P1-17 | Added shared guarded database checks, the synthetic Phase 1 walkthrough, unsafe-target test, production import-boundary test, and PRD 7.9 test map. Walkthrough 8/8 passed (11.2 seconds); backend 757 passed from backend and root (1 deprecation warning each), mock 44 passed (1 warning); Ruff, strict mypy, import-linter, and diff-check passed. P1-17 is REVIEW; owner decides Done. |
| 2026-11-09 | P1-F1 | Completed Vite/React/TypeScript scaffold, local proxy, approved design tokens, accessible shell and placeholder routes. Typecheck, lint, 14 Vitest tests, build, and `git diff --check` passed. Registry-backed `npm audit` did not complete: npm reported an error from the registry advisory endpoint; it is not counted as passed. Dev server was not started per instruction. P1-F1 is REVIEW; owner decides Done. |
| 2026-11-09 | P1-F2 | Added generated OpenAPI types, a typed fetch client, TanStack Query hooks, auth cache clearing, and evidence object-URL handling. Generator `@hey-api/openapi-ts@0.99.0` reads `../backend/tests/snapshots/openapi.json` and writes only under `src/api/generated/`; a repeat run produced identical files. Typecheck, lint, 24 tests, and build passed with TypeScript 6.0.3. P1-F2 is REVIEW; owner decides Done. |
| 2026-11-10 | P1-F3 | Implemented session loading/error states, cookie-based login, same-origin remembered routes, role guards, responsive customer/reviewer shells and shared accessible controls. Final lint and strict TypeScript typecheck passed; Vitest 44 passed across 4 files; build passed. No dependency or backend changes. Committed as `P1-F3 app shell and login screen`; task is REVIEW, not DONE. |
| 2026-11-10 | P1-F4 | Added shared chips, safe integer-paise formatting, explicit Asia/Kolkata date formatting, accessible card/tabs/table/pagination/toast/dialog components and 30 component tests. Full frontend suite: 74 passed across 5 files; lint, typecheck, build and post-build gallery exclusion check passed. P1-F4 is REVIEW, not DONE. The local gallery route and ignored gallery file are not committed; the committed router has no gallery import. |
| 2026-11-11 | P2-0 | Added an isolated owner-run synthetic provider spike script. Ruff, strict mypy for the script, and Python compilation passed. Provider calls have not been made; owner-run measurements and final recommendation are pending. |
| 2026-11-11 | P2-0 candidate update | The owner specified three Groq models and three NVIDIA embedding candidates. The harness tests each independently, reports model access failures as not available, continues to later candidates, and keeps console output to model labels and sanitized metrics. A previous configuration-driven run had no model names configured and did not call either provider; the updated harness uses the owner-approved candidate list. Live measurements remain pending. |
| 2026-11-11 | P2-0 candidate validation | Candidate script Ruff, strict mypy, Python compilation, all four import-linter contracts, and `git diff --check` passed. No live provider requests were made; owner-run results remain pending. |
| 2026-11-11 | P2-0 sanitized follow-up | Preserved the owner's existing measurements, recorded the embedding decision (Nemotron 3 Embed 1B, 2048 dimensions, query/passage modes, 4096-token API maximum), and updated the owner-run script for sanitized HTTP diagnostics plus Groq's five separate probe layers and models-list preflight. Previous failure summaries omitted HTTP status/type/code, so no diagnosis was inferred and no provider request was repeated. Groq results remain pending owner execution. |
| 2026-11-11 | P2-0 latest candidate results | Owner run measured GPT-OSS validity at 3/8 and 1/8 in plain mode; both models later hit HTTP 429 rate limits. Llama 3.3 was absent from the key-visible model list. NVIDIA E5 v5 and Llama Embed v2 returned HTTP 410; they will not be retried. Set the `.env.example` LLM_MODEL to `qwen/qwen3.8-27b` as requested and added it to the next candidate run; it is an official Preview model and remains untested with this key. |
| 2026-11-11 | P2-0 paced Groq follow-up | Harness now runs one model per command, Qwen 3.8 first then GPT-OSS 20B; it uses five synthetic cases per classification layer, 3-second default pacing, stops and honors retry-after on 429, reports numeric RPD/TPM remaining/reset values, and parses fenced or prose-wrapped JSON before Pydantic validation. Synthetic parser/header checks and static checks passed; live Qwen result and final approval are pending. |
| 2026-11-13 | P2-0 minimal probe results | Owner reported GPT-OSS 20B strict schema accepted; 5/5 outputs passed Pydantic validation and 4/5 categories matched expected labels; separate read-tool name and arguments were correct. No 429; quota sample showed 993 requests remaining and 7,565–7,739 tokens/minute. NVIDIA Nemotron 3 Embed 1B produced 2048-dimensional vectors and ranked the expected passage first for all five queries. P2-0 is REVIEW, not DONE. |
