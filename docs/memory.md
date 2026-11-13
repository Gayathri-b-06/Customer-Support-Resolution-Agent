# Memory: Customer Support Resolution Agent

Owner: Gayathri Bura
Purpose of this file: the project's running memory. It records what is finished, what was decided and why, what is still open, and where we are now, so the AI tool can pick up the project in any session without re-asking. Tasks live in tracker.md; rules live in rules.md.

Last updated: 2026-11-13

---

## How to maintain this file (for the AI tool)

- Read this file at the start of every session.
- At the end of every session: update the **Status snapshot**, append to the **Session log**, and add to **Decisions** if anything was decided.
- Never delete decisions or history. If a decision changes, mark the old one `superseded by D-nn` and add the new one.
- Record only facts the owner stated or confirmed, and results you actually verified. Do not record guesses.
- Keep it short and scannable. Details belong in prd.md, architecture.md and design.md.

## 1. Project in one paragraph

An AI support system for a fictional online electronics retailer. A customer starts a complaint in chat (order status, refund request or damaged item). An agent gathers verified facts and policy, deterministic code decides eligibility and computes the amount, a human reviewer approves any refund, and code executes it once through a mock payment service, verifies the result and updates the ticket. Core principle: the model proposes, application code decides. All data is synthetic. It is a portfolio project for Forward Deployed Engineer and AI/ML engineering roles.

## 2. Status snapshot

| Item          | State                                                                   |
| ------------- | ----------------------------------------------------------------------- |
| Current phase | Phase 2 hybrid retrieval                                                |
| Code written  | P1-1 through P1-17 backend foundations, P1-10b repeated ticket filters,<br>P1-F1 through P1-F5 frontend work, P2-0 provider spike, P2-12 migration,<br>and P2-1 hybrid retrieval |
| Repository    | P1-6 through P1-17 owner-marked Done                                    |
| Current focus | P2-1 hybrid retrieval (REVIEW, awaiting owner review)                    |
| Blocked on    | P2-1 awaits owner review; P2-2 has not started.                         |

## 3. What is finished so far

| Deliverable                                          | Version                                         | State                                                | Notes                                                                  |
| ---------------------------------------------------- | ----------------------------------------------- | ---------------------------------------------------- | ---------------------------------------------------------------------- |
| Project understanding guide (editable doc in Claude) | 1.0                                             | Done                                                 | Plain-language guide: flow, stack, concepts, phase plan, how to use AI<br>tools safely |
| prd.md                                               | 1.3 (file named prd_v3.md in this conversation) | Done, pending owner confirmation of assumptions      | Business rules R1 to R15, requirements FR-1 to FR-71, status mapping,<br>API list, tests 1 to 33 |
| architecture.md                                      | 1.0                                             | Done, pending owner confirmation of proposed choices | Stack, folder layout, layers, workflow graph, database, API flows,<br>refund execution |
| design.md                                            | 1.0                                             | P0-8 in REVIEW                                       | Approved blush and maroon tokens, contrast checks, 12 screens, minimal<br>motion catalog |
| rules.md                                             | 1.0                                             | Done                                                 | Rules for the AI tool                                                  |
| tracker.md                                           | 1.0                                             | Done                                                 | Phase 0 to 5 task list                                                 |
| memory.md                                            | 1.0                                             | Done                                                 | This file                                                              |
| UI mockup boards                                     | 2 sets                                          | Reviewed                                             | Design 1 (form-based), Design 2 (chat-first), hybrid chosen; maroon<br>variant is the visual reference |

Important naming note: the repository contains one PRD file, `docs/prd.md`, and it identifies itself as version 1.3. No older PRD files are present.

## 4. Decisions

| ID   | Decision                                                                 | Date       | Source                                 |
| ---- | ------------------------------------------------------------------------ | ---------- | -------------------------------------- |
| D-01 | Build the Customer Support Resolution Agent as the portfolio project,<br>learning each phase before building | 2026-10-18 | Owner                                  |
| D-02 | Core principle: the model proposes, code decides (identity, dates,<br>amounts, eligibility, approval, execution, statuses) | 2026-10-18 | prd                                    |
| D-03 | Scope: one fictional store, INR, three complaint types, mock payment,<br>shipping and ticketing, synthetic data only | 2026-10-18 | prd                                    |
| D-04 | Every refund needs human approval bound to an immutable proposal         | 2026-10-18 | prd                                    |
| D-05 | Stack fixed by PRD: Python 3.11+, FastAPI, Pydantic, PostgreSQL,<br>SQLAlchemy, Alembic, LangGraph, an LLM API, React, pytest, Docker<br>Compose; pgvector optional | 2026-10-20 | Owner's addendum                       |
| D-06 | Single-agent baseline first; three specialist agents are an optional<br>later enhancement | 2026-10-20 | prd                                    |
| D-07 | A separate background worker is not required for V1; recovery is an<br>explicit startup routine | 2026-10-20 | Owner's addendum                       |
| D-08 | Business rules merged into the PRD with fixes (NOT_YET_ELIGIBLE outcome,<br>inspection required, code-computed amounts, rule parameters, one active<br>refund per return) | 2026-10-20 | Owner approved merge                   |
| D-09 | UI is chat-first with category cards, plus ticket tabs (Overview, Chat,<br>Evidence, Timeline); customer and reviewer are separate users | 2026-10-20 | Owner chose hybrid of two designs      |
| D-10 | Conversation history is per ticket in a `messages` table; no long-term<br>memory across tickets in V1 | 2026-10-20 | prd                                    |
| D-11 | One status mapping table decides customer wording, ticket status and<br>reviewer tab; refund status text uses fixed server templates | 2026-10-20 | prd 11.5                               |
| D-12 | Reviewer queue has four tabs (Pending, In progress, Completed,<br>Rejected); order-status tickets never appear; escalations are read-only<br>for decisions | 2026-10-20 | prd                                    |
| D-13 | Frontend and backend are separate top-level folders; agents live inside<br>the backend; mock services are a separate small app | 2026-10-20 | Owner request, architecture            |
| D-14 | Visual direction: maroon and cream with serif headings, pastel status<br>chips, minimal CSS-only motion; base palette superseded by D-33 | 2026-10-20 | Owner chose this design                |
| D-15 | AI tool works under rules.md: one task at a time, plan first, test after<br>every change, no new dependencies without approval, no breaking API<br>changes | 2026-10-20 | Owner                                  |
| D-16 | Only the owner sets a task to DONE                                       | 2026-10-20 | tracker design                         |
| D-17 | Assumptions A1 to A12 in prd.md section 22 are accepted as written       | 2026-10-21 | Owner                                  |
| D-18 | Architecture choices are approved: Vite with TypeScript, React Router,<br>TanStack Query, plain CSS, uv, ruff, mypy, sync SQLAlchemy with psycopg,<br>JWT cookie auth with argon2, import-linter and in-process agents | 2026-10-21 | Owner                                  |
| D-19 | Phase 1 uses local processes without Docker: backend 8000, mock services<br>8100 and Vite 5173; Docker moves to the last phase | 2026-10-21 | Owner                                  |
| D-20 | Phase 1 includes frontend tasks P1-F1 to P1-F6; its create-complaint<br>screen is a temporary form replaced by chat-first intake in Phase 2 | 2026-10-21 | Owner                                  |
| D-21 | Groq is the Phase 2 LLM provider; NVIDIA provides embeddings, with<br>Gemini considered later only if needed | 2026-10-21 | Owner                                  |
| D-22 | Assumptions A1 to A12 in prd.md section 22 are confirmed as written      | 2026-10-22 | Owner                                  |
| D-23 | Use one project-local `.venv` and pip with pinned packages and a<br>committed `pip freeze` lockfile; this supersedes the uv packaging<br>portion of D-18 | 2026-10-22 | Owner                                  |
| D-24 | Defer P1-F1 to P1-F6 until the Phase 1 backend exit check                | 2026-10-22 | Owner                                  |
| D-25 | Run status `waiting` is not allowed. A ticket in `waiting` has a<br>completed run; a later return-status change starts a new run and moves<br>the ticket to investigating. The owner approved the ticket and run<br>transition tables recorded for P1-3. | 2026-10-23 | Owner                                  |
| D-26 | `subtract_paise` may return zero but rejects negative results; refund<br>and proposal amounts use `require_positive_amount`. | 2026-10-23 | Owner                                  |
| D-27 | P1-4 integration tests load `TEST_DATABASE_URL` through the project<br>Settings, reject unsafe targets before resetting only the test `app`<br>schema, and never print either database URL. | 2026-10-24 | Owner                                  |
| D-28 | Alembic keeps its version table in `app`; the initial migration<br>downgrade removes its tables, trigger and function but leaves the empty<br>`app` schema for Alembic bookkeeping. | 2026-10-24 | Owner                                  |
| D-29 | P1-5 may seed ticket statuses directly as a seed-only exception while<br>ticket services do not yet exist; no test treats this as service<br>behavior. | 2026-10-25 | Owner                                  |
| D-30 | P1-7 will use `tickets.created_at` as the damage-report time for its<br>deterministic eligibility facts. | 2026-10-25 | Owner                                  |
| D-31 | Phase 2 retrieval for damaged-item tickets should also retrieve the<br>`exceptions-human-review` policy document. | 2026-10-25 | Owner                                  |
| D-32 | Intentional API changes update the OpenAPI snapshot in the same commit;<br>breaking changes require approval under A2; regenerate frontend types<br>later; FastAPI or Pydantic upgrades may legitimately change the schema. | 2026-11-06 | Owner-approved P1-16                   |
| D-33 | P0-8 approves the blush header/sidebar and the exact colors and<br>typefaces recorded in design.md section 3; use darker chip text, and do<br>not put muted text on active-nav blush because it measures 4.17:1.<br>Customer and reviewer areas have separate sidebars; the reviewer header<br>reads "Reviewer Portal". | 2026-11-08 | Owner-approved design board and values |
| D-34 | P1-F1 uses Node 26 (`26.x`), runs Vite and its API proxy on `127.0.0.1`,<br>disables Vite `.env` loading, uses `/orders/:orderId` as an approved<br>addition, self-hosts Inter and Source Serif 4, and stores the nav-active<br>text token as a reference to secondary text. The host is fixed because<br>cookies are host-bound; `127.0.0.1` and `localhost` are distinct cookie<br>hosts. | 2026-11-08 | Owner-approved P1-F1 plan              |
| D-35 | P1-F3 routes follow architecture 10.2, with `/orders/:orderId` retained<br>as the approved addition. The customer and reviewer get separate<br>navigation; Conversation History shares `/complaints` with My Complaints<br>in V1; reviewer All Tickets and Policies remain disabled with a “Coming<br>later” tooltip. Frontend role guards are only for usability; the backend<br>is authoritative. | 2026-11-10 | Owner-approved P1-F3 plan              |
| D-36 | P1-10b allows repeated `status` query values on `GET /tickets`,<br>validates every value against `TicketStatus`, deduplicates valid values,<br>caps the raw list at 12, and filters rows and totals with the signed-in<br>customer inside the database query. No value retains the unfiltered<br>behavior; one value retains the previous behavior. | 2026-11-10 | Owner-approved P1-10b plan             |
| D-37 | Use Groq `openai/gpt-oss-20b` first; `openai/gpt-oss-120b` is the<br>upgrade candidate; do not use Qwen 3.8 while Preview. | 2026-11-12 | Owner                                  |
| D-38 | Use NVIDIA `nvidia/nemotron-3-embed-1b`, 2048 dimensions, `query` and<br>`passage` input types, and no approximate vector index for the initial<br>retrieval work. | 2026-11-12 | Owner                                  |
| D-39 | Observed free-tier limits are approximately 1,000 requests/day and 8,000<br>tokens/minute; the owner will confirm them. | 2026-11-12 | Owner                                  |
| D-40 | Phase 2 calls need explicit per-call token and per-ticket call budgets;<br>pace/retry 429 responses; stub LLM calls in tests; pace live evals;<br>require strict schemas with all fields required, no extra fields and<br>closed enums; classification is advisory only and never decides<br>eligibility, amounts, approvals, or status. Exact budget values will be<br>set before implementation uses them. | 2026-11-12 | Owner                                  |
| D-41 | P2-1 uses embedding batches of 8 texts with a 3-second minimum between<br>request starts, reciprocal-rank-fusion constant `RRF_K=60`, and a<br>5-passage result limit. `keyword_only` is true when embedding/vector<br>search fails or matching keyword passages lack vectors.                 | 2026-11-13 | P2-1 implementation                   |

## 5. Confirmed assumptions

From prd.md section 22:
- A1 Approval expires after 24 hours.
- A2 Shipping and other fees are not refunded in V1.
- A3 Policy version is chosen by order purchase date.
- A4 Business dates use Asia/Kolkata.
- A5 Photo evidence is stored only; no image analysis.
- A6 Damaged-item resolutions are refund or escalate; no replacements.
- A7 New outcome NOT_YET_ELIGIBLE exists.
- A8 A reason is required on reject, optional on approve.
- A9 Escalated tickets are read-only for decisions; reviewer adds a note and marks handled.
- A10 UI polls every 3 to 5 seconds.
- A11 Evidence: JPEG or PNG, up to 5 MB, local volume.
- A12 Any reviewer may open any pending item.

From architecture.md section 15 (confirmed): Vite with TypeScript, React Router, TanStack Query and plain CSS; uv for Python packaging with ruff and mypy; synchronous SQLAlchemy with psycopg; JWT in an httpOnly cookie with argon2; import-linter for layer rules; agents in-process in the backend.

From design.md: hex values to confirm against the original image; Source Serif 4 and Lucide as proposed fonts and icons.

## 6. Known gaps and issues

- prd.md has a reviewer-notes endpoint but no table; architecture adds `ticket_notes` (16 tables). The PRD needs a small patch (P0-7).
- The UI mockup has inconsistencies to fix at build time (design.md section 6.3): reviewer name on a customer screen, "In transit" colored red in one place, a warning icon on a normal state, inconsistent amounts for the same ticket across screens, missing Home in one sidebar.
- No test or run commands exist yet; once the project is created, record the standard commands in section 9.

## 6.1 Doc patch proposals

- `docs/architecture.md` section 15: replace the open Q1 sentence near the end with the confirmed Groq and NVIDIA choices, and remove its pre-existing trailing whitespace in the approved P0-7 patch.
- `docs/architecture.md` section 15: replace uv with the approved project-local `.venv` and pip packaging approach.
- `docs/prd.md`: add the missing `ticket_notes` table reference described above.
- `docs/prd.md` section 11.5: in the “Return in transit or inspection pending” row, make the run status `completed` only; `waiting` is not an API run status.
- `docs/architecture.md`: add the owner-approved ticket and run transition tables implemented in `domain/state_machines.py`.
- `docs/architecture.md`: document that retry after a failed refund is not defined for V1; `failed` and `escalated` are terminal ticket and run states.
- `docs/architecture.md` section 6.2: add `orders.shipment_status` (`processing`, `in_transit`, `delivered`) and nullable `orders.estimated_delivery`, as required by PRD section 10.
- P1-7 doc patch proposal: state that duplicate active-refund detection runs before amount and balance checks (PRD 7.8), and that `tickets.created_at` is the V1 damage report time.
- `docs/prd.md` section 7.8: list the duplicate active-refund check before amount and balance, matching the owner-approved P1-7 evaluation order.
- `docs/prd.md` section 7.3: state that `tickets.created_at` is the damage-report timestamp used for the V1 damage window.
- README: document that V1 login has no rate limiting or account lockout.
- Later auth task: add an Origin check or CSRF token for state-changing requests; `SameSite=Lax` is the V1 cookie setting.
- Phase 3 decision: whether reviewers may access tickets, evidence, and orders. Until then, reviewers get 403 on customer routes.
- Phase 3 decision under PRD R15 and architecture 6.6: reviewer access to evidence is unresolved; reviewers receive 403 on evidence routes in Phase 1.
- P1-10 documentation proposal: clarify that a repeated ticket submission creates a separate ticket in V1; submission idempotency is not implemented.
- P1-10 documentation proposal: update `docs/architecture.md` order-read flow to say P1-10 returns stored shipment status and estimated-delivery fields; live shipping-service reads are a later integration decision.
- P1-14 documentation proposal for Phase 3: document how provider statuses map to internal refund-operation states and how accepted or uncertain outcomes are looked up and reconciled; a provider acceptance is not a successful refund.
- P1-14 documentation proposal for Phase 6: document Docker service URLs for payment, shipping and ticketing, including service hostnames and health checks.
- P1-15 doc patch proposal: order-status tickets may use only `received`, `investigating`, `needs_information`, `escalated`, and `resolved`; `waiting` and all refund-related statuses are forbidden.
- P1-15 open Phase 2 question: where is the customer-visible detail for `needs_information`, `not_eligible`, and `waiting` stored and verified?
- P1-15 Phase 2 note: replace the trusted `verified_answer_delivered` flag for order-status resolution with a check for a saved agent message.
- P1-15 Phase 3 note: status guards read refund operations without locking them; define a consistent lock order with the refund service before both services can update these records concurrently.
- P1-15 documentation proposals: approval checks for `awaiting_review` and `not_approved` wait for the approval service; status-change audit events wait for P3-7; ticketing-service status push is a separate Phase 3 action (FR-41); retry after a failed refund remains undefined.
- P1-17 note: Demo C proves same-key replay retains the provider reference and a lookup returns the one operation associated with that key. The mock has no process-wide operation-count endpoint, so the walkthrough does not claim a global count.

## 8. Session log

| Date       | Task  | Result                                                                   |
| ---------- | ----- | ------------------------------------------------------------------------ |
| 2026-10-26 | P1-8  | Added auth endpoints, database-loaded role guards, fixed HS256 JWT<br>validation, secure-configurable httpOnly cookie, structured errors, and<br>guarded auth integration tests. PostgreSQL integration suite passed: 84<br>tests. Full suite passed: 515 tests from backend and project root; each<br>reported one Starlette/httpx deprecation warning. Ruff, strict mypy,<br>import-linter, and `git diff --check` passed. Test DB was local<br>`csra_test`; `.env` was not read. P1-8 is in REVIEW, not DONE. |
| 2026-10-26 | P1-9  | Added shared customer ownership queries/services for orders, tickets,<br>evidence, and messages; a per-request customer-profile dependency; fixed<br>non-disclosing 404s; and eligibility-loader integration through the<br>shared service. Test settings supplied the guarded local PostgreSQL test<br>target without putting its URL in commands or output. Full suite: 535<br>passed from backend and root (1 Starlette/httpx warning each); Ruff<br>`check .`, mypy, import-linter, and `git diff --check` passed. P1-9 is<br>in REVIEW, not DONE. |
| 2026-10-27 | P1-10 | Added customer-only order and ticket reads, ticket creation with the<br>first customer message in one transaction, fixed-clock timestamps,<br>numeric display-ID allocation and narrow collision retries. Guarded<br>PostgreSQL tests cover ownership, customer-only totals, validation,<br>rollback and retry behavior. Both full suites passed: 549 tests each,<br>with 7 framework warnings each; Ruff, strict mypy, import-linter and<br>diff-check passed. Timestamp-format and test-count corrections are<br>recorded in `docs/system-failures.md`. P1-10 is in REVIEW, not DONE. |

## 6.2 PRD 7.9 test map and P1-17 walkthrough

The named tests below are the verified Phase 1 coverage. PRD test 4 has no separate “unused item” field in the schema; the owner approved coverage through `inspection_status`, so this is not a gap.

| PRD test | Coverage                                                                            |
| -------- | ----------------------------------------------------------------------------------- |
| 1, 2, 17 | `test_day_seven_and_day_eight_across_kolkata_midnight`,<br>`test_seed_standard_return_scenarios` |
| 3        | `test_seeded_ticket_eligibility_matches_expected`                                   |
| 4        | `test_seed_standard_return_scenarios` (verified condition is represented<br>by passed inspection) |
| 5, 21    | `test_damaged_inspection_failed_escalates`,<br>`test_damaged_inspection_status_outcomes` |
| 6        | `test_ticket_without_return_row_is_not_yet_eligible`                                |
| 7, 18    | `test_damage_ticket_needs_both_evidence_kinds_then_becomes_eligible`,<br>`test_damage_report_window_exact_timestamp_boundary` |
| 8        | `test_seed_damaged_item_scenarios`,<br>`test_damage_report_window_exact_timestamp_boundary`,<br>`test_damage_window_expiry_precedes_missing_photo` |
| 9        | `test_damage_missing_description_or_photo_needs_information`                        |
| 10       | `test_amount_exceeding_paid_order_balance_escalates`,<br>`test_reserved_refund_for_another_return_reduces_order_balance` |
| 11       | `test_duplicate_active_refund_precedes_balance_check`,<br>`test_succeeded_refund_for_return_is_active_duplicate_even_at_zero_balance` |
| 14, 24   | `test_primary_policy_lookup_reports_missing_and_conflicting_documents`,<br>`test_policy_checker_rejects_a_changed_parameter_table_value`,<br>`test_policy_checker_rejects_changed_stored_parameters`,<br>`test_policy_checker_rejects_a_changed_narrative_value` |
| 19, 20   | `test_seeded_ticket_eligibility_matches_expected`,<br>`test_seed_standard_return_scenarios` |
| 23       | `test_order_status_seeded_tickets_are_not_applicable_for_their_owner`;<br>the P1-17 walkthrough also proves row counts in `action_proposals`,<br>`approvals`, `refund_operations`, and `workflow_runs` do not change |
| 26       | `test_non_images_renamed_or_truncated_files_are_rejected`,<br>`test_exact_small_policy_limit_is_accepted_and_one_byte_over_is_rejected` |
| 27       | `test_other_customer_gets_same_not_found_for_orders_tickets_messages_and_evidence`,<br>`test_missing_and_not_owned_records_have_byte_identical_not_found_responses` |
| 30       | `test_prd_11_5_customer_status_text_rows`,<br>`test_only_succeeded_refund_resolution_uses_completed_or_confirmed_wording` |

Later-phase tests: 12 and 13 (Phase 3 approval service); 15 and 16 (Phase 3 refund execution/reconciliation); 22 (Phase 3 reviewer identity/approval); 25 (Phase 2 issue classification); 28 and 29 (Phase 3 reviewer queue); 31, 32 and 33 (Phase 3 reject and approval-expiry flows). No Phase 1 gaps were found in the requested test numbers.

P1-17 walkthrough command, from `backend`: `..\.venv\Scripts\python.exe -m scripts.phase1_walkthrough`. It resets only `app` schema objects in the guarded local test database, then migrates, seeds at a fixed time, and ingests policies. It starts the mock on a checked free loopback port, uses an in-process app with both database settings set to the guarded test URL, checks `current_database()`, and removes its mock process and temporary evidence/log files. Success headline: `SUMMARY: 8/8 steps passed` followed by `PHASE 1 WALKTHROUGH: PASS`; exit code 0 means all checks pass and 1 means a guard or walkthrough failure. Latest measured direct run took 11.2 seconds. The walkthrough labels the missing proposal, reserved refund operation, and damage description as stand-ins. The P1-17 integration test includes an unsafe-target refusal check and production import scan.

Collected doc patch proposals for P0-7: `ticket_notes` table reference; confirmed Groq/NVIDIA and project-local pip setup; PRD 11.5 run status correction; approved ticket/run transitions; failed-refund retry remains undefined; order shipment fields and stored-shipment behavior; duplicate-before-amount check and ticket creation time as damage report time; repeated ticket submissions create separate tickets; V1 messages on closed tickets remain conversation-only pending a Phase 2 rule; V1 login has no rate limit/lockout and later Origin/CSRF protection; reviewer access to orders/tickets/evidence remains a Phase 3 decision; provider-state mapping and reconciliation are Phase 3, and service URLs/health checks are a Phase 6 Docker decision; P1-15 order-status allowed statuses, customer-visible detail storage question, saved-agent-message resolution check, approval guards, status audit events, ticketing push, and consistent refund/status lock order.

## 6.3 P1-17 status

Owner accepted and marked P1-17 DONE on 2026-11-08. Backend full suite: 757 passed from both `backend` and project root (1 Starlette deprecation warning each); mock suite: 44 passed (1 warning). Walkthrough: 8/8 steps passed; latest direct run took 11.2 seconds. Ruff, strict mypy, import-linter, and `git diff --check` passed. No development database was used.

## 7.. Next steps (in order)

1. Owner reviews the P0-10 repository skeleton.
2. Propose and apply the approved specification patches under P0-7.
3. Confirm design tokens (P0-8) and complete the owner concept self-check (P0-9).
4. Begin Phase 1 with P1-1 as a local-process skeleton without Docker.

## 9. Working notes (fill in as the project grows)

- Backend: `\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --env-file .env`
- Mock services: `\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir mock_services --host 127.0.0.1 --port 8100`
- Health check: `Invoke-RestMethod http://127.0.0.1:8000/health`
- Backend tests: `Push-Location backend; ..\.venv\Scripts\python.exe -m pytest tests -q --basetemp=.pytest-tmp; Pop-Location`
- Backend tests from project root: `.\.venv\Scripts\python.exe -m pytest backend\tests -q --basetemp=backend/.pytest-tmp`
- Mock tests: `Push-Location mock_services; ..\.venv\Scripts\python.exe -m pytest tests -q --basetemp="..\backend\.pytest-tmp"; Pop-Location`
- P2-0 Groq check (owner-run from project root): first run `Push-Location .\backend; try { & ..\.venv\Scripts\python.exe -m scripts.provider_spike --model openai/gpt-oss-20b } finally { Pop-Location }`. Only if it finishes without a 429, run the same command with `--model qwen/qwen3.8-27b` for option-isolation diagnostics.
- Backend lint: `Push-Location backend; ..\.venv\Scripts\python.exe -m ruff check .; Pop-Location`
- Backend type check: `Push-Location backend; ..\.venv\Scripts\python.exe -m mypy app tests; Pop-Location`
- Backend import layers: `Push-Location backend; ..\.venv\Scripts\lint-imports.exe; Pop-Location`
- Seed development data (owner-run only): `Push-Location backend; ..\.venv\Scripts\python.exe -m scripts.seed_data; Pop-Location`
- Seeded fake demo accounts: `ananya.customer@example.test` / `FakeCustomerOne!2026`, `bharat.customer@example.test` / `FakeCustomerTwo!2026`, and `reena.reviewer@example.test` / `FakeReviewer!2026`. These are synthetic demo passwords only, never real credentials.
- Seed limitation: the get-or-create seed never refreshes an existing row, so a later re-run preserves its original dates.
- Eval results: _none yet_. Record measured numbers only.

## 10. Owner preferences that affect the work

- Wants to understand the whole project before and while it is built; does not want blind permissions for tools; wants a plan before code.
- Code comments in a natural first-person human voice.
- Honest representation of skills and results; no inflated claims in the README or resume text.

## 11. Glossary

| Term             | Meaning                                                                  |
| ---------------- | ------------------------------------------------------------------------ |
| Proposal         | A saved, immutable suggested action (for example a refund) with evidence<br>and policy citations |
| Approval         | A reviewer's recorded decision bound to one proposal                     |
| Idempotency key  | A stable identifier that makes the payment provider treat repeated<br>requests as the same refund |
| Reservation      | Amount held against the refundable balance before the payment call,<br>committed to the database first |
| Reconciliation   | Asking the payment provider what really happened after an uncertain<br>outcome, before retrying |
| Run              | One workflow execution for a ticket; has a run status                    |
| Ticket status    | Customer-facing summary status, set only by code from verified state     |
| Checkpoint       | LangGraph's saved workflow state; not the financial ledger               |
| NOT_YET_ELIGIBLE | Outcome for a return that is in transit or awaiting inspection; no<br>proposal now |

## 12. Session log (AI appends; newest last)

| Date       | Task                           | What happened                                                                                                                    |
| ---------- | ------------------------------ | -------------------------------------------------------------------------------------------------------------------------------- |
| 2026-10-18 |                                | Chose the project and wrote a plain-language understanding guide and<br>phase plan. First PRD drafted.                           |
| 2026-10-20 |                                | Merged the owner's business rules and addendum into the PRD (v1.2).<br>Reviewed two UI design boards and chose a chat-first hybrid. Updated PRD<br>to v1.3 (messages, status mapping, reviewer tabs, endpoints). Wrote<br>architecture.md, design.md (maroon and cream), rules.md, tracker.md and<br>memory.md. No code yet. |
| 2026-10-21 |                                | Initialized Git on `p0-10-repository-skeleton`, added the architecture<br>folder skeleton with placeholders, added required ignore rules and a<br>README stub, and recorded the approved Phase 1 deviations and frontend<br>tasks. No application code, manifests or Docker files were added. |
| 2026-10-22 |                                | P1-1 local run skeleton reached REVIEW. The owner verified the live<br>backend health endpoint as healthy with both database and mock-service<br>components reporting `ok`. |
| 2026-10-23 |                                | P1-2 settings reached REVIEW. Added Pydantic settings loaded from the<br>project-root environment file, with secrets redacted in settings<br>representations and validation errors. Automated checks passed; awaiting<br>the owner's live health check. |
| 2026-10-23 |                                | P1-3 domain package reached REVIEW. Added pure domain logic and tests,<br>including owner-approved transition tables and an explicit tzdata pin<br>for fresh Windows clones. All automated checks passed. |
| 2026-10-23 |                                | P1-3 enum follow-up added the approved complaint-category,<br>approval-status, and reviewer-decision enums. P1-3 remains in REVIEW<br>pending owner acceptance. |
| 2026-10-24 |                                | P1-4 reached REVIEW. Added the initial typed `app` schema migration and<br>guarded `csra_test` migration/constraint tests; no migration was applied<br>to the dev database. |
| 2026-10-25 |                                | P1-5 reached REVIEW. Added repeatable synthetic seed data and Argon2<br>password helpers. Seed tests ran only on guarded `csra_test`; no seed<br>was run on the dev database. |
| 2026-10-25 |                                | P1-6 reached REVIEW. Added synthetic versioned policy documents, pure<br>policy consistency checks, and guarded policy-ingest tests. The dev<br>database was not ingested. |
| 2026-10-26 |                                | Owner marked P1-6 Done; committed only that tracker change as `0240527`.<br>P1-7 checkpoint A added the pure policy selector, typed policy-parameter<br>parser, and eligibility engine, committed as `7516a18`. Follow-up<br>ordering and amount-safety tests were committed separately as `75446e0`.<br>Checkpoint B added the services-layer facts loader and read-only<br>repository queries, comparing the signed-in customer id with both ticket<br>and order owners. Any mismatch returns the same `ORDER_NOT_VERIFIED`;<br>P1-9 will turn this into the proper shared ownership service. The loader<br>reads one return only and raises `MultipleReturnsError` if there is more<br>than one; the seeded scenarios contained none with multiple returns.<br>Succeeded operations remain active duplicates, failed/cancelled<br>operations do not, successful refunds reduce the order balance, and<br>reserved amounts for other returns of that order also reduce it. The<br>whole-order item sum remains the computed amount;<br>`orders.paid_amount_minor` is the balance ceiling if it differs from<br>that sum. Guarded integration coverage uses a fixed clock and<br>seed-before-policy-ingest order. Full suite: 482 passed from backend and<br>project root; Ruff, strict mypy, import-linter, and diff-check passed.<br>Two warnings remain: WinError 5 writing `backend/.pytest_cache` and<br>Starlette's `httpx` deprecation. No development database actions were<br>run. P1-7 is in REVIEW, not DONE. |
| 2026-10-27 | P1-11                          | Added shared customer-message validation, customer GET/POST message<br>endpoints, service and query-only repository functions, forward-only<br>ticket timestamps, and guarded PostgreSQL integration coverage. Full<br>suite passed from backend and root: 572 passed each (19 framework<br>deprecation warnings each). Ruff, strict mypy, import-linter, and `git<br>diff --check` passed. Tests used the guarded test database; no<br>development database or `.env` was used. P1-11 is in REVIEW, not DONE. |
| 2026-10-28 | P1-12                          | Added bounded streaming multipart parsing with<br>`python-multipart==0.0.32`, customer-only upload/download routes,<br>policy-derived limits, random private storage keys, transaction-aware<br>evidence notices, and synthetic parser/integration tests. Owner reports<br>621 PostgreSQL suite tests passed. Local reruns: 449 unit tests passed<br>(including the parser suite), the parser file passed separately (18),<br>Ruff passed, strict mypy passed for 82 files, import-linter passed (2<br>contracts), and the staged diff check passed. The guarded fixture reads<br>`TEST_DATABASE_URL` from the process environment and retains local-host,<br>test-name, and development-URL inequality guards; it does not load<br>through project `Settings`. No `.env` was read and no development<br>database was used. P1-12 is in REVIEW in commit `329f761`; only the<br>owner may mark it DONE. |
| 2026-10-29 | P1-13                          | Added the standalone in-memory mock services app for payments, shipping,<br>ticketing, and loopback-only admin fault controls. Payment operations<br>are idempotent by key and parsed payload; accept-pending flips to<br>confirmed only on its first lookup, while timeout-after-accept stays<br>accepted for reconciliation. Added backend contract tests reading mock<br>fixture data without importing mock code. Mock tests: 36 passed; backend<br>non-database suite: 451 passed from backend and project root. Ruff,<br>strict mypy for backend and mock, import-linter, and diff-check passed.<br>No database or `.env` was used. |
| 2026-11-01 | P1-13 follow-up                | Traced payment behavior configuration 422s to an unused `delay_seconds`<br>field: only `delay` and `timeout_after_accept` accept it, so<br>`accept_pending` must omit it. The generic validation handlers<br>intentionally hide details; Swagger now documents this condition. Added<br>admin regression tests; existing payment tests cover accepted→confirmed<br>and fail/replay state. Mock suite: 44 passed; backend PostgreSQL suite:<br>623 passed on the guarded local test database. Ruff passed. Owner marked<br>P1-13 DONE in tracker.md. No development database was used. |
| 2026-11-05 | P1-14                          | Added payment, shipping and ticketing HTTP clients with strict request<br>validation, typed responses, bounded body reads, safe structured<br>failures, capped retries with injected sleep, and no automatic<br>refund-creation retries. Health checks now call the payment client’s<br>root `/health`. Backend suite: 663 passed from `backend` and project<br>root (19 deprecation warnings each); mock suite: 44 passed (1 warning).<br>Focused client suite: 62 passed. Ruff and strict mypy passed for backend<br>and mock, all 4 import-linter contracts passed, and `git diff --check`<br>passed. End-to-end test ran Uvicorn on a port chosen by the OS, read its<br>startup port from a temporary log file, polled `/health`, and stopped it<br>with terminate/wait/kill cleanup. Tests used the guarded PostgreSQL test<br>database and fixed pytest temp folder `backend/.pytest-tmp`; no<br>development database or `.env` was inspected. P1-14 is in REVIEW, not<br>DONE. |
| 2026-11-05 | P1-15                          | Added the service-only ticket status transition path with a ticket-row<br>lock, stale-status check, existing state-machine enforcement, category<br>and refund-operation guards, and forward-only `updated_at`. Ticket<br>wording now passes through a service helper that delegates unchanged to<br>the domain templates. Backend full suite: 734 passed from `backend` and<br>project root (1 Starlette deprecation warning each); mock suite: 44<br>passed (1 warning). Focused status integration tests: 52 passed;<br>existing ticket/message tests: 37 passed unchanged;<br>wording/source/OpenAPI unit tests: 19 passed. Ruff passed for backend<br>and mock, strict mypy passed (96 backend files and 20 mock files), all 4<br>import-linter contracts passed, and `git diff --check` passed. P1-15 is<br>in REVIEW, not DONE. Tests used the guarded PostgreSQL database; no<br>development database or `.env` was read. |
| 2026-11-05 | P1-15                          | Owner approved the ticket status service design. Implementation and<br>PostgreSQL verification are in progress; no test results recorded yet. |
| 2026-11-06 | P1-16                          | Added the committed OpenAPI snapshot, fresh synthetic schema builder,<br>one-way updater, exact operation and request-contract checks, and<br>in-memory drift tests. Updated one existing schema assertion for the<br>approved `{ticket_id}` placeholder. For an intentional API change, run<br>`..\.venv\Scripts\python.exe -m scripts.update_openapi_snapshot` from<br>`backend` and commit the snapshot with the API change. Backend full<br>suites passed: 754 from `backend` and 754 from the project root, one<br>Starlette warning each; mock suite passed: 44 (one warning). Ruff,<br>strict mypy, import-linter, and diff-check passed. P1-16 is in REVIEW,<br>not DONE. |
| 2026-11-07 | P1-17                          | Added shared guarded database checks, the synthetic Phase 1 walkthrough,<br>a guarded integration test, unsafe-target refusal test, and production<br>import-boundary test. Walkthrough passed all 8 steps in 11.2 seconds.<br>Backend full suites: 757 passed from `backend` and root (1 Starlette<br>deprecation warning each); mock suite: 44 passed (1 warning). Ruff,<br>strict mypy for backend and mock, all 4 import-linter contracts, and<br>diff-check passed. Failures and fixes are recorded in<br>`docs/system-failures.md`. Owner marked P1-17 Done on 2026-11-08. |
| 2026-11-08 | P0-8                           | Saved the provided 12-screen board as `docs/design-board.png` in commit<br>`09f37e2`. Updated only design.md sections 3 and 6.3 with the approved<br>blush palette, Source Serif 4 headings, Inter body, separate<br>customer/reviewer sidebars, Reviewer Portal header, in-transit Info<br>color, and contrast ratios. Muted text on active-nav blush is below AA,<br>so use secondary or primary-700 there; all other listed normal-text,<br>status-chip, and primary-button pairs pass AA. `git diff --check`<br>passed. P0-8 is in REVIEW, not DONE. |
| 2026-11-08 | P1-F1                          | Implemented the scaffold files, strict TypeScript config, placeholder<br>routes and shell, token CSS, Vite `/api` proxy, lint rules and<br>smoke/quality tests. Node 26.13.0 and npm 11.20.0 are active. npm<br>produced a partial install; registry fetches stalled/failed,<br>shared-cache access returned Windows EPERM, and resulting<br>lint/typecheck/test/build checks failed due to missing/corrupt packages.<br>`npm audit` could not reach its advisory endpoint. No dev server was<br>started. P1-F1 remains IN_PROGRESS pending a clean `npm ci`, audit and<br>passing checks. |
| 2026-11-09 | P1-F1 review update            | The owner completed npm ci. Fixed TypeScript’s missing Node ambient<br>types, moved route metadata to avoid the React Fast Refresh mixed-export<br>warning, and fixed test source-path resolution and cleanup. `npm run<br>typecheck`, `npm run lint`, `npm run test` (14 passed), `npm run build`,<br>and `git diff --check` all passed. `npm audit` still did not complete<br>because npm’s registry advisory endpoint returned an error; this is<br>recorded as incomplete, not passed. Dev server was not started per<br>instruction. P1-F1 is in REVIEW; owner decides Done. Standard frontend<br>commands from `frontend/`: `npm ci --ignore-scripts --no-audit`, `npm<br>audit`, `npm run lint`, `npm run typecheck`, `npm run test`, `npm run<br>build`, and owner-run `npm run dev` (binds to `127.0.0.1:5173`). |
| 2026-11-09 | P1-F1 review                   | Corrected app TypeScript ambient types and test setup, then verified<br>typecheck, lint, 14 Vitest tests, build, and diff-check. npm audit<br>remained incomplete due registry advisory endpoint error. No server was<br>started; P1-F1 is in REVIEW. |
| 2026-11-09 | P1-F2 start                    | Compared the P1-F2 request with the committed OpenAPI schema and backend<br>ticket route. The schema and backend accept one ticket status filter;<br>owner confirmed the frontend should follow that contract and consider<br>multi-status filtering in a future backend update. `ErrorDetail`<br>contains only `code` and `message`, with no field-level details. The<br>previously considered `openapi-typescript@7.13.0` was incompatible with<br>the pinned TypeScript 6.0.3; owner later approved<br>`@hey-api/openapi-ts@0.99.0` instead. |
| 2026-11-09 | P1-F2 install attempt          | Ran standard `npm install --save-dev --save-exact<br>@hey-api/openapi-ts@0.99.0 --no-audit<br>--registry=https://registry.npmjs.org --cache .npm-cache-p1-f1`. npm<br>failed with EACCES while fetching the package metadata. No package<br>versions, lockfile, or frontend source files changed; no peer override<br>was used. P1-F2 remains BLOCKED until this process can access the<br>registry. |
| 2026-11-09 | P1-F2                          | Owner installed the approved exact generator through PowerShell. Added a<br>repeatable `npm run generate:api` command, which reads the committed<br>backend snapshot and creates only `src/api/generated/index.ts` and<br>`types.gen.ts`; rerunning produced identical output. Added typed API<br>requests, errors, TanStack Query hooks, cancellation/cache clearing on<br>logout, cache clearing after login, and safe evidence object URLs. Error<br>schema contains only `code` and `message`, so form field errors are<br>typed as absent; no input values are echoed. The ticket-list request<br>follows the backend contract with one optional status filter. TypeScript<br>6.0.3 typecheck, lint, 24 Vitest tests, and build passed. P1-F2 is<br>REVIEW; owner decides Done. |
| 2026-11-09 | P1-F2 manual live-check helper | Added temporary development-only route `/__dev/auth-check` for owner-run<br>live cookie/ownership verification. It reuses `useLogin`, `useLogout`,<br>TanStack Query, and the typed `listOrders` client; password inputs<br>remain in component memory and are cleared after submit. Typecheck,<br>lint, 24 tests, build, and a production-bundle scan passed. Remove it<br>after use by deleting `frontend/src/dev/ManualAuthCheck.tsx` and<br>removing the `DevelopmentAuthCheck` lazy import constant plus its<br>conditional route from `frontend/src/app/router.tsx`. No live services,<br>database, or `.env` were accessed by the tool. |
| 2026-11-10 | P1-F2 finalization             | Owner confirmed the temporary live-check helper had been tested. Removed<br>`frontend/src/dev/ManualAuthCheck.tsx` and its development-only router<br>import and route. Typecheck, lint, 24 tests, build, and `git diff<br>--check` passed. Node is v26.13.0; `engines` is `26.x`. `npm audit<br>--registry=https://registry.npmjs.org` did not complete because the<br>registry advisory endpoint returned an error. P1-F2 remains REVIEW, not<br>DONE. |
| 2026-11-10 | P1-F3                          | Added the login screen, `useMe` session gate, safe same-origin return<br>targets, customer/reviewer route guards, role-specific responsive shell,<br>drawer focus handling, error retry panel and accessible shared controls.<br>The login uses the existing cookie API and hooks; it stores no password<br>or token in browser storage. Conversation History links to<br>`/complaints`, the same V1 view as My Complaints; reviewer All Tickets<br>and Policies are disabled until later. Shared components: `AppShell`,<br>`Header` (including the user menu and original inline robot mark),<br>`Sidebar`, `SessionSkeleton`, `EmptyState`, `ErrorPanel`, `Button` and<br>`TextField`. No dependencies were added. Final lint and strict<br>TypeScript typecheck passed; 44 tests across 4 files and production<br>build passed. During installation, Windows returned `EPERM` unlinking<br>the Rolldown native binary; stopping Node processes, removing<br>`node_modules`, and adding the project to the antivirus exclusion<br>allowed the owner to complete `npm ci`. `npm audit<br>--registry=https://registry.npmjs.org` did not complete because the<br>registry advisory endpoint errored; it is not counted as passed. No dev<br>server, `.env` or database was accessed. P1-F3 is REVIEW, not DONE. |
| 2026-11-10 | P1-F4                          | Added `StatusChip` with an exhaustive `Record<TicketStatus, ...>` map<br>and a typed runtime status list, plus `ShipmentChip`, `MoneyText`,<br>`DateText`, `Card`, `Tabs`, `DataTable`, `Pagination`,<br>`ToastProvider`/`useToast` and `ConfirmDialog`. Toast provider is<br>mounted once inside `AppShell`, around its shell and route content.<br>Amount formatting accepts only safe non-negative integer paise and<br>splits rupees/paise with integer operations. Date formatting requires an<br>explicit timezone and uses `Asia/Kolkata`. Tests cover all 12 generated<br>ticket statuses, shipment colors/fallback, amount examples and invalid<br>values, UTC-to-Kolkata next-day conversion, escaped untrusted text,<br>table semantics, tab arrow keys, toast timing/hover, and dialog<br>focus/Escape behavior. No dependency or lockfile changes. Lint, strict<br>typecheck and 74 tests across 5 files passed. Build includes a scanner<br>that checks production output for the dev gallery marker and route; it<br>passed. A local-only `/dev/components` route is in the uncommitted<br>router edit and loads an ignored `ComponentsGallery.local.tsx`; the<br>committed router remains free of that import. No `.env` or database was<br>accessed. P1-F4 is REVIEW, not DONE. |
| 2026-11-11 | P2-0                           | Added `backend/scripts/provider_spike.py` and a pending<br>`docs/provider-spike.md` report. The script loads secrets through<br>`Settings`, sends eight synthetic complaint texts and synthetic policy<br>passages/queries only, validates outputs and read-tool arguments<br>locally, never executes tools, and writes aggregate metrics only.<br>Checked official Groq chat, structured-output, tool-use, model/pricing<br>and rate-limit docs plus NVIDIA embedding API/model docs. Ruff, strict<br>mypy for the script, and Python compilation passed. No provider call was<br>made; no `.env` was opened. Owner-run command from the project root:<br>`Push-Location backend; try { & ..\.venv\Scripts\python.exe -m<br>scripts.provider_spike } finally { Pop-Location }`. Measurements and<br>final provider recommendation remain pending owner execution. |
| 2026-11-11 | P2-0 candidate update          | The owner specified Groq `openai/gpt-oss-20b`, `openai/gpt-oss-120b`,<br>and `llama-3.3-70b-versatile`; NVIDIA `nvidia/nv-embedqa-e5-v5`,<br>`nvidia/llama-3.2-nv-embedqa-1b-v2`, and `nvidia/nemotron-3-embed-1b`.<br>The harness probes strict JSON support per Groq model, falls back to<br>JSON-object validation if strict mode is rejected, tests read-only tool<br>selection separately, and continues on unavailable/rate-limited<br>candidates. NVIDIA uses documented query/passage input types and reports<br>each query's top passage. A prior run of the first harness revision had<br>no configured model names and sent no provider requests; the candidate<br>list is now explicit. |
| 2026-11-11 | P2-0 candidate validation      | Ruff, strict mypy for the standalone script, Python compilation, all 4<br>import-linter contracts, and `git diff --check` passed. No provider<br>requests were sent by the coding agent. The owner-run candidate results<br>are pending. |
| 2026-11-11 | P2-0 sanitized follow-up       | The earlier owner summary only retained coarse `request error` labels,<br>so HTTP statuses and provider codes/messages were not available; no<br>provider retry was made. Updated the owner-run harness to record<br>redacted failure diagnostics, check Groq's account-visible model list,<br>and run plain, JSON, schema best-effort, schema strict, and separate<br>tool probes. Recorded the approved Nemotron embedding choice: 2048<br>dimensions, `query`/`passage`, 4096-token API maximum. Groq remains<br>pending. No `.env` was opened and no provider calls were made by the<br>coding agent. |
| 2026-11-11 | P2-0 latest Groq candidate     | Owner-run results: GPT-OSS 20B/120B had low valid rates and repeated<br>HTTP 429 rate limits; `llama-3.3-70b-versatile` was absent from the<br>key-visible model list. NVIDIA's two older candidates returned HTTP 410<br>and will not be retried. Per owner instruction, set `.env.example`<br>`LLM_MODEL` to `qwen/qwen3.8-27b` and added it to the next synthetic<br>candidate run. Official Groq docs mark Qwen 3.8 as Preview; key access<br>and its synthetic checks remain unverified. The actual `.env` was not<br>read or changed. |
| 2026-11-11 | P2-0 paced Groq follow-up      | Updated the owner-run harness to invoke one model per run (Qwen 3.8<br>first, then GPT-OSS 20B), use five synthetic cases per classification<br>layer, pace requests by 3 seconds by default, stop on 429 and wait for<br>retry-after, and print only numeric RPD/TPM remaining/reset<br>measurements. Qwen receives documented instruct/sampling parameters;<br>GPT-OSS receives documented reasoning settings. Parser now extracts JSON<br>despite markdown fences or surrounding reasoning text; synthetic<br>parser/header checks passed. Results await owner execution and approval.<br>No provider calls or `.env` access by the coding agent. |
| 2026-11-13 | P2-0 owner result              | Owner supplied the final minimal Groq result: GPT-OSS 20B strict schema<br>accepted; 5/5 outputs passed Pydantic validation and 4/5 categories<br>matched; the separate read-tool call was correct. No 429 occurred; the<br>sample showed 993 requests/day remaining and 7,565–7,739 tokens/minute.<br>NVIDIA Nemotron 3 Embed 1B remains selected at 2048 dimensions,<br>query/passage, 4096-token API input maximum, and 5/5 expected top<br>passages. P2-0 moved to REVIEW. |
| 2026-11-13 | P2-1 hybrid retrieval        | Added `clients/embedding_client.py`, query-only retrieval repository<br>functions, version/category-scoped hybrid retrieval, and safe re-run<br>embedding ingestion. Chunk batches contain 8 passages, with at least<br>3 seconds between request starts; query embeddings use `query`, passages<br>use `passage`. RRF uses `RRF_K=60` and returns at most 5 passages with<br>document/version/section citations. Damaged-item lookup also includes<br>`exceptions-human-review`. Missing embeddings or provider/vector errors<br>produce a keyword-only result marker. Stubbed provider tests only; no live<br>API request or ingestion. Full backend: 783 passed, 4 warnings; Ruff,<br>strict mypy, import-linter and diff-check passed. P2-1 is REVIEW, not DONE. |
| 2026-11-10 | P1-10b                         | Added repeated, enum-validated `status` filters to `GET /tickets`,<br>capped at 12 raw values and deduplicated before the service call. The<br>repository applies the set filter and customer ownership together for<br>both rows and total; ordering and paging are unchanged. Guarded<br>PostgreSQL full suite passed: 763 from backend and 763 from project<br>root, one Starlette deprecation warning each. Ruff and strict mypy<br>passed; all four import-linter contracts passed. The initial command<br>used a backend-local venv path and attempted to invoke import-linter as<br>a Python module; reruns used the project-root venv and<br>`lint-imports.exe`. No dev database or `.env` was read. P1-10b is<br>REVIEW, not DONE. |
| 2026-11-10 | P1-12b                         | Added customer-owned `GET /tickets/{ticket_id}/evidence` returning only<br>public metadata columns, oldest-first with limit 50/max 100 and offset;<br>added ownership, paging, privacy, role and auth integration tests;<br>operation id `listEvidence` and OpenAPI snapshot updated.<br>Non-integration backend suite: 531 passed from backend and root, 236<br>integration tests deselected, 1 Starlette warning; Ruff, strict mypy and<br>all 4 import-linter contracts passed. Guarded PostgreSQL tests were not<br>run because the fixture loads `.env`, prohibited for this task.<br>Generated frontend API types were committed separately; P1-12b is REVIEW<br>pending guarded PostgreSQL verification. |

## P1-F3 route map and behavior

| Route                                                                 | Access         | Behavior                                                              |
| --------------------------------------------------------------------- | -------------- | --------------------------------------------------------------------- |
| `/login`                                                              | Signed out     | Login screen; signed-in users go to their role home or a validated<br>same-role remembered destination. |
| `/`, `/orders`, `/orders/:orderId`, `/complaints/new`, `/complaints`,<br>`/complaints/:id` | Customer       | Customer shell and route placeholder.                                 |
| `/reviewer`, `/reviewer/:approvalId`                                  | Reviewer       | Reviewer shell and route placeholder.                                 |
| Unknown path                                                          | Signed-in user | Not-found view inside that user’s shell; signed-out users are sent to<br>login. |

At app start, `useMe` calls `/auth/me`. A 401 means signed out. A longer-than-300ms request shows a skeleton; a network or service error shows a friendly retry panel. A later 401 cancels requests, clears the query cache and returns to login. Route checks are usability only; the backend continues to enforce access. Remembered targets are restricted to same-origin paths in this route map and then checked against the signed-in role.

## 14. P1-13 implementation note

- Admin fault-control routes accept loopback requests only, and the mock app should bind to `127.0.0.1`. **Phase 6 Docker work needs an explicit setting/configuration to preserve this local-only boundary.**

## 13. P1-11 doc patch proposal and open question

- **Doc patch proposal:** Specify whether a customer message on a closed or resolved ticket should reopen it, start/resume a workflow, or remain conversation-only. P1-11 stores and returns the message without changing ticket status or starting work.
- **Open Phase 2 question:** What should a customer message on a closed or resolved ticket do? Keep behavior conversation-only unless the owner approves a later rule.

## P1-F5 route and data map

| Route              | Screen                | API data and behavior                                                   |
| ------------------ | --------------------- | ----------------------------------------------------------------------- |
| `/`                | Dashboard             | `listOrders` total and paged rows; filtered `listTickets` server totals<br>for open/resolved; recent orders and complaints. |
| `/orders`          | My orders             | Customer-scoped `listOrders`, server total and pagination.              |
| `/orders/:orderId` | Order details         | `getOrder`; API item amounts and stored shipment values are displayed<br>without local money calculations. |
| `/complaints/new`  | Create complaint      | Customer orders for selection; `useCreateTicket`; temporary plain form<br>until the Phase 2 chat. |
| `/complaints`      | My complaints/history | One server query per tab. Open = received, investigating,<br>needs_information, awaiting_review, processing, being_checked, waiting;<br>Awaiting review = awaiting_review; Resolved = resolved. |
| `/complaints/:id`  | Ticket details        | Ticket detail, saved messages, upload response and evidence count.<br>Timeline stays empty because there is no events endpoint. |

P1-12b adds an ownership-checked evidence metadata list. The ticket screen shows server-provided photo names, type, size and timestamp after refresh, and downloads each photo through the safe Blob helper. Object URLs are revoked when each preview unmounts. The active policy's size limit is not exposed to the frontend, so the server remains authoritative and the UI does not invent a numeric limit.

## P1-F5 session record (2026-11-10)

Implemented the customer dashboard, paginated orders/details, complaints tabs, temporary complaint form, and ticket Overview/Chat/Evidence/Timeline tabs using the P1-F2 hooks and P1-F4 components. Complaints tabs use the server's filtered totals; no local counting or money calculation was added. P1-12b now supplies persisted evidence metadata after refresh; each photo downloads through the type-checked Blob helper, with object URLs revoked on unmount. Lint, strict typecheck, Vitest 101 tests across 6 files, production build and gallery-exclusion check passed. P1-F5 remains REVIEW, not DONE. No `.env` or database was accessed.
