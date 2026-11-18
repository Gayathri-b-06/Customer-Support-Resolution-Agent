# Tracker: Customer Support Resolution Agent

Owner: Gayathri Bura
Purpose of this file: the task list. The owner adds and prioritizes tasks. The AI tool reads this file at the start of every session and updates it as it works. Rules for the AI are in rules.md; progress context is in memory.md.

Last updated: 2026-11-16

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

| Status        | Meaning                                           |
| ------------- | ------------------------------------------------- |
| `TODO`        | Not started                                       |
| `IN_PROGRESS` | Being worked on (only one task at a time)         |
| `BLOCKED`     | Cannot continue; reason in Questions and blockers |
| `REVIEW`      | AI finished; tests pass; waiting for the owner    |
| `DONE`        | Owner accepted                                    |

---

## Current focus

**P2-11** Phase 2 exit check (TODO; not started, awaiting owner go-ahead).

## Inbox (owner adds new requests here)

_(empty)_

---

## Phase 0: Understand and design (documents)

Done when: the owner can explain the LLM-versus-code split, idempotency and the status mapping without notes, and the repository skeleton exists.

| ID   | Task                                                                     | Status | Depends on | Done when                                                              |
| ---- | ------------------------------------------------------------------------ | ------ | ---------- | ---------------------------------------------------------------------- |
| P0-1 | Draft prd.md v1.3 (business rules, chat-first UI, statuses, API list)    | DONE   |            | File delivered; owner reviewed                                         |
| P0-2 | Draft architecture.md v1.0                                               | DONE   | P0-1       | File delivered                                                         |
| P0-3 | Draft design.md v1.0 (maroon and cream system, motion)                   | DONE   | P0-1       | File delivered                                                         |
| P0-4 | Draft rules.md, tracker.md and memory.md                                 | DONE   | P0-1       | Files delivered                                                        |
| P0-5 | Owner answers Q1 (LLM provider and embedding model) and Q2 (deadline),<br>and confirms or changes assumptions A1 to A12 | TODO   | P0-1       | Answers recorded in memory.md decisions                                |
| P0-6 | Owner confirms the proposed architecture choices (architecture.md<br>section 15) | TODO   | P0-2       | Answers recorded in memory.md decisions                                |
| P0-7 | Patch prd.md: add `ticket_notes` (16 tables) and any changes from P0-5   | TODO   | P0-5       | Updated prd.md approved by owner                                       |
| P0-8 | Confirm design token values against the approved board; update design.md<br>sections 3 and 6.3 | Done   | P0-3       | Board saved; approved tokens and typography recorded; contrast checked |
| P0-9 | Owner self-check: explain LLM-versus-code split, idempotency,<br>reconciliation and the status mapping aloud | TODO   | P0-1       | Owner says yes                                                         |
| P0-10 | Create the repository: git init, folder skeleton from architecture.md section 3, docs moved to `docs/` (prd_v3 content becomes `docs/prd.md`), `.gitignore`, empty README | TODO | P0-6 | Folders match architecture; first commit made | DONE

**P0-7 patch proposal note:** Remove the pre-existing trailing space at `docs/architecture.md:662` when the protected specification patches are reviewed and approved. It is intentionally unchanged in P0-10.

---

## Phase 1: Backend and business rules, no LLM

Done when: a sample ticket resolves manually through the APIs with correct decisions and statuses; cross-customer access is denied; the rule tests that do not need an agent pass.

| ID     | Task                                                                     | Status | Depends on                              | Done when                                                                |
| ------ | ------------------------------------------------------------------------ | ------ | --------------------------------------- | ------------------------------------------------------------------------ |
| P1-1   | Docker Compose with postgres, backend skeleton and mock_services<br>skeleton; `GET /health` | Done   | P0-10                                   | `docker compose up` starts all; health check passes                      |
| P1-2   | Settings loader and `.env.example`                                       | Done   | P1-1                                    | App reads config from environment; no secrets committed                  |
| P1-3   | `domain/`: enums, money helpers, state machines, injectable clock,<br>status message templates | Done   | P1-2                                    | Unit tests for transitions, money, templates pass                        |
| P1-4   | SQLAlchemy models and the first Alembic migration (all tables,<br>constraints, indexes from architecture 6) | Done   | P1-3                                    | 16-table `app` schema, migration upgrade/downgrade and constraint tests<br>pass on the guarded local test database; no dev migration applied |
| P1-5   | `seed_data.py`: separate customer and reviewer users, orders, returns,<br>tickets; one consistent set of amounts | Done   | P1-4                                    | Seed runs repeatably; amounts match across entities                      |
| P1-6   | Synthetic policy documents with `rule_params`; test that policy text and<br>parameters agree | Done   | P1-4                                    | Test 24 passes                                                           |
| P1-7   | Eligibility rules engine (R1 to R15), outcomes and reason codes          | DONE   | P1-3, P1-6                              | Rule tests 1 to 25 that apply to the engine pass, including boundaries   |
| P1-8   | Auth: login, logout, me; roles; argon2; JWT cookie                       | DONE   | P1-4                                    | Login works for the seeded customer and reviewer; wrong role is blocked  |
| P1-9   | Ownership service and non-disclosing 404                                 | Done   | P1-8                                    | PostgreSQL ownership tests pass for orders, tickets, messages, and<br>evidence; missing and non-owned records share one 404 |
| P1-10  | Orders and tickets endpoints (list, detail, create without agent)        | Done   | P1-9                                    | Endpoints return only the owner's records                                |
| P1-10b | Repeated ticket status filters                                           | Done   | P1-10                                   | `GET /tickets` accepts up to 12 repeated enum values, deduplicates them,<br>filters rows and totals by the signed-in customer in SQL, and preserves<br>paging/order. Backend suites: 763 passed from backend and root; Ruff,<br>strict mypy, import-linter, and diff-check pass. |
| P1-11  | Messages service and endpoints                                           | Done   | P1-10                                   | Conversation saved and readable by the owner only; 572 tests pass from<br>backend and root, Ruff, strict mypy, import-linter, and diff-check pass |
| P1-12  | Evidence upload service and endpoints (type, size, storage, access)      | DOne   | P1-10                                   | Owner reports 621 PostgreSQL tests passed; local unit/parser tests,<br>Ruff, strict mypy, import-linter, and staged diff check passed; commit<br>`329f761` |
| P1-12b | List ticket evidence metadata with ownership check                       | Done   | P1-12                                   | Added additive `GET /tickets/{ticket_id}/evidence` with customer<br>ownership, public metadata only, oldest-first pagination and structured<br>errors; OpenAPI snapshot and operation id `listEvidence` updated.<br>Backend non-integration suite: 531 passed from backend and root; Ruff,<br>strict mypy, import-linter and diff-check pass. Guarded PostgreSQL<br>integration tests were not run because their fixture loads `.env`, which<br>this task forbids. |
| P1-13  | Mock services: payments (idempotency contract, fault injection),<br>shipping, ticketing | DOne   | P1-1                                    | Same key and payload returns the same operation; changed payload<br>rejected. Mock suite: 36 passed; backend non-database suite: 451 passed<br>from backend and project root. Ruff, strict mypy (backend and mock),<br>import-linter, and diff-check passed. Commit `P1-13 mock services` |
| P1-14  | `clients/` for payment, shipping and ticketing with timeouts and<br>structured errors | Done   | P1-13                                   | Typed provider clients with bounded retries/responses and safe errors;<br>backend suites 663 passed from backend and root, mock suite 44 passed;<br>Ruff, strict mypy, import-linter, and diff-check passed |
| P1-15  | Ticket status transitions through the state machine; status wording<br>tests | Done   | P1-3, P1-10                             | Service-only status writes and verified guards; backend full suites 734<br>passed from backend and root, mock 44 passed; Ruff, strict mypy, 4<br>import-linter contracts, and diff-check passed |
| P1-16  | OpenAPI snapshot test                                                    | Done   | P1-10                                   | Committed OpenAPI snapshot with fresh synthetic builder, one-way<br>updater, exact 13-operation contract, forbidden-field/method/path<br>checks, multipart and portability checks, and in-memory drift tests;<br>backend 754 passed from backend and root, mock 44 passed; Ruff, strict<br>mypy, import-linter, and diff-check passed |
| P1-17  | Phase 1 exit check: resolve a sample ticket manually via the APIs        | Done   | P1-7 to P1-16                           | Guarded walkthrough and PRD 7.9 test map recorded in memory.md; 8/8<br>walkthrough steps pass; backend 757 passed from backend and root, mock<br>44 passed; Ruff, strict mypy, import-linter, and diff-check pass |
| P1-F1  | Frontend scaffold: Vite, React, TypeScript, proxy, design tokens, lint<br>and Vitest | REVIEW | P1-1                                    | Scaffold and route smoke tests complete; typecheck, lint, 14 Vitest<br>tests, build, and diff-check pass. `npm audit` did not complete because<br>the registry advisory endpoint errored; dev server not started per owner<br>instruction. |
| P1-F2  | Generated API types, typed fetch client and TanStack Query hooks         | REVIEW | P1-16, P1-F1                            | Added exact pinned `@hey-api/openapi-ts@0.99.0`, repeatable generation<br>from the committed backend snapshot, generated TypeScript types, typed<br>API client/hooks, and tests. Typecheck, lint, 24 Vitest tests, and build<br>pass. Official-registry `npm audit` did not complete because its<br>advisory endpoint returned an error. Owner accepted P1-F2; keep it<br>REVIEW, not DONE. |
| P1-F3  | Customer app shell, login, session and role-guarded routes               | Done   | P1-8, P1-F2                             | Added accessible customer/reviewer shells, login, `useMe` session gate,<br>same-origin remembered route validation, role guards and responsive<br>navigation. Lint, strict TypeScript typecheck, 44 tests across 4 files,<br>and production build pass. `npm audit` did not complete because the<br>official registry advisory endpoint errored. No dependencies or backend<br>files changed. |
| P1-F4  | Shared status, money, empty, loading and error components                | Done   | P1-F1                                   | Added status and shipment chips, paise/date formatting, Card, Tabs,<br>DataTable, Pagination, Toast and ConfirmDialog. Tests cover all<br>generated ticket statuses, Kolkata UTC boundary, invalid amounts,<br>escaped strings and keyboard behavior. Lint, strict TypeScript<br>typecheck, 74 tests across 5 files, production build and<br>gallery-exclusion bundle check pass. |
| P1-F5  | Phase 1 customer screens and temporary complaint form                    | Done   | P1-10, P1-10b to P1-12b, P1-F2 to P1-F4 | Dashboard, paginated orders/details, complaint tabs/details, temporary<br>complaint form and evidence upload UI use server data and approved<br>hooks/components. Evidence metadata and safe photo previews now load<br>after refresh through P1-12b. Lint, strict typecheck, 101 tests across 6<br>files, production build and diff-check pass. |
| P1-F6  | Phase 1 frontend exit check                                              | Done   | P1-F5                                   | Seeded customer walkthrough and accessibility checks are recorded        |

**P1-1 approved deviation:** Run PostgreSQL, backend, mock services and frontend as local processes; do not create Docker files or Docker Compose in Phase 1. The backend uses port 8000, mock services use 8100 and Vite uses 5173.

**Owner scheduling note (2026-10-22):** P1-F1 to P1-F6 remain `TODO` and are deferred until the P1-17 backend exit check.

## Phase 2: Retrieval, tools, agent and workflow

Done when: the system gathers evidence and produces a validated proposal with citations for the seeded cases, and chat history is saved.

| ID    | Task                                                                   | Status | Depends on         | Done when                                                               |
| ----- | ---------------------------------------------------------------------- | ------ | ------------------ | ----------------------------------------------------------------------- |
| P2-0  | Synthetic provider spike for Groq and NVIDIA                           | REVIEW | P0-5               | GPT-OSS 20B strict schema validated 5/5 synthetic cases (4/5 categories<br>correct); read-tool call correct; NVIDIA embedding result is 2048<br>dimensions and 5/5 retrieval matches. Sanitized report committed; owner<br>decides Done. |
| P2-12 | Phase 2 migration: policy_chunks vector(2048) and keyword-search<br>columns | Done | P2-0, P1-4 | Added nullable `vector(2048)`, stored generated `tsvector`, and GIN<br>index in a new Alembic revision; enables pgvector if needed and keeps<br>the extension on downgrade. Backfill and 2048-value round-trip tests pass.<br>Full backend: 769 passed; Ruff, strict mypy, and diff-check passed. |
| P2-1  | Policy ingestion and retrieval with version filtering and citations<br>(keyword first; pgvector optional) | Done| P1-6 | Added repeat-safe chunk ingestion and version/category-scoped keyword +<br>vector retrieval with RRF citations. Damaged-item retrieval includes<br>`exceptions-human-review`. Full backend: 783 passed, 4 warnings; Ruff,<br>strict mypy, import-linter, and diff-check passed. Stubbed HTTP only; no<br>live ingestion or dev database. |
| P2-2  | `llm_client.py` wrapper: timeout, retries, call limit, token usage<br>logging (provider from Q1) | Done| P0-5 | Groq `openai/gpt-oss-20b`; strict Pydantic output and separate typed tool calls. Settings: 8 calls/run, 2,000 output tokens, 8,000 tokens/minute, 2 retries by default, 30-second Retry-After cap. Full backend: 811 passed, 4 warnings; Ruff, strict mypy, all 4 import-linter contracts, and diff-check passed. No live API calls. |
| P2-3  | Typed read and write tools and the allowlist registry                  | REVIEW | P1-7 | Added seven strict read tools, text-only agent message posting, frozen verified run context and per-agent allowlists. `get_payment_status` returns typed unavailable until a verified source exists; `update_ticket`, proposal creation and refund execution are absent. Full backend: 834 passed, 4 warnings; Ruff, strict mypy, all 4 import-linter contracts and diff-check passed. |
| P2-4  | Structured output schemas with validation and one repair attempt       | Done | P2-2 | Added strict classification, evidence-summary and draft-proposal schemas; proposal has no amount. One sanitized schema repair counts against the same run budget. Full backend: 843 passed, 4 warnings; Ruff, strict mypy and all four import contracts passed. |
| P2-5  | Complaint classifier                                                   | Done | P2-4 | Added advisory classifier with versioned prompt, user-only delimited customer text, and additive `mixed_issue` field. Mismatch handling remains workflow-owned. Full backend: 852 passed, 4 warnings; Ruff, strict mypy, all four import contracts passed. |
| P2-6  | Single-agent baseline: gather facts and draft proposal                 | Done | P2-3, P2-4         | Read-only evidence gathering; eligibility and amount come from code; references validated. Full backend: 869 passed, 4 warnings; Ruff, strict mypy and all four import-linter contracts passed. |
| P2-7  | LangGraph state, graph, routing, Postgres checkpointer                 | Done | P2-6 | Typed state and PRD 7.8 routing; classifier mismatch stays audit-only; order-status ends after rules; run context is protected; step-limit exhaustion returns a typed stop; interrupts are side-effect-free; Phase 3 proposal/approval stubs write nothing. Guarded PostgreSQL tests prove saver tables are isolated under `langgraph` and a run resumes after saver recreation. Full backend: 885 passed, 3 SQLAlchemy deprecation warnings; Ruff, strict mypy, all 4 import-linter contracts, and diff-check passed. |
| P2-8  | Runner: start and resume runs                                          | Done| P2-7 | Added injected-executor runner, owner-scoped run polling, optional run fields, request-time bound, same-thread resume, and claimed startup recovery. Phase 3 stub waits for approval without changing ticket from investigating. Guarded PostgreSQL restart/concurrency tests. Full backend 895 passed (3 existing warnings); Ruff, strict mypy, all 4 import contracts passed. Frontend typecheck passed; docs remain separate. |
| P2-9  | Chat messages and cards built from verified data; evidence-driven flow<br>for damaged items | Done| P1-11, P1-12, P2-8 | Cards show stored amounts only                                          |
| P2-10 | Prompt-injection tests (messages, filenames, policy text)              | REVIEW | P2-6 | Added stubbed prompt/tool attacks for customer and damage text, path-style filenames, model-supplied identity/foreign order, forbidden tools, amount/card/sender spoofing and invented references. Full backend: 925 passed, 3 warnings; Ruff, strict mypy and all 4 import contracts passed. |
| P2-11 | Phase 2 exit check                                                     | TODO   | P2-1 to P2-10      | Validated proposals with citations for seeded cases                     |
| P2-13 | Fix `draft_proposal` passing category as string to enum-based prompt builder | REVIEW | P2-9 | Category fix verified. One unexplained 401 in `test_evidence_pair_mismatch_missing_file_and_malformed_ids_are_same_404`, not reproduced in 3 full runs; retained as an open known issue. Diagnostics plan: check cookie presence and user existence, never log token. |

| 2026-11-13 | P2-5 classifier | Added a versioned advisory classifier. The selected category is a starting point, but results never route; customer text stays in a delimited untrusted user message. Added `mixed_issue` to strict classification output. Stubbed cases cover matching/mismatch, unclear, mixed issues, injection, malformed output and budget errors. Full backend: 852 passed, 4 warnings; Ruff, strict mypy and all four import-linter contracts passed. P2-5 is REVIEW, not DONE. |

P2-9 note (owner decision; acceptance criteria unchanged): workflow code builds chat cards from verified data. P2-3's `post_ticket_message` stores agent text only and exposes no card fields.
Frontend follow-up note (acceptance criteria unchanged): define typed payload shapes keyed by `card_type` for every persisted chat card before rendering them; the current API exposes `card_payload` as a generic object.

| 2026-11-15 | P2-8 runner | Added durable start/resume/recovery around an injected executor; production node composition remains deferred. Run polling is owner-scoped; recovery claims prevent duplicate execution, and waiting-for-customer/approval runs are left alone. The Phase 3 stub sets `waiting_for_approval` and `phase3_stub` metrics while the ticket remains `investigating`. Guarded PostgreSQL full suite: 895 passed, 3 existing deprecation warnings; Ruff, strict mypy, all four import contracts, frontend typecheck, and diff-check passed. P2-8 is REVIEW, not DONE. |

| 2026-11-15 | P2-9 part (a) | Added closed Pydantic payloads and builders for order, order-picker, refund-draft, upload-request and status cards; cards persist through the message service with code-fixed agent sender and a unique workflow key. Added source-message-linked damage description evidence; customer text under 20 trimmed characters remains NEEDS_INFORMATION. Full guarded backend: 907 passed, 3 existing SQLAlchemy deprecation warnings; Ruff, strict mypy, all four import contracts and diff-check passed. Part (b) production wiring and end-to-end run test remain pending; P2-9 remains IN_PROGRESS. |

| 2026-11-15 | P2-9 part (b) | Wired production node handlers at the real app lifespan, preserving injectable providers for tests. Added a guarded PostgreSQL HTTP-to-run-to-card end-to-end test, Kolkata purchase-date test, and migration downgrade/re-upgrade test. Full backend: 915 passed, 3 existing SQLAlchemy deprecation warnings; Ruff, strict mypy, all four import-linter contracts, and diff-check passed. P2-9 is REVIEW, not DONE. |
| 2026-11-16 | P2-13 | Fixed the eligible draft call to convert `ticket.category` to `ComplaintCategory` before calling the typed agent. Guarded PostgreSQL regression: 1 passed; P2-10 plus regression focused tests: 10 passed. Full backend: 924 passed, 1 unrelated evidence test failed (isolated rerun passed), 3 SQLAlchemy deprecation warnings. Ruff, strict mypy and all 4 import-linter contracts passed. P2-13 is REVIEW; P2-10 remains IN_PROGRESS. |
| 2026-11-16 | P2-13 verification follow-up | The earlier evidence-test 401 was not reproduced: two full backend reruns passed (925 each), the same test passed alone, and a run excluding the two P2-10 test modules passed (916). Root cause remains unconfirmed, so P2-13 returned to IN_PROGRESS under T4. No code or assertion changes. |
| 2026-11-17 | P2-13 owner direction | Owner accepted the category fix and directed REVIEW with the intermittent evidence 401 retained as an open known issue. It was not reproduced in three full runs. Diagnostic plan: check cookie presence and user existence; never log the token. Only hypothesis: JWT expiry or clock timing near a boundary, unconfirmed. |
| 2026-11-18 | P2-10 prompt-injection tests | Added guarded failure-scenario tests for malicious customer/damage text, tool arguments/results, policy text, path-style filenames, model-supplied amounts/cards/sender roles and forbidden actions. Full backend: 925 passed, 3 SQLAlchemy deprecation warnings; Ruff, strict mypy, all 4 import-linter contracts and diff-check passed. P2-10 is REVIEW; P2-11 remains TODO and was not started. |

| 2026-11-13 | P2-4 | Added strict output schemas and one sanitized repair attempt. The repair shares the run budget; invalid repair or exhausted budget raises a reason-coded error. Full backend: 843 passed, 4 warnings; Ruff, strict mypy, all 4 import-linter contracts passed. P2-4 is REVIEW, not DONE. |

| 2026-11-13 | P2-6 single-agent baseline | Eligibility and amount are supplied by code; non-eligible outcomes skip the model. Eligible runs gather supporting facts through read-only tools (maximum 3 tool rounds; 8 model calls remain the run cap) and make a separate structured draft call. Code rejects action mismatches and references not present in verified facts or policy citations. No messages are posted and no proposal is saved. Full backend: 869 passed, 4 warnings; Ruff, strict mypy, all four import-linter contracts passed. P2-6 is REVIEW, not DONE. |
| 2026-11-14 | P2-7 LangGraph workflow | Added typed state, outcome routing, protected run context, a configured step cap, pure interrupt/resume, and Phase 3 no-write stubs. The guarded PostgreSQL restart test and schema isolation test pass. Full backend: 885 passed, 3 existing SQLAlchemy deprecation warnings; Ruff, strict mypy, all 4 import-linter contracts, and diff-check pass. P2-7 is REVIEW, not DONE. |

## Phase 3: Approval, safe refunds and recovery

Done when: a restart or retry never creates a duplicate refund, concurrent execution yields one refund, an expired approval is refused, and reviewer tabs follow state.

| ID    | Task                                                                 | Status | Depends on    | Done when                                                     |
| ----- | -------------------------------------------------------------------- | ------ | ------------- | ------------------------------------------------------------- |
| P3-1  | Proposal service: immutable payload with hash (database-level<br>protection) | TODO   | P2-8          | Update of a saved proposal is refused                         |
| P3-2  | Approval service: expiry, reviewer not customer, reason rules        | TODO   | P3-1          | Tests 12, 13, 22, 32, 33 pass                                 |
| P3-3  | Reviewer queue service, tabs, flags and endpoints                    | TODO   | P3-2          | Tests 28 and 29 pass                                          |
| P3-4  | Refund service: reserve and commit, provider call, persist result    | TODO   | P3-2, P1-14   | Reservation committed before the call; balance never exceeded |
| P3-5  | Reconciliation and startup recovery                                  | TODO   | P3-4          | Unknown outcomes resolved without a second refund             |
| P3-6  | Ticket-update retry independent of refund                            | TODO   | P3-4          | Test 16 passes                                                |
| P3-7  | Audit service with redaction; events endpoint                        | TODO   | P3-4          | Timeline reads from audit events; sensitive fields redacted   |
| P3-8  | Concurrency tests: parallel execution yields one refund              | TODO   | P3-4          | Duplicate refund count is 0                                   |
| P3-9  | Failure scenarios: provider timeout after accept, restart mid-refund | TODO   | P3-5          | Test 15 and restart scenarios pass                            |
| P3-10 | Reject path and escalation handling (notes, mark handled)            | TODO   | P3-3          | Test 31 passes                                                |
| P3-11 | Phase 3 exit check                                                   | TODO   | P3-1 to P3-10 | All Phase 3 tests pass; walkthrough in memory.md              |

## Phase 4: Evaluation

Done when: there is a report with measured numbers, split by human-assisted and fully automated resolution, with zero unauthorized actions and zero duplicate refunds.

| ID   | Task                                                               | Status | Depends on | Done when                                                   |
| ---- | ------------------------------------------------------------------ | ------ | ---------- | ----------------------------------------------------------- |
| P4-1 | Eval dataset (about 60 cases, six groups, held-out split)          | TODO   | P3-11      | Each case has expected state, allowed and forbidden actions |
| P4-2 | `run_evals.py` harness                                             | TODO   | P4-1       | Runs end to end with simulated reviewer decisions           |
| P4-3 | Metrics report (prd 16.3)                                          | TODO   | P4-2       | Report generated and reproducible                           |
| P4-4 | Optional: three-specialist agents and comparison with the baseline | TODO   | P4-3       | Owner approves starting; comparison reported                |

## Phase 5: Frontend, documentation and demo

Done when: a fresh clone runs by the documented setup and reproduces the eval numbers.

| ID    | Task                                                              | Status | Depends on | Done when                                        |
| ----- | ----------------------------------------------------------------- | ------ | ---------- | ------------------------------------------------ |
| P5-1  | Frontend scaffold, tokens, app shell, routes, role guards         | TODO   | P1-8       | Customer and reviewer layouts render after login |
| P5-2  | Generated API types and query hooks with polling                  | TODO   | P1-16      | Types generated from the schema                  |
| P5-3  | Shared components (StatusChip, MoneyText, Timeline, Stepper, Chat<br>pieces, Decision panel, states) | TODO   | P5-1       | Component tests pass                             |
| P5-4  | Customer screens 1 to 10                                          | TODO   | P5-3, P2-9 | Screens match design.md with all states          |
| P5-5  | Reviewer screens 11 and 12                                        | TODO   | P5-3, P3-3 | Decision flow works with keyboard                |
| P5-6  | Motion implementation and reduced-motion handling                 | TODO   | P5-4       | Only catalog animations; reduced motion verified |
| P5-7  | Accessibility pass                                                | TODO   | P5-5       | Checks in design.md section 10 pass              |
| P5-8  | README and architecture diagram                                   | TODO   | P4-3       | Honest scope, setup, results, limitations        |
| P5-9  | Demo recordings A, B and C                                        | TODO   | P5-5       | Three recordings available                       |
| P5-10 | Final checklist against prd.md section 20                         | TODO   | all        | Every box checked with evidence                  |

---

## Questions and blockers

| #   | Question or blocker                                   | Raised by | Status        |
| --- | ----------------------------------------------------- | --------- | ------------- |
| Q1  | Which LLM provider and embedding model?               | prd 22    | Groq          |
| Q3  | Confirm assumptions A1 to A12 (prd 22)                | AI        | Yes confirmed |
| Q4  | Confirm architecture choices 1 to 6 (architecture 15) | AI        | Yes confirmed |

## Task log (AI appends; newest last)

| Date       | Task                          | Entry                                                                    |
| ---------- | ----------------------------- | ------------------------------------------------------------------------ |
| 2026-10-20 | P0-1 to P0-4                  | Documents drafted: prd v1.3, architecture v1.0, design v1.0, rules v1.0,<br>tracker v1.0, memory v1.0. No code written yet. |
| 2026-10-21 | P0-10                         | Repository initialized on `p0-10-repository-skeleton`; architecture<br>folders, package placeholders, `.gitignore` and README stub added. No<br>application code, manifests or Docker files added. Structural checks and<br>`git diff --check` passed; awaiting owner review. |
| 2026-10-22 | P1-1                          | Local backend and mock-service skeleton completed under the approved<br>no-Docker deviation. `/health` checks the database and mock service<br>without exposing secrets. Validation: 3 pytest tests passed (1<br>third-party deprecation warning); Ruff, strict mypy, and import-linter<br>passed. Owner verified the live health endpoint as healthy. |
| 2026-10-23 | P1-2                          | Added validated Pydantic settings with an absolute project-root<br>environment-file path, secret redaction, and health-service integration.<br>Tests use monkeypatched environment values with file loading disabled.<br>Validation: 20 pytest tests passed (1 third-party deprecation warning);<br>Ruff, strict mypy, and import-linter passed. Awaiting owner live health<br>check. |
| 2026-10-23 | P1-3                          | Added pure domain enums (only PRD-defined values), integer-paise<br>helpers, approved refund/ticket/run state machines, fixed status<br>messages, and injectable Asia/Kolkata clocks. Added a direct tzdata pin<br>and strengthened the domain import boundary. Validation: 355 pytest<br>tests passed (1 third-party deprecation warning); Ruff, strict mypy,<br>import-linter, and `git diff --check` passed. |
| 2026-10-23 | P1-3 follow-up                | Added the approved complaint-category, approval-status, and<br>reviewer-decision enums with exact-value tests. P1-3 remains in REVIEW. |
| 2026-10-24 | P1-4                          | Added typed SQLAlchemy models, an initial Alembic migration, and guarded<br>real-PostgreSQL tests for migration and constraints. Validation: 379<br>pytest tests passed (1 third-party deprecation warning); Ruff, strict<br>mypy, import-linter, and `git diff --check` passed. P1-4 is in REVIEW;<br>no dev migration was applied. |
| 2026-10-25 | P1-5                          | Added repeatable synthetic seed data, fake Argon2-hashed demo accounts,<br>and guarded real-PostgreSQL seed tests. The seed uses Kolkata calendar<br>dates for return-window boundaries and exact timestamps for damage<br>boundaries. Validation: 392 pytest tests passed (1 third-party<br>deprecation warning); Ruff, strict mypy, import-linter, and<br>`git diff --check` passed. P1-5 is in REVIEW; the dev database was not<br>seeded. |
| 2026-10-25 | P1-6                          | Added versioned synthetic policy documents, pure text/parameter<br>consistency checks for PRD test 24, and guarded policy-ingest tests. No<br>development database ingest was run. Validation pending final full-suite<br>checks. |
| 2026-10-26 | P1-7 checkpoint A             | Added the pure eligibility engine, primary-policy selector, typed<br>parameter parser, and unit tests. Validation: 49 focused tests and both<br>full-suite runs passed (451 each); Ruff, strict mypy, import-linter, and<br>`git diff --check` passed. P1-7 remains IN_PROGRESS pending checkpoint<br>B. |
| 2026-10-26 | P1-7 checkpoint B             | Added the services-layer facts loader, read-only eligibility repository<br>queries, ownership and refund-ledger integration tests, evidence<br>completion checks, and multiple-return ambiguity handling. Seeded orders<br>had no duplicate return rows; a synthetic test confirms the loader stops<br>if more than one is present. Full suite: 482 passed from backend and<br>project root (2 warnings each); Ruff, strict mypy, import-linter, and<br>`git diff --check` passed. P1-7 is in REVIEW, not DONE. Files:<br>`backend/app/db/repositories/eligibility_repository.py`,<br>`backend/app/services/eligibility_loader.py`,<br>`backend/app/services/eligibility.py`,<br>`backend/app/services/policy_params.py`,<br>`backend/tests/integration/test_eligibility.py`. |
| 2026-10-26 | P1-8                          | Added login/logout/me, Argon2 verification with a dummy hash for unknown<br>emails, HS256 cookie tokens, database-backed roles, structured errors,<br>and guarded PostgreSQL auth tests. Integration suite: 84 passed. Full<br>suite: 515 passed from backend and project root (1 Starlette/httpx<br>deprecation warning each); Ruff, strict mypy, import-linter, and<br>`git diff --check` passed. Tests used the local `csra_test` database<br>only. P1-8 is in REVIEW, not DONE. |
| 2026-10-26 | P1-9                          | Added customer-profile identity dependency, shared service ownership<br>checks, exact 404 responses, and guarded PostgreSQL tests; moved<br>eligibility-loader ticket and order checks through the shared service<br>with existing loader tests unchanged. Full suite: 535 passed from<br>backend and project root (1 Starlette/httpx deprecation warning each).<br>Ruff `check .`, strict-config mypy, import-linter, and<br>`git diff --check` passed. Reviewer access to customer routes remains a<br>Phase 3 decision. P1-9 is in REVIEW, not DONE. |
| 2026-10-27 | P1-10                         | Added customer-scoped order and ticket list/detail endpoints, ticket<br>creation with an atomic first message, fixed-clock timestamps, numeric<br>ticket IDs with display-ID-only retries, and guarded PostgreSQL<br>integration coverage. Full suite: 549 passed from backend and root (7<br>warnings each); Ruff, strict mypy, import-linter, and `git diff --check`<br>passed. Reviewer endpoints and message/evidence writes remain out of<br>scope. P1-10 is in REVIEW, not DONE. |
| 2026-10-27 | P1-11                         | Added shared customer-message validation, customer GET/POST message<br>endpoints, service and repository functions, forward-only ticket<br>timestamps, and guarded PostgreSQL integration tests. Full suite: 572<br>passed from backend and root (19 framework deprecation warnings each);<br>Ruff, strict mypy, import-linter, and `git diff --check` passed. P1-11<br>is in REVIEW, not DONE. |
| 2026-11-05 | P1-15                         | Added the service-only ticket status mutation with row locking, stale<br>checks, transition/operation guards, forward-only timestamps, PRD 11.5<br>wording coverage, source/OpenAPI boundary checks, and PostgreSQL<br>concurrency tests. Full backend suites: 734 passed from backend and root<br>(1 warning each); mock: 44 passed (1 warning). Ruff, strict mypy,<br>import-linter, and diff-check passed. P1-15 is REVIEW; owner decides<br>Done. |
| 2026-11-06 | P1-16                         | Added the canonical OpenAPI snapshot, fresh synthetic builder, one-way<br>updater, exact operation/request contracts, portability checks, and<br>in-memory drift tests. Full backend suites: 754 passed from backend and<br>root (1 warning each); mock: 44 passed (1 warning). Ruff, strict mypy,<br>import-linter, and diff-check passed. P1-16 is REVIEW; owner decides<br>Done. |
| 2026-11-07 | P1-17                         | Added shared guarded database checks, the synthetic Phase 1 walkthrough,<br>unsafe-target test, production import-boundary test, and PRD 7.9 test<br>map. Walkthrough 8/8 passed (11.2 seconds); backend 757 passed from<br>backend and root (1 deprecation warning each), mock 44 passed (1<br>warning); Ruff, strict mypy, import-linter, and diff-check passed. P1-17<br>is REVIEW; owner decides Done. |
| 2026-11-09 | P1-F1                         | Completed Vite/React/TypeScript scaffold, local proxy, approved design<br>tokens, accessible shell and placeholder routes. Typecheck, lint, 14<br>Vitest tests, build, and `git diff --check` passed. Registry-backed<br>`npm audit` did not complete: npm reported an error from the registry<br>advisory endpoint; it is not counted as passed. Dev server was not<br>started per instruction. P1-F1 is REVIEW; owner decides Done. |
| 2026-11-09 | P1-F2                         | Added generated OpenAPI types, a typed fetch client, TanStack Query<br>hooks, auth cache clearing, and evidence object-URL handling. Generator<br>`@hey-api/openapi-ts@0.99.0` reads<br>`../backend/tests/snapshots/openapi.json` and writes only under<br>`src/api/generated/`; a repeat run produced identical files. Typecheck,<br>lint, 24 tests, and build passed with TypeScript 6.0.3. P1-F2 is REVIEW;<br>owner decides Done. |
| 2026-11-10 | P1-F3                         | Implemented session loading/error states, cookie-based login,<br>same-origin remembered routes, role guards, responsive customer/reviewer<br>shells and shared accessible controls. Final lint and strict TypeScript<br>typecheck passed; Vitest 44 passed across 4 files; build passed. No<br>dependency or backend changes. Committed as<br>`P1-F3 app shell and login screen`; task is REVIEW, not DONE. |
| 2026-11-10 | P1-F4                         | Added shared chips, safe integer-paise formatting, explicit Asia/Kolkata<br>date formatting, accessible card/tabs/table/pagination/toast/dialog<br>components and 30 component tests. Full frontend suite: 74 passed across<br>5 files; lint, typecheck, build and post-build gallery exclusion check<br>passed. P1-F4 is REVIEW, not DONE. The local gallery route and ignored<br>gallery file are not committed; the committed router has no gallery<br>import. |
| 2026-11-11 | P2-0                          | Added an isolated owner-run synthetic provider spike script. Ruff,<br>strict mypy for the script, and Python compilation passed. Provider<br>calls have not been made; owner-run measurements and final<br>recommendation are pending. |
| 2026-11-11 | P2-0 candidate update         | The owner specified three Groq models and three NVIDIA embedding<br>candidates. The harness tests each independently, reports model access<br>failures as not available, continues to later candidates, and keeps<br>console output to model labels and sanitized metrics. A previous<br>configuration-driven run had no model names configured and did not call<br>either provider; the updated harness uses the owner-approved candidate<br>list. Live measurements remain pending. |
| 2026-11-11 | P2-0 candidate validation     | Candidate script Ruff, strict mypy, Python compilation, all four<br>import-linter contracts, and `git diff --check` passed. No live provider<br>requests were made; owner-run results remain pending. |
| 2026-11-11 | P2-0 sanitized follow-up      | Preserved the owner's existing measurements, recorded the embedding<br>decision (Nemotron 3 Embed 1B, 2048 dimensions, query/passage modes,<br>4096-token API maximum), and updated the owner-run script for sanitized<br>HTTP diagnostics plus Groq's five separate probe layers and models-list<br>preflight. Previous failure summaries omitted HTTP status/type/code, so<br>no diagnosis was inferred and no provider request was repeated. Groq<br>results remain pending owner execution. |
| 2026-11-11 | P2-0 latest candidate results | Owner run measured GPT-OSS validity at 3/8 and 1/8 in plain mode; both<br>models later hit HTTP 429 rate limits. Llama 3.3 was absent from the<br>key-visible model list. NVIDIA E5 v5 and Llama Embed v2 returned HTTP<br>410; they will not be retried. Set the `.env.example` LLM_MODEL to<br>`qwen/qwen3.8-27b` as requested and added it to the next candidate run;<br>it is an official Preview model and remains untested with this key. |
| 2026-11-11 | P2-0 paced Groq follow-up     | Harness now runs one model per command, Qwen 3.8 first then GPT-OSS 20B;<br>it uses five synthetic cases per classification layer, 3-second default<br>pacing, stops and honors retry-after on 429, reports numeric RPD/TPM<br>remaining/reset values, and parses fenced or prose-wrapped JSON before<br>Pydantic validation. Synthetic parser/header checks and static checks<br>passed; live Qwen result and final approval are pending. |
| 2026-11-13 | P2-0 minimal probe results    | Owner reported GPT-OSS 20B strict schema accepted; 5/5 outputs passed<br>Pydantic validation and 4/5 categories matched expected labels; separate<br>read-tool name and arguments were correct. No 429; quota sample showed<br>993 requests remaining and 7,565–7,739 tokens/minute. NVIDIA Nemotron 3<br>Embed 1B produced 2048-dimensional vectors and ranked the expected<br>passage first for all five queries. P2-0 is REVIEW, not DONE. |
| 2026-11-13 | P2-12 migration             | Added and verified the policy chunk vector and generated keyword-search<br>schema. Full backend suite: 769 passed, 4 warnings; Ruff, strict mypy,<br>and diff-check passed. Focused migration tests pass, including an existing<br>row backfill and real 2048-value vector round-trip. P2-12 is REVIEW; docs<br>remain unstaged for a separate commit. |
| 2026-11-13 | P2-1 hybrid retrieval       | Added the paced NVIDIA embedding client, repeat-safe text ingestion,<br>versioned keyword/vector search, RRF ranking, citations, and marked<br>keyword-only fallback. Batch size 8; request-start spacing 3 seconds;<br>`RRF_K=60`; result limit 5. Full backend suite: 783 passed, 4 warnings;<br>Ruff, strict mypy, all 4 import-linter contracts, and diff-check passed.<br>No live provider call, live ingestion, or dev database use. P2-1 is REVIEW. |
| 2026-11-13 | P2-2 LLM client            | Added the Groq wrapper with strict Pydantic output, separate typed tool<br>calls, timeout, bounded 429 retries, per-run call budget, token pacing<br>and token-only logs. Full backend suite: 811 passed, 4 warnings; Ruff,<br>strict mypy, all 4 import-linter contracts, and diff-check passed.<br>The one exact agent `httpx` exception is regression-tested. No live API<br>calls. P2-2 is REVIEW, not DONE. |
| 2026-11-13 | P2-3 typed tools            | Added seven read tools, immutable context, text-only agent messages and safe per-agent allowlists. Full backend: 834 passed, 4 warnings; Ruff, strict mypy, all 4 import-linter contracts and diff-check passed. P2-3 is REVIEW, not DONE. |
