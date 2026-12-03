# Memory: Customer Support Resolution Agent

Owner: Gayathri Bura
Purpose of this file: the project's running memory. It records what is finished, what was decided and why, what is still open, and where we are now, so the AI tool can pick up the project in any session without re-asking. Tasks live in tracker.md; rules live in rules.md.

Last updated: 2026-12-03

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
| Current phase | Phase 5 frontend                                                     |
| Code written  | P1 foundations; Phase 2 workflow; Phase 3 approval, refunds and recovery; Phase 4 dataset and evaluation; Phase 5 customer/reviewer screens and shared components |
| Repository    | P5-4 is owner-marked DONE; P5-5 remains REVIEW; P5-6 and P5-7 are REVIEW; P5-6b through P5-6e remain TODO |
| Current focus | P5-7 accessibility is REVIEW, awaiting owner review |
| Blocked on    | None                                                                   |

## 3. What is finished so far

| Deliverable                                          | Version                                         | State                                                | Notes                                                                  |
| ---------------------------------------------------- | ----------------------------------------------- | ---------------------------------------------------- | ---------------------------------------------------------------------- |
| Project understanding guide (editable doc in Claude) | 1.0                                             | Done                                                 | Plain-language guide: flow, stack, concepts, phase plan, how to use AI<br>tools safely |
| prd.md                                               | 1.3 (file named prd_v3.md in this conversation) | Done, pending owner confirmation of assumptions      | Business rules R1 to R15, requirements FR-1 to FR-71, status mapping,<br>API list, tests 1 to 33 |
| architecture.md                                      | 1.0                                             | Done, pending owner confirmation of proposed choices | Stack, folder layout, layers, workflow graph, database, API flows,<br>refund execution |
| design.md                                            | 1.0                                             | P0-8 Done                                            | Approved blush and maroon tokens, contrast checks, 12 screens, minimal<br>motion catalog |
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
| D-42 | P2-2 uses Groq `openai/gpt-oss-20b`. Each run has its own budget object<br>and at most 8 model attempts (higher configuration values are clamped);<br>output is capped at 2,000 tokens. The process token pacer estimates<br>request tokens then reconciles actual usage; its configured ceiling is<br>8,000 tokens/minute. `MAX_RETRIES` defaults to 2 (existing hard ceiling 3);<br>`LLM_MAX_RETRY_AFTER_SECONDS` defaults to 30. Daily exhaustion is read<br>from provider headers, and free-tier cost is reported as not priced. The<br>only `agents/` module permitted to import `httpx` is<br>`app.agents.llm_client`; R3 remains in force. | 2026-11-13 | Owner-approved P2-2 implementation plan |
| D-43 | P2-3 supplies seven read tools and `post_ticket_message` only.<br>`update_ticket`, `create_refund_proposal`, and<br>`execute_approved_refund` are absent from agent tools. Agent messages are<br>text-only with a fixed agent sender; workflow code builds cards from<br>verified data in P2-9. `get_payment_status` returns a typed unavailable<br>result until a verified payment-status source exists. | 2026-11-13 | Owner-approved P2-3 decisions |
| D-44 | Structured model outputs use Pydantic schemas with closed category, confidence and action enums; all fields are required and extra properties are forbidden. Draft proposals contain action, reason, evidence/policy references and missing information, never amount. One repair sends only sanitized validation codes and schema, shares the same per-run call budget, and ends in a reason-coded typed error if invalid or unaffordable. | 2026-11-13 | Owner-approved P2-4 plan |
| D-45 | P2-6 is read-only: its investigation allowlist excludes `post_ticket_message`, which remains registered for the later customer conversation flow. Code supplies eligibility and amount before the agent; non-eligible results skip model calls. Eligible runs have a maximum of 3 tool rounds via `MAX_AGENT_TOOL_ROUNDS` and the existing 8-call per-run budget. Draft actions and evidence/policy references are checked against the outcome and verified facts/citations. The agent returns typed results only; P2-7 owns routing and Phase 3 owns proposal persistence. | 2026-11-13 | Owner-approved P2-6 plan |
| D-46 | P2-7 routes by the PRD 7.8 outcome table. The customer's category remains authoritative and classifier mismatch/mixed-issue data is retained for audit. Graph handlers cannot alter code-set identity, ticket/order, policy date, category or run-id context. The configured `max_workflow_steps` value caps node execution. `run_id` is the checkpointer thread id; saver tables use the `langgraph` search path. The Alembic downgrade intentionally retains checkpoint history. Proposal-save and approval nodes are no-write Phase 3 stubs. | 2026-11-14 | P2-7 implementation within approved plan |
| D-47 | P2-8 runner uses an injected executor; production node composition is deferred until handlers exist. `WORKFLOW_MAX_REQUEST_TIME_SECONDS` defaults to 10: a long run continues and the request returns its current status and run id. Start/resume/recovery are separate from HTTP routes, use the same run/thread id, and owner-scope polling. PostgreSQL advisory claims prevent duplicate recovery; customer-info and approval waits are not recovered. The Phase 3 stub marks `phase3_stub` and waits for approval while the ticket remains `investigating`. | 2026-11-15 | Owner-approved P2-8 injected-executor decision |
| D-48 | P2-9 saves code-built chat cards through the message service with fixed sender role and closed Pydantic payloads. A Phase 2 refund draft card uses only the code-computed amount, shows the ticket's `investigating` state and the `customer_status_message` investigating template, and never says awaiting approval because no proposal is saved. Damaged-item description evidence is derived from the customer's first message, keeps its source message id, and treats text as untrusted; under 20 trimmed characters is insufficient and returns NEEDS_INFORMATION. A customer reply may supply the description. | 2026-11-15 | Owner-approved P2-9 decisions |
| D-49 | P2-9 part (a) adds nullable `ticket_evidence.source_message_id` for a message-backed description and nullable unique `messages.workflow_key` for retry-safe workflow cards. These fields are internal; existing message and evidence API responses do not expose them, so the OpenAPI snapshot and generated types do not change. | 2026-11-15 | P2-9 part (a) implementation |
| D-50 | P2-9 part (b) proposal: replace the hardcoded `DAMAGE_DESCRIPTION_MINIMUM_CHARACTERS = 20` with a positive integer rule parameter in each applicable policy version, then validate and use the selected policy's value. This is a proposal only; code and spec files remain unchanged until separately approved. | 2026-11-15 | P2-9b follow-up |
| D-51 | P3-2 accepts decisions only from a database-loaded reviewer who is not the ticket's customer, revalidates the immutable proposal and current eligibility with the code clock, and records decisions under a row lock. Approval leaves the ticket `awaiting_review` until a refund operation exists; only the persisted approved decision can resume the same workflow thread. Expired approvals are reissued once per old approval. | 2026-11-20 | Owner-approved P3-2 plan |
| D-52 | P3-3b allows a reviewer to download photo evidence only when the ticket currently appears in a reviewer queue tab; the evidence and ticket are checked together on every download. Customers continue through the shared ownership guard, so foreign and missing evidence remain the same 404. Upload and evidence-list access remain customer-only. | 2026-11-21 | P3-3b implementation |
| D-53 | Backend tests build the app through one shared helper that injects synthetic health by default. If a test explicitly requests a database health probe, the helper validates and uses only the guarded local test database URL; a source scan catches direct app-factory calls elsewhere in tests. | 2026-11-23 | Owner-approved P3-13 plan |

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
- Phase 3 decision: reviewer access to ticket and order customer routes remains open. P3-3b permits evidence downloads only for tickets currently visible in a reviewer queue; upload and evidence-list routes remain customer-only.
- P1-10 documentation proposal: clarify that a repeated ticket submission creates a separate ticket in V1; submission idempotency is not implemented.
- P1-10 documentation proposal: update `docs/architecture.md` order-read flow to say P1-10 returns stored shipment status and estimated-delivery fields; live shipping-service reads are a later integration decision.
- P1-14 documentation proposal for Phase 3: document how provider statuses map to internal refund-operation states and how accepted or uncertain outcomes are looked up and reconciled; a provider acceptance is not a successful refund.
- P1-14 documentation proposal for Phase 6: document Docker service URLs for payment, shipping and ticketing, including service hostnames and health checks.
- P1-15 doc patch proposal: order-status tickets may use only `received`, `investigating`, `needs_information`, `escalated`, and `resolved`; `waiting` and all refund-related statuses are forbidden.
- P1-15 open Phase 2 question: where is the customer-visible detail for `needs_information`, `not_eligible`, and `waiting` stored and verified?
- P1-15 Phase 2 note: replace the trusted `verified_answer_delivered` flag for order-status resolution with a check for a saved agent message.
- P1-15 Phase 3 note: status guards read refund operations without locking them; define a consistent lock order with the refund service before both services can update these records concurrently.
- P1-15 documentation proposals: approval checks for `awaiting_review` and `not_approved` wait for the approval service; status-change audit events wait for P3-7; ticketing-service status push is a separate Phase 3 action (FR-41); retry after a failed refund remains undefined.
- P3-10 doc patch proposal (owner-approved): the 4,000-character reviewer reason limit is currently enforced by `ReviewerDecisionRequest.reason` in the API schema. Propose updating `docs/prd.md` section 14.1 from “Approve or reject; body has `decision` and `reason` (required on reject)” to “Approve or reject; body has `decision` and `reason` (required on reject; maximum 4,000 characters).” No spec change made.
- P1-17 note: Demo C proves same-key replay retains the provider reference and a lookup returns the one operation associated with that key. The mock has no process-wide operation-count endpoint, so the walkthrough does not claim a global count.
- P2-2 rules patch proposal (owner approval pending): R2: “Respect the layers. Routers contain no business logic; services hold business rules; `db/repositories` hold queries only. External HTTP calls live in `clients/`, except the Groq provider call, which lives only in `app/agents/llm_client.py`; `domain/` is pure logic with no I/O.” R8: “External calls go through the provider adapter assigned by architecture: mock, shipping, payment and embedding calls use `clients/`; Groq calls go only through `app/agents/llm_client.py`. Every call has a timeout and structured typed errors.” L1: “One LLM wrapper. All model calls go through `app/agents/llm_client.py` with a per-call timeout, bounded 429 retries, a per-run attempt limit and token-usage logging; free-tier cost is recorded as not priced. This exact module is the only module under `agents/` allowed to import `httpx`.” Import-linter note: “Keep the `agents cannot reach protected layers` contract unchanged. The `external HTTP is contained in clients` contract keeps `app.agents` in its source modules and ignores exactly `app.agents.llm_client -> httpx`; do not use wildcards. A test adds a temporary different `app.agents` module importing `httpx` and proves the contract fails.”

## 8. Session log

| Date       | Task  | Result                                                                   |
| ---------- | ----- | ------------------------------------------------------------------------ |
| 2026-10-26 | P1-8  | Added auth endpoints, database-loaded role guards, fixed HS256 JWT<br>validation, secure-configurable httpOnly cookie, structured errors, and<br>guarded auth integration tests. PostgreSQL integration suite passed: 84<br>tests. Full suite passed: 515 tests from backend and project root; each<br>reported one Starlette/httpx deprecation warning. Ruff, strict mypy,<br>import-linter, and `git diff --check` passed. Test DB was local<br>`csra_test`; `.env` was not read. P1-8 is in REVIEW, not DONE. |
| 2026-10-26 | P1-9  | Added shared customer ownership queries/services for orders, tickets,<br>evidence, and messages; a per-request customer-profile dependency; fixed<br>non-disclosing 404s; and eligibility-loader integration through the<br>shared service. Test settings supplied the guarded local PostgreSQL test<br>target without putting its URL in commands or output. Full suite: 535<br>passed from backend and root (1 Starlette/httpx warning each); Ruff<br>`check .`, mypy, import-linter, and `git diff --check` passed. P1-9 is<br>in REVIEW, not DONE. |
| 2026-10-27 | P1-10 | Added customer-only order and ticket reads, ticket creation with the<br>first customer message in one transaction, fixed-clock timestamps,<br>numeric display-ID allocation and narrow collision retries. Guarded<br>PostgreSQL tests cover ownership, customer-only totals, validation,<br>rollback and retry behavior. Both full suites passed: 549 tests each,<br>with 7 framework warnings each; Ruff, strict mypy, import-linter and<br>diff-check passed. Timestamp-format and test-count corrections are<br>recorded in `docs/system-failures.md`. P1-10 is in REVIEW, not DONE. |
| 2026-11-27 | P4-5 | Added aligned per-return enum-only refund and provider status groups and confirmed counts. Owner's fresh run passed 54/60 (43/48 tuning, 11/12 held-out); the same six cases failed. EV-IR-08 is now determinable and is not a duplicate (failed+succeeded; rejected+confirmed). Canonical ignored metrics report regenerated. Focused tests: 62 passed (22 writer, 29 runner, 11 metrics); Ruff, strict mypy (194 files), all 4 import-linter contracts passed. No app changes. P4-5 is REVIEW. |
| 2026-12-02 | P5-6 | Added catalog motion for the active Timeline ring, pathname route fade, newly uploaded photo thumbnail, sidebar active-link cross-fade, and reviewer decision banner. Reduced-motion coverage is checked across all frontend stylesheets; the deliberate uncovered fixture was detected, then the app scan passed with no exceptions. Ticket loading and loaded states are tested so the skeleton group and active ring never coexist. Added P5-6b–P5-6e as TODO blockers. Full frontend suite: 242 passed across 12 files; lint, typecheck, production build/gallery check and diff-check passed. No new dependencies or spec edits. P5-6 is REVIEW, not DONE. |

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

Collected doc patch proposals for P0-7: `ticket_notes` table reference; confirmed Groq/NVIDIA and project-local pip setup; PRD 11.5 run status correction; approved ticket/run transitions; failed-refund retry remains undefined; order shipment fields and stored-shipment behavior; duplicate-before-amount check and ticket creation time as damage report time; repeated ticket submissions create separate tickets; V1 messages on closed tickets remain conversation-only pending a Phase 2 rule; V1 login has no rate limit/lockout and later Origin/CSRF protection; reviewer access to order and customer-ticket routes remains a Phase 3 decision; reviewer evidence downloads are allowed only for tickets currently visible in the queue (P3-3b); provider-state mapping and reconciliation are Phase 3, and service URLs/health checks are a Phase 6 Docker decision; P1-15 order-status allowed statuses, customer-visible detail storage question, saved-agent-message resolution check, approval guards, status audit events, ticketing push, and consistent refund/status lock order.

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
| 2026-11-08 | P0-8                           | Saved the provided 12-screen board as `docs/design-board.png` in commit<br>`09f37e2`. Updated only design.md sections 3 and 6.3 with the approved<br>blush palette, Source Serif 4 headings, Inter body, separate<br>customer/reviewer sidebars, Reviewer Portal header, in-transit Info<br>color, and contrast ratios. Muted text on active-nav blush is below AA,<br>so use secondary or primary-700 there; all other listed normal-text,<br>status-chip, and primary-button pairs pass AA. `git diff --check`<br>passed. P0-8 is Done. |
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
| 2026-11-13 | P2-2 LLM client               | Added `app/agents/llm_client.py` using `httpx` with no new dependency.<br>Strict Pydantic output and typed tool calls use separate request bodies.<br>Each run has its own 8-attempt cap; max output is 2,000 tokens, the<br>process-shared pacer estimates tokens then reconciles provider usage at<br>an 8,000 TPM ceiling. `MAX_RETRIES` defaults to 2 (hard ceiling 3);<br>timeout covers pacing, network and retry waits and is never retried.<br>`Retry-After` waits cap at 30 seconds; daily and per-minute limits have<br>separate typed failures. Logs contain token counts only; cost is marked<br>not priced for the free tier. Stubbed focused tests: 47 passed. Full<br>backend suite: 811 passed, 4 warnings; Ruff, strict mypy, all 4<br>import-linter contracts and diff-check passed. P2-2 is REVIEW, not DONE;<br>no live API call or `.env` read. |

| 2026-11-13 | P2-3 typed tools             | Added frozen code-built run context and service-backed read tools for<br>order, return, payment status, refund status, policy, current ticket and<br>current ticket messages. `post_ticket_message` saves text only as agent;<br>sender is fixed and card fields do not exist in its schema. Foreign order<br>checks produce the same not-found result. Payment status is typed as<br>unavailable until a verified source exists. `update_ticket`, proposal<br>creation and refund execution are not exposed. Focused tests: 23 passed;<br>full backend: 834 passed, 4 warnings. Ruff, strict mypy, all four<br>import-linter contracts and `git diff --check` passed. P2-3 is REVIEW,<br>not DONE. |
| 2026-11-13 | P2-5 classifier             | Added advisory classification with prompt version `classifier.v1`.<br>Customer category is a starting point; returned mismatches never route.<br>Message content appears only in a delimited untrusted user message.<br>`mixed_issue` is required and additive. Stubbed classifier/schema tests:<br>39 passed. Full backend: 852 passed, 4 warnings; Ruff, strict mypy and<br>all four import-linter contracts passed. P2-5 is REVIEW, not DONE. |
| 2026-11-13 | P2-6 single-agent baseline  | Added `agents/single_agent.py` with versioned prompt `single-agent.v1`.<br>The agent uses only passed read-only tool objects; `post_ticket_message`<br>remains registered but is not in its allowlist. Code-computed eligibility<br>and amount are authoritative; non-eligible results skip all LLM calls.<br>Eligible runs gather untrusted tool data for at most 3 tool rounds, then<br>make one separate structured draft call under the existing 8-call budget.<br>Draft action and citations are checked against verified outcomes/facts;<br>mismatches return typed failures. No proposal is saved and no routing occurs.<br>Stubbed tests; no live API. Full backend: 869 passed, 4 warnings; Ruff,<br>strict mypy and all four import-linter contracts passed. P2-6 is REVIEW,<br>not DONE. |

| 2026-11-14 | P2-7 LangGraph workflow      | Added architecture-shaped typed state, PRD 7.8 routing, classifier mismatch auditing, and guards against handlers changing run identity/ticket/order/policy/category context. Interrupts are side-effect-free; step exhaustion returns a typed stop. Phase 3 proposal-save and approval stubs write nothing. Added Alembic `langgraph` schema and guarded PostgreSQL tests proving saver tables stay out of `app` and a run resumes after saver recreation. Full backend: 885 passed, 3 existing SQLAlchemy deprecation warnings; Ruff, strict mypy, all 4 import-linter contracts and diff-check passed. P2-7 is REVIEW, not DONE. |
| 2026-11-15 | P2-8 runner               | Added start/resume/recovery around an injected workflow executor; the application does not compose production handlers yet. `WORKFLOW_MAX_REQUEST_TIME_SECONDS=10` bounds how long the HTTP request waits; the run continues and can be polled. Resume requires the same ticket-owned run in `waiting_for_customer_info`; recovery uses a database claim, skips customer/approval waits, and records safe failures. Full backend: 895 passed, 3 existing SQLAlchemy deprecation warnings; Ruff, strict mypy, all four import-linter contracts and frontend typecheck passed. P2-8 is REVIEW, not DONE. |
| 2026-11-15 | P2-9 part (a)          | Added typed card payloads/builders for the five approved card kinds, message-service validation and idempotent agent-card insertion. Added a migration linking damage-description evidence to its customer message; text under 20 trimmed characters returns NEEDS_INFORMATION without creating evidence. Tests prove payload closure, verified-order/shipping limitation fields, owner-only reads, card retry idempotency/conflicts, and source-message evidence. Full backend: 907 passed, 3 existing SQLAlchemy deprecation warnings; Ruff, strict mypy, all four import contracts and diff-check passed. Production handlers and end-to-end runner test are part (b), not started. |
| 2026-11-15 | P2-9b note            | Proposed moving the 20-character damage-description minimum into versioned policy rule parameters; proposal only, no code or spec change. Frontend work must define typed payload shapes for each persisted `card_type`; the backend message response currently exposes the payload as a generic object. |
| 2026-11-15 | P2-9 part (b)         | Wired production handlers into the application lifespan and added guarded PostgreSQL end-to-end coverage from ticket creation through run execution and persisted card. Added Kolkata policy-date and migration downgrade/re-upgrade checks. Full backend: 915 passed, 3 existing SQLAlchemy deprecation warnings; Ruff, strict mypy, all four import contracts, and diff-check passed. P2-9 is REVIEW, not DONE. |
| 2026-11-20 | P2-16 and P2-11 | Added the no-retrieved-policy gate and shared synthetic policy-citation fixture. The Phase 2 exit matrix covers 19 cases. Full backend: 933 passed, 3 SQLAlchemy deprecation warnings; Ruff, strict mypy (152 files), all 4 import-linter contracts, and diff-check passed. Commits: `84ff2f2` and `3408fee`; both tasks are REVIEW. |
| 2026-11-20 | P3-2 approval service | Added guarded approval/rejection, expiry reissue, current-facts and proposal revalidation, and database-backed resume of the same LangGraph thread. Approval keeps the customer ticket awaiting review and stops before P3-4; no refund operation is written. Full backend: 961 passed, 3 SQLAlchemy warnings; Ruff, strict mypy (161 files), all 4 import-linter contracts, and diff-check passed. Code commit `c86cf72`; P3-2 is REVIEW. An open question about order-facts snapshots is recorded below. |
| 2026-11-23 | P3-13 safe test app | Added one test helper that injects synthetic health by default, validates the guarded test URL before an explicit database health probe, and is enforced by an AST scan of backend tests. Focused tests: 11 passed; full backend: 1102 passed with 3 existing warnings. Ruff, strict mypy (182 files), all 4 import contracts and diff-check passed. Code commit `c2824a3`; P3-13 is REVIEW. No app code changed. |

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

## P2-13 category type fix (2026-11-16)

The production draft handler now converts the ticket's stored category string to `ComplaintCategory` before calling `run_single_agent`. The agent keeps its enum-typed interface, and the prompt builder can safely read the enum value. Classifier, run-context and retrieval paths already pass the domain enum. The guarded regression reaches tool gathering and finishes in the Phase 3 waiting-for-approval stub with synthetic model/provider clients only. P2-10 remains IN_PROGRESS and its tests remain uncommitted.

Follow-up: one full-suite run returned 401 instead of 404 in `test_evidence_pair_mismatch_missing_file_and_malformed_ids_are_same_404`. It was not reproduced in three full runs; two later runs passed 925 tests each, the test passes alone, and the run excluding P2-10 passed 916. Keep it as an open known issue. If it recurs, check cookie presence and whether the user exists; never log token values. P2-13 is REVIEW; P2-10 is now REVIEW.

## P2-10 prompt-injection tests (2026-11-18)

Added stub-only failure scenarios; no live LLM or `.env` access. Customer and damage text, tool arguments/results, retrieved policy text and path-style upload names are asserted to reach the relevant stub before checking rejection or safe state. Covered forbidden tool attempts, spoofed customer/user/order ids, mixed-issue category mismatch, invented citations, amount changes, model-provided card/sender fields and safe random evidence storage keys. Full backend: 925 passed, 3 SQLAlchemy deprecation warnings. Ruff, strict mypy, all four import-linter contracts and diff-check passed. P2-10 is REVIEW; P2-11 is not started.

## P2-11 seed and PRD contract review (2026-11-18)

Seeded ticket coverage read from `backend/scripts/seed_data.py`: TKT-102 eligible standard return on Day 7; TKT-103 Day 8; TKT-104 inspection pending; TKT-105 inspection failed; TKT-106 inspection unknown; TKT-107 return in transit; TKT-108 unknown return; TKT-109 missing delivery date; TKT-110 damage at 47 hours; TKT-111 damage at exactly 48 hours; TKT-112 damage at 48 hours plus one minute; TKT-113/114/115 order status for processing/in-transit/delivered; TKT-116 no return requested; TKT-117 Bharat's return. Seed has no applicable-policy-missing row and no complete damaged-item description/photo evidence; exit tests must create these only in the guarded test database.

Known workflow gap surfaced before implementation: for order-status tickets, the production handler posts the verified order card and finishes the run but leaves the ticket `investigating`. PRD 11.5 requires `resolved` after verified status is delivered. No application change or P2-11 test has been made pending owner direction. P2-11 is IN_PROGRESS.

## P2-14 order-status completion fix (2026-11-18)

The production answer handler now persists the verified order card first, then calls `ticket_service.change_ticket_status` to transition the ticket from investigating to resolved through the state machine. The fixed card text names the order-record and shipping-service sources. The create/detail/list response uses the saved card text for a resolved order-status ticket. If shipping is unavailable, the limitation is shown and the ticket and run become escalated; they are not marked resolved. Guarded tests cover both outcomes. Full backend: 926 passed, 3 existing SQLAlchemy deprecation warnings; Ruff, strict mypy, and all 4 import-linter contracts passed. P2-11 remains IN_PROGRESS; P2-14 is REVIEW.

## P2-14 and P2-11 follow-up proposals (2026-11-19)

- **Open doc-patch proposal, shipping failure reason code:** PRD 7.8 has no shipping-service-failure reason code. Option A: add a reason code (for example `SHIPPING_UNAVAILABLE`) and specify its use for R11 failures; this changes the PRD reason-code contract and requires coordinated enum, API/workflow, and tests. Option B: confirm no reason code is intended; the existing escalated run/ticket and limitation card remain the full customer-facing result. No spec change is approved or made.
- **P2-11 retrieval diagnosis:** the guarded TKT-102 checkpoint contained no `policy_references`; the test stub consequently returned an eligible `DraftProposal` with empty `policy_refs`. The current agent validator accepts the empty set. Diagnosis and proposed P2-15 are awaiting owner approval; no application change was made.

## P2-15 policy citation validation (2026-11-19)

Added a failing-first unit test showing that an eligible draft with no `policy_refs` was accepted. `run_single_agent` now rejects it with the existing `DRAFT_REFERENCE_UNKNOWN` code; no new code was added. Fifteen focused single-agent tests pass. Empty `evidence_refs` are still accepted because the existing subset validation treats an empty set as valid; this is an open question for the owner under PRD FR-14, and the behavior remains unchanged.

Workflow finding: if the policy version is missing, eligibility returns `ESCALATE/POLICY_NOT_FOUND`. If the version exists but retrieval returns no passages, the production rules node now applies the same escalation before routing to drafting. The existing escalation node supplies the fixed status wording. Focused routing and guarded workflow tests pass. The P2-11 test file covers 19 cases: 16 seeded ticket scenarios, a no-policy case, shipping-down case, and cross-customer denial; all 4 test functions pass. Full backend suite: 929 passed, 4 failed because three prompt-injection cases and the older eligible-run test have fixtures without policy citations, so they now correctly escalate before the model phase. Ruff, strict mypy (152 files), all four import contracts, and diff-check pass. P2-16 remains IN_PROGRESS and uncommitted pending correction of those test fixtures; P2-11 remains IN_PROGRESS and uncommitted. P2-15 is REVIEW.

## Phase 2 walkthrough and P2-16 completion (2026-11-20)

The guarded exit run begins with a seeded ticket and signed-in customer. Code builds the frozen run context, then classification provides advisory data only. Code selects the policy version using the purchase date and category, retrieves passages, and runs the eligibility rules. If the outcome is eligible but retrieval returned no policy passages, the workflow changes it to `ESCALATE/POLICY_NOT_FOUND` before drafting; the existing status-message template builds the escalation card. This path makes no draft call, though the earlier classification call still uses one model-budget call. With citations available, the eligible path gathers supporting facts through read-only tools, validates the draft action and references against code-computed results, and ends at the Phase 3 stub without saving a proposal or refund. Order-status tickets use verified order/shipping data and resolve only after the saved answer card; unavailable shipping escalates. Damaged-item cases require description/photo evidence; test-only setup creates synthetic evidence in the guarded database. The exit matrix also checks that Bharat cannot read Ananya's ticket messages or cards. No live LLM or development database was used.

P2-16 and P2-11 are in REVIEW. Full backend verification: `..\\.venv\\Scripts\\python.exe -m pytest backend\\tests -q --tb=short --basetemp=backend\\.pytest-tmp` — 933 passed, 3 warnings in 390.85s. Ruff passed; strict mypy reported no issues in 152 files; all 4 import-linter contracts passed; `git diff --check` passed. P2-16 commit: `84ff2f2`; P2-11 test-only commit: `3408fee`. No Phase 3 work started.

## P3-1 proposal service (2026-11-20)

P3-1 adds a service that saves the code-validated proposal and its pending approval atomically. The canonical sorted JSON payload includes the verified order id, selected policy version, code-computed amount, currency, action, reason and validated references; expiry is excluded. The SHA-256 hash is stable for the same payload. Replaying the same run returns the existing proposal and approval; a changed payload raises `PROPOSAL_HASH_MISMATCH` and writes nothing. Approval expiry comes from the selected policy's `approval_expiry_hours` and the injected clock. The service flushes the approval before calling `ticket_service` to move the ticket to `awaiting_review`, all in one transaction. The new migration extends the trigger to protect payload, hash, action type, amount and currency; downgrade restores the prior payload/hash-only protection. The existing partial unique approval index rejects a second pending approval for the same proposal.

Validation: full backend `pytest backend\\tests -q --tb=short --basetemp=backend\\.pytest-tmp`: 948 passed, 3 existing SQLAlchemy deprecation warnings. Ruff, strict mypy, all four import-linter contracts and `git diff --check` passed. Commit `cb5ede6`; P3-1 is REVIEW. A full-suite fixture failure was fixed by making the stubbed eligible draft cite the policy reference supplied in verified run data. No live model call or development database was used.

## P3-2 approval service (2026-11-20)

The service checks reviewer role and self-review, locks the approval and its run/ticket/order, requires a pending approval, verifies the saved proposal hash and material fields, selects the current policy version, then reruns eligibility against current return, inspection and balance facts. Expiry uses the policy's `approval_expiry_hours` and the injected clock; an expired row is marked once and one replacement pending approval is inserted in the same transaction. Reject requires a reason and uses `ticket_service` to move the ticket to `not_approved`; approve stores the reviewer decision but leaves the ticket `awaiting_review`. The ticket wording remains "Your refund request is awaiting approval." until P3-4 writes a refund operation. Resume reads the stored approved decision, resumes the original LangGraph thread, and stops at the explicit P3-4 placeholder without creating refund rows. Rejection wording comes from the saved reviewer reason and the fixed status template.

**Open question — proposal order facts:** should the immutable proposal payload also snapshot material order fields such as paid amount, delivery date and order status? Current validation checks the order id, proposal amount/currency and policy version, then reruns eligibility against the current return, inspection and refundable balance. An order snapshot would detect additional order-field changes even when those checks still produce the same outcome, but would enlarge the immutable payload and its hash. No decision or payload change is made.

Validation: guarded PostgreSQL backend suite, 961 passed with 3 existing SQLAlchemy deprecation warnings; Ruff, strict mypy (161 files), all four import-linter contracts and `git diff --check` passed. Commit `c86cf72`; P3-2 is REVIEW, not DONE. No live LLM, development database or `.env` access.

## P3-3 reviewer queue and endpoints (2026-11-21)

The reviewer queue uses one tab-filtered projection for both its count and page. Pending contains pending approvals and unhandled escalations; In progress contains approved items without a succeeded refund operation; Completed contains succeeded refunds and handled escalations; Rejected contains rejected approvals. Order-status tickets plus `not_eligible` and `waiting` tickets are excluded. Flags identify prior expiry, reconciliation, failed refunds, and escalations with their stored reason code. Amounts come from the saved proposal.

Approval details expose the customer display name, order and shipment fields, proposal action and stored amount, policy/evidence references, return facts, evidence metadata, messages, notes and expiry. Escalations use a separate `/tickets/{ticket_id}/review` route keyed by the ticket display id because they have no approval row. Reviewer notes are returned only by reviewer routes; marking handled adds one `handled_manually` note and does not change ticket status. Missing and unavailable reviewer detail records share the same 404. Customers receive 403 on reviewer routes.

The decision endpoint returns the stored decision fields, then resumes the same workflow thread for approval. The Phase 3 placeholder leaves the run `waiting_for_approval` with `phase3_stub` and the ticket `awaiting_review`; no refund operation is created. A guarded integration test confirms this and tests the queue transition using refund-operation rows inserted only by test setup. OpenAPI snapshot and generated frontend types were updated together.

The walkthrough test intermittently hit Windows `WinError 32` while deleting its temporary mock log after all eight steps passed. Cleanup now retries only that sharing violation, with a fixed bound; focused tests cover retry, non-sharing errors and the limit. Full guarded backend suite: 971 passed, 3 existing SQLAlchemy deprecation warnings. Ruff, strict mypy (174 files), all four import-linter contracts, `git diff --check` and frontend typecheck passed. Code commit `da118eb`; P3-3 is REVIEW, not DONE. No live LLM or development database was used.

**Follow-up note:** reviewer detail includes evidence metadata, but the existing evidence download route remains customer-only under the P1-12 decision. Reviewer photo-download access still needs an explicit decision before it is enabled.

## P3-4 refund execution (2026-11-21)

Refund execution reuses P3-2's approval revalidation while locking rows in this order: Order, Ticket, WorkflowRun, ActionProposal, Approval. The service checks refundable balance as paid amount minus succeeded refunds and all reserved-state operations. It creates at most one operation with the stable key `proposal:{proposal_id}`, takes the provider amount only from the saved proposal, and moves the ticket to `processing` through `ticket_service` once the operation exists. The customer sees the fixed `status_messages.py` text for a reserved/submitted refund: “Your refund was approved and is being sent to the payment service.”

The reservation transaction commits before a separate claim changes `reserved` to `submitted`; no transaction stays open during the provider call. A reserved replay dispatches with the same stored key. A submitted operation is not called again in P3-4; P3-5 owns reconciliation. Confirmed provider results become succeeded, accepted/pending remain processing, definite request failures become failed and release the reservation, while unknown outcomes move to pending reconciliation. One redacted audit event stores only the resulting status. Ticket status updates happen independently through `ticket_service`, so a failure to update the ticket does not undo a completed refund. Guarded tests cover concurrency, mock outcomes, replay/key reuse, balance, and ticket-update failure. Backend: 985 passed, 3 existing SQLAlchemy deprecation warnings; Ruff, strict mypy, all 4 import-linter contracts and diff-check passed. Code commit `02a10d3`; P3-4 is REVIEW, not DONE.

## P3-5 reconciliation and startup recovery (2026-11-21)

Recovery asks the payment mock about each stored idempotency key before changing an operation. A submitted operation is retried only after a clear provider not-found, with its existing key and amount. Provider errors leave the ledger unchanged. Confirmed results become succeeded, rejected results become failed and release the reservation, and accepted/pending results remain processing. A provider amount or reference mismatch stays in reconciliation, writes a redacted audit event and escalates the ticket through `ticket_service`.

Policy documents now define `reconciliation_max_age_hours = 24`; the migration records the first reconciliation timestamp and never resets it. Just below 24 hours the refund remains reserved and reconciling. At or beyond 24 hours only the ticket escalates, once; the refund remains reserved and pending reconciliation without a provider answer. Startup recovery reconciles refunds, expires approvals, then resumes eligible runs; each stage is callable independently and failures do not stop later recovery stages. Approval expiry reissue remains replay-safe.

The database migration adds `reconciliation_started_at` and `reconciliation_escalated_at`; downgrade removes those fields and the rule parameter. It keeps the existing vector extension untouched. A bounded retry handles PostgreSQL deadlock SQLSTATE `40P01` only during reconciliation lock acquisition; no payment request is retried by that logic.

Validation: full guarded backend suite 999 passed, 3 existing SQLAlchemy deprecation warnings; Ruff, strict mypy (171 files), all four import-linter contracts and `git diff --check` passed. P3-5 is REVIEW, not DONE. No live payment/LLM call, development database or `.env` access.

**Owner-approved doc-patch proposal:** add `reconciliation_max_age_hours` to the PRD/rule-parameter table, set its default to 24, and define the clock origin as the first transition into reconciliation. It is stored in versioned policy metadata and is not reset on retries. No spec file was edited.

## P3-6 ticket-update retry (2026-11-21)

Once per recovery pass, the service scans succeeded refund operations whose tickets are still processing, being checked, or escalated. Each row is attempted once; a failed ticket is logged safely and does not stop the rest of the batch. This uses existing refund and ticket state; there is no schema change. The retry calls no payment provider and creates no refund operation.

For a non-escalated ticket, the ticket moves to resolved through `ticket_service`, then the customer receives the fixed `status_messages.py` confirmation using the saved `amount_minor`. The message uses the unique key `refund-confirmed:{operation_id}`, so retries cannot add a duplicate. Reconciliation success uses this same path.

If the ticket is escalated, it stays escalated and gets no customer confirmation message. A reviewer-only note says “refund confirmed by the payment service; mark handled”. Its primary key is a deterministic UUID derived from the operation id, using the existing notes table and its approving reviewer as the internal author; no schema change is needed.

Validation: full guarded backend suite 1002 passed, 3 existing SQLAlchemy deprecation warnings; Ruff, strict mypy (171 files), all four import-linter contracts and `git diff --check` passed. P3-6 is REVIEW, not DONE. No development database or `.env` access.

**Open question:** after an escalated refund succeeds and a reviewer marks the case handled, should the ticket remain escalated or be allowed to transition to resolved? Current behavior keeps it escalated as decided for P3-6.
## P3-6b system refund note kind and retry exclusion (2026-11-21)

The database stores note kinds as text guarded by a check constraint. Added `system_refund_confirmed` separately from the two reviewer-created note kinds; reviewer requests still cannot create the system kind. The migration downgrade maps this kind to legacy `note` before restoring the old constraint. A guarded integration test covers downgrade and re-upgrade. Processing refund operations are excluded from succeeded-ticket retry and covered by a regression test. The reviewer response OpenAPI snapshot and generated frontend types include the new response kind.

Focused tests passed (83). The first full-suite run exposed a concurrent reconciliation deadlock while inserting an audit event; P3-5b fixed the lock order. The guarded full backend suite then passed twice (1005 each, 3 existing SQLAlchemy deprecation warnings); Ruff, strict mypy (173 files), all four import contracts, frontend typecheck and diff-check passed. P3-6b code commit: `6c736ff`; P3-5b code commit: `9deec9d`. Both tasks are REVIEW, not DONE. P3-7 has not started.

## P3-5b audit lock ordering (2026-11-21)

Before either refund execution or reconciliation inserts an audit event, it locks rows in this order: Order, Ticket, Run, Proposal, RefundOperation. The Run lock is acquired before the audit row's foreign key can request a lock on `workflow_runs`. The deadlock retry remains a fallback only. The concurrency test passed 20 consecutive runs; the full guarded backend suite passed twice with 1005 tests each.

### P3-5b deterministic lock-order follow-up (2026-11-22)

Added `test_each_audit_write_path_locks_rows_in_the_required_order`, which observes actual repository `FOR UPDATE` calls for refund execution, reconciliation and escalation and asserts the five-row sequence for each. Escalation uses the shared lock helper and rechecks its marker after locking. Full guarded backend suite passed twice (1006 each, 3 existing SQLAlchemy deprecation warnings); Ruff, strict mypy (173 files), all four import contracts and diff-check passed. Commit `4728cae`; P3-5c is REVIEW. P3-7 has not started.

## P3-7 audit timeline (2026-11-22)

Audit events are written through `services/audit_service.py`; repository code only queries. The service allows a small, event-specific set of scalar payload fields, so customer text, tool results, secrets, tokens and provider bodies are never stored. Older rows are filtered with the same allowlist when read. Known event types receive labels from code; an unknown legacy event gets the generic label `Activity recorded` and an empty payload.

The run-events endpoint returns a `total`, defaults to 100 rows, caps pages at 500, starts at offset 0, and orders by event time then id. Customer queries include the run's ticket ownership filter. Reviewer queries require the ticket to be currently queue-visible. An audit writer with full context acquires locks as Order, Ticket, Run, Proposal, RefundOperation; a run without an available ticket context takes only the Run lock. The audit row is inserted in the same database transaction as the state change it describes. The append-only migration adds an update/delete trigger and does not rewrite old rows; the migration test verifies a prior-revision row survives and that downgrade removes the trigger. Tests reset the guarded schema through the migration fixture rather than deleting audit rows.

New audit writers use this ordering: approval decision, proposal save, classification, and tool completion. The workflow nodes call the service through workflow composition; agent modules do not import services. Prompt version is recorded on classification events where available.

W5: The payload allowlist prevents sensitive text from entering the timeline; removing it could expose customer or provider data. The owner filter is part of the database query, and reviewers are checked against the current queue; removing those checks could reveal another customer's events or out-of-queue records. The trigger rejects updates and deletes; removing it would allow historical audit entries to be silently rewritten.

Verification: from `backend`, `..\\.venv\\Scripts\\python.exe -m pytest tests -q --basetemp=.pytest-tmp` passed 1017 tests with 3 existing evidence-query deprecation warnings; Ruff passed; strict mypy reported no issues in 178 source files; all 4 import-linter contracts passed. From `frontend`, `npm run typecheck` passed. The OpenAPI snapshot was regenerated with the backend script, and frontend types with `npm run gen:api`. P3-7 is REVIEW, not DONE.

### P3-7b verification (2026-11-22)

Added a guarded PostgreSQL test that submits synthetic customer text, prompt text, a tool-result object and an unknown field to the audit service, then reads the raw `audit_events.redacted_payload` from PostgreSQL and confirms only the allowlisted category is stored. Added an immediate stub executor test confirming a completed order-status run returns `completed`, `resolved`, and the fixed status text in the ticket-create response. No application code changed. Full backend suite: 1019 passed, 3 existing evidence metadata deprecation warnings; Ruff passed; strict mypy reported no issues in 178 files; all 4 import-linter contracts and `git diff --check` passed. Test commit `da3fe27`; P3-7b is REVIEW, not DONE. P3-8 has not started.

## P3-8 concurrent refund execution checks (2026-11-22)

Added guarded PostgreSQL races using barriers, never sleeps, with each scenario run 20 times. Two 150,000-paise proposals on one synthetic order with a 249,900-paise paid ceiling race; exactly one operation reaches provider dispatch, and the other gets the typed `ApprovalFactsChangedError`. A second 20-run race uses the same return and confirms only one active operation and no provider call for the loser. A third 20-run race puts two different orders at a provider barrier together, proving one order's lock does not block another order's call. The payment stub counts its own calls under a lock. Synthetic orders clone the seeded Ananya order's dates and return facts, with no live provider use.

W5: `execute_approved_refund` locks the order row before checking balance; without this, two transactions could both spend the same remaining balance. It locks the related ticket, run, proposal and approval and revalidates the stored approval; without those checks, stale or changed decisions could execute. It calculates balance from the order's paid amount and existing succeeded/reserved operations before inserting the operation; without this, concurrent refunds could exceed what was paid. It commits the reservation before the network call; without that commit, the provider could accept a refund while the database has no durable operation, and keeping the transaction open would hold locks across the network. It claims the persisted row and uses its stable idempotency key; without the claim/key reuse, retries could send duplicate refunds.

Focused concurrency run: 60 passed (20 per scenario). Full guarded backend suite: 1079 passed, 3 existing evidence metadata deprecation warnings. Ruff passed; strict mypy passed (178 files); all 4 import-linter contracts and `git diff --check` passed. The test-only commit is `9476ac9`; P3-8 is REVIEW, not DONE.

### P3-8 constraint clarification (2026-11-22)

In the concurrent same-return service test, the losing call is rejected during eligibility revalidation: `active_refund_for_return` produces `DUPLICATE_ACTIVE_REFUND`, which the approval service surfaces as `ApprovalFactsChangedError`. The partial unique index does not fire in that race because the order lock and service check reject the loser first. A separate direct guarded-database insert test now proves the index itself rejects a second active operation and checks PostgreSQL names `uq_refund_operations_active_return`. The same-order race explicitly sums succeeded and reserved-state operations both at provider dispatch and after completion, and compares that sum with `paid_amount_minor`. Focused follow-up tests: 21 passed; Ruff, strict mypy (178 files), all 4 import contracts and diff-check passed. Commit `630cf97`; no application code changed.

## P3-9 refund failure and restart checks (2026-11-22)

The new guarded test file drives the real payment mock routes through an in-process HTTP transport and counts provider records from the mock's own `payment_by_key` state. It covers Test 15 (timeout after accept, then restart), a crash after the reserved row commits but before dispatch, a crash after provider acceptance but before database result commit, an outage during app startup followed by a successful later recovery with the same key, and a restart after the provider answers during reconciliation. It also checks exact status wording for reserved/submitted, processing, unknown, and succeeded.

W5: The reservation and its stable key are committed before the external call; without that durable row, a crash could lose the record needed to prevent duplicate refunds. The separate claim changes reserved to submitted before dispatch; without it, concurrent workers could both call the provider. The network call happens with no database transaction open; otherwise slow or lost responses could hold database locks. The second transaction saves the provider result and audit event together; without this, the database could claim success without a saved explanation, or retain a state that does not reflect the provider. Recovery looks up the stored key and uses the provider's existing record; creating a new key or trusting a timeout as success could create or misreport a second refund. A provider outage at startup leaves the operation unchanged, so later recovery can safely continue.

Verification: the new file passed 5 sequential runs, 10 tests per run. Full guarded backend suite: 1090 passed, 3 existing SQLAlchemy evidence-query deprecation warnings. Ruff passed; strict mypy reported no issues in 179 source files; all 4 import-linter contracts passed. No application code changed. P3-9 is REVIEW, not DONE.

## P3-10 rejection and escalation safety (2026-11-22)

P3-2 already verifies a reason is required, the rejection service stores the supplied reason, the ticket becomes `not_approved`, the run completes, no refund operation is created, and customer status text is generated through `ticket_service`/`status_messages.py`; it also covers expiry reissue and replay. P3-3 already verifies the Rejected queue tab, reviewer-only notes, handled-note idempotency, unchanged escalated status, and note exclusion from customer ticket and message responses. P3-10 adds explicit persisted API assertions, customer-visible plain-text rejection wording, unchanged state for empty/whitespace/over-limit reasons, reject replay and expiry responses, escalation decision denial/no proposal/refund, and reviewer-note exclusion from customer run-event timeline responses. The reason request field has a 4,000-character maximum.

W5: The service checks reviewer identity and locks the related rows in the agreed order; removing this can let an unauthorized or concurrent decision proceed. It checks that the approval is still pending and not expired; without those checks a replay could overwrite a completed decision. It trims and requires the rejection reason before saving; without this the customer would get no explanation. It stores the decision and reason, then changes the ticket through `ticket_service` and completes the run; bypassing these services could break state rules or leave records inconsistent. It writes the audit event in the same transaction; without that the timeline could disagree with the saved decision. The reject path does not create a refund operation.

The open question of whether a handled escalation may later move to `resolved` remains undecided; P3-10 keeps escalations `escalated`. Guarded focused tests passed 9 cases; full backend suite passed 1095 with 3 existing SQLAlchemy evidence-query deprecation warnings. Ruff, strict mypy (179 files), all 4 import contracts, and diff-check passed. Test commit `ee92eb0`; P3-10 is REVIEW, not DONE.

## P3-11 Phase 3 walkthrough and open items (2026-11-23)

Demo A: the customer creates an eligible refund ticket and receives a saved proposal. The reviewer queue contains it in Pending. After the reviewer approves, a test gate pauses the provider call after reservation; the ticket is `processing`, fixed wording comes from `status_messages.py`, and the item is in In progress. Before provider success, the wording must not claim completion or confirmation. After the mock confirms success, the ticket is `resolved`, the run is `completed`, and the item is in Completed. The provider-side count is read from the payment mock's `payment_by_key` records.

Demo B: an expired return is blocked by the eligibility rules. The ticket is `not_eligible`, the run is completed, and no refund operation or provider record exists. The customer status text is taken from the status-message helper using the applicable reason code.

Demo C: a seeded eligible ticket reaches approval. The payment mock records an accepted refund but the test transport drops the response. The operation becomes `pending_reconciliation`, the ticket is `being_checked`, and the run is `awaiting_reconciliation`. A fresh app and runner start against the same guarded test database; startup recovery looks up the existing operation by its saved key, then the mock confirms it. The existing operation becomes succeeded, the ticket resolves, the run completes, and the mock still has exactly one provider record.

Each demo reads `GET /runs/{id}/events` and checks readable labels without customer message text. A second customer receives byte-identical 404 status/body/headers for an existing foreign run, its events, and its messages compared with missing identifiers. Tests use the guarded PostgreSQL fixture, fixed time, synthetic accounts, a stubbed model, and the local in-process payment mock; no live LLM is used.

**Open items carried forward; no new decisions made:**

- Whether a handled escalation may transition to `resolved` remains undecided.
- The shipping-service failure still has no PRD reason code; the add-a-code vs. confirm-no-code proposal remains open.
- The 20-character damage-description minimum is a proposal to move into `rule_params`; it is not changed here.
- Empty `evidence_refs` on an otherwise ELIGIBLE draft remain accepted; owner decision under PRD FR-14 is open.
- The earlier unexplained evidence 401 remains a known issue with diagnostics pending; JWT expiry/clock timing was only a hypothesis.
- Typed card payload shapes in the frontend remain a later-phase task.
- The 4,000-character reviewer rejection-reason limit remains schema-enforced only. The owner approved a PRD 14.1 documentation patch proposal; the spec has not been edited.

P3-11's new integration file passed five sequential runs (3 tests each). The full backend suite passed 1099 tests with 3 existing SQLAlchemy evidence-query deprecation warnings; Ruff, strict mypy (180 files), all four import-linter contracts and `git diff --check` passed. P3-11 and P3-12 are owner-marked Done; P3-12 code commit is `b848121`. No Phase 4 work started.

## P3-13 safe test app construction (2026-11-23)

Backend tests now build the application through `tests/app_support.py`. The default health checker is synthetic and does not connect to a database. Tests that explicitly request a real database health probe must pass settings whose `TEST_DATABASE_URL` passes the shared guard; that guarded URL is the one probed. An AST test scans `backend/tests` for direct `app.main.create_app()` calls outside the helper. Tests also prove an unsafe URL is refused before app construction and that `/health` uses the injected checker without opening a database connection. No application code changed.

Focused tests: 11 passed. Full backend suite: 1102 passed with 3 existing SQLAlchemy evidence-query deprecation warnings. Ruff passed; strict mypy found no issues in 182 files; all four import-linter contracts and `git diff --check` passed. Code commit `c2824a3`; P3-13 is REVIEW. The 4,000-character reviewer-reason and `reconciliation_max_age_hours = 24` documentation patches are owner-approved proposals; spec files remain unchanged. Other open items remain open. Phase 4 has not started and waits for the owner's Phase 3 test confirmation.

## P4-1 collected documentation proposals (2026-11-23; pending spec review)

- PRD 7.8 says amount/balance is checked before duplicate refund, but `eligibility.py` currently checks `active_refund_for_return` first. Proposal: align the PRD order with implementation or ask the owner to choose which behavior governs.
- PRD 7.2 gives a 7-day return window, while the archived `refund-eligibility-v1.md` fixture has 14 days for purchases in its effective period. `select_primary_policy` chooses by the order's purchase date. Proposal: document the historical v1 value and the version-by-purchase-date behavior in the PRD.
- An LLM timeout currently fails the workflow run while leaving its ticket `investigating`. Proposal: clarify in the PRD whether that ticket should stay investigating for retry or move to another customer-visible state. No spec or application behavior changed.

## P4-1 synthetic evaluation dataset (2026-11-23)

Added `backend/evals/case_schema.py`, 60 synthetic JSONL cases (10 in each group), a split manifest with two held-out cases per group, and a dataset README. The case model is frozen and rejects extra fields. It reserves `observed_mode` for the future harness; MI-10 is explicitly `workflow not invoked` and belongs in validation reporting, not workflow metrics. The manifest hashes the canonical JSONL bytes. Held-out cases are marked before any run and are not for tuning. No harness, live LLM call, database access, or dependency was added.

Validation command: `..\\.venv\\Scripts\\python.exe -m pytest tests\\unit\\test_eval_dataset.py -q --basetemp=.pytest-tmp-p4-1-validation` — 9 passed. `..\\.venv\\Scripts\\python.exe -m ruff check .` passed; `..\\.venv\\Scripts\\python.exe -m mypy app tests evals` passed for 185 files; `..\\.venv\\Scripts\\lint-imports.exe` kept all 4 contracts; `git diff --check` passed. The owner ran the full backend suite and reported it passed; the count was not supplied. Code commit `f9a2d36`; the owner marked P4-1 DONE in commit `c21cef7`. P4-2 is the current task; P4-3 remains TODO; P4-4 is untouched.

P4-2 proposals: no evaluation case covers embedding failure; consider adding one in a later dataset version. The current dataset remains unchanged. The case schema has `simulated_reviewer_wait_seconds`, but `cases.jsonl` has no such values; reports keep it at `0.0` and label it `not simulated in stub run`. Proposal: add simulated reviewer wait to a later dataset version; do not change the current case file or checksum.

## P4-2 evaluation runner (2026-11-24)

The runner supports `--all`, `--group`, `--case`, and `--pilot`. Its default result file is `backend/evals/reports/full-60.jsonl`; `--output` must resolve under `backend/evals/reports/`. Reports are ignored by Git. Each case is reset and seeded through the guarded scenario setup, then runs the real workflow, rules, database services, refund flow and recovery with only LLM/embedding calls stubbed. Ordinary case exceptions become an `unexpected_exception` result and do not stop later cases; database guard or reset failures abort the run. The 12 held-out cases run last and are flagged separately. They must not be used to tune code or stubs.

An earlier owner-run 60-case baseline reported 52/60 passing (41/48 tuning, 11/12 held-out). The final accepted baseline is 54/60 (43/48 tuning, 11/12 held-out). Earlier diagnostics found result-schema validation masking case assertions; the harness now preserves assertion codes and emits only allowlisted field/error categories. Nine earlier individual reruns identified four `DetachedInstanceError` cases, four `EvalCaseSetupFailure` cases and one `ApprovalFactsChangedError` case. No production code, case definitions, or held-out stubs were changed to force passes. P4-2 is REVIEW.

EV-API-08 is a known product defect: after a definitive provider failure, the refund and ticket become failed but the run remains `awaiting_reconciliation`; PRD 11.5 maps a failed refund to a failed run. Do not fix this during P4-2. Proposed separate task: first add a failing guarded regression test for the failed-refund/run-status mapping, then make the smallest run-service/state-machine fix. The eval result labels EV-API-08 `known_gap`; its committed case remains unchanged.

The exact guarded command for a future rerun, after resolving the failures, is:

```powershell
Push-Location .\backend
try {
    ..\.venv\Scripts\python.exe -m evals.run_evals --all
    if ($LASTEXITCODE -ne 0) { throw "Full evaluation reported failed cases; inspect evals\reports\full-60.jsonl" }
}
finally {
    Pop-Location
}
```

The command writes 60 JSONL rows, with 48 tuning cases first and 12 held-out cases last, then prints separate summaries and the report path. A nonzero exit means at least one case failed; review its fixed assertion codes. The output is not a model-accuracy result: provider calls are stubbed and it measures pipeline correctness. The current case file has no simulated reviewer wait values, so each report row records `0.0` and `not simulated in stub run`.

P4-2 findings recorded for follow-up; no app code or case data changed:

- **EV-API-06 (candidate, unproven by a failing test):** crash-recovery evaluation reports `UnboundLocalError` at `backend/app/workflows/graph.py:164`; the safe output supplied did not include the variable name. Proposed separate task: failing crash-recovery resume test first, then smallest fix if reproduced.
- **EV-MI-06 (candidate, unproven by a failing test):** resumed evaluation reports a category without enum `.value` at `backend/app/policies/retrieval.py:65`. Proposed separate task: failing resumed-checkpoint category test first, then smallest fix if reproduced.
- **EV-ER-06 (candidate, unproven by a failing test):** evaluation reports a replacement approval ID in resume (`backend/app/workflows/runner.py:255-264, 435`) while the checkpoint has the expired ID; validation is at `backend/app/workflows/nodes/wait_for_approval.py:25`. Proposed separate task: failing reissued-approval resume test first, then smallest fix if reproduced.
- **EV-API-08:** a definite provider failure leaves the run awaiting reconciliation at `backend/app/services/refund_service.py:664`. Proposed separate task: failing run-status mapping test first, then update through run service.
- **EV-API-08:** confirmed product defect: definite provider failure leaves the run `awaiting_reconciliation` at `backend/app/services/refund_service.py:664`. Proposed separate task: failing guarded run-status regression first, then smallest run-service/state-machine fix.
- **EV-MI-03** is labeled `expectation_conflict` (owner decides). **EV-API-09** is labeled `harness_setup_mismatch`; it is held out and untouched. The result writer labels API-06, MI-06, ER-06 and API-08 `known_defect` for report separation only; the first three remain unproven candidates. Cases and manifest are unchanged.

The latest local focused check after these result labels: 49 eval unit tests passed; Ruff, strict mypy and all four import-linter contracts passed. The owner ran and accepted the final guarded 60-case baseline; no guarded run was performed by this session.

## P4-3 deterministic metrics report (2026-11-26)

Added `backend/evals/metrics_report.py`; run it from `backend` with `..\\.venv\\Scripts\\python.exe -m evals.metrics_report`. It reads the saved cases and `reports/full-60.jsonl`, writes ignored `reports/metrics-report.md`, checks IDs/splits and emits a deterministic body with input SHA-256 checksums and no timestamps. The accepted baseline is 54/60 overall; excluding the four `known_defect`, one `expectation_conflict` and one `harness_setup_mismatch` label gives 54/54, shown only as a supplemental figure. EV-IR-08 has aggregate `succeeded`, two refund operations and two provider records, but its saved row has no per-operation states or confirmed-provider statuses; duplicate status is therefore not determinable and it is not counted as a duplicate. Failed refund cases appear as “not evidence” rather than evidence lines. Authorization AA/OS-09 case pass count is 11/11 and explicitly not a full proof. MI-10 is reported under validation and excluded from workflow metrics. Wording accuracy, retrieval quality, grounded quality, LLM-judge wording, cost, retries and real model/provider latency are marked not measured with reasons. Ten fixture tests pass; Ruff, strict mypy (194 files), four import contracts and diff-check pass. P4-3 is REVIEW; no database, `.env`, or provider access was used.

For EV-AA-08, the harness starts two real worker threads with separate runners and SQLAlchemy sessions, synchronizing them at a barrier. It checks the payment mock's own records and the database: one provider refund, one refund operation, and a typed result for the losing run. Barrier release and thread joins are in `finally`. For EV-API-10, the harness reads the selected policy's `reconciliation_max_age_hours`, injects a fixed clock at 23h59m and then 24h01m from the recorded start, and runs recovery at both points. Before the limit, the refund remains pending reconciliation, the ticket is being checked, and the run awaits reconciliation; after the limit, only the ticket escalates while the refund and run remain unchanged.

## P4-5 per-return refund details (2026-11-27)

Eval results now carry per-return refund-operation status groups, payment-mock status groups, and confirmed-provider counts. Both groups use the same deterministic internal return-reference order, including empty groups where a return has rows on only one side. The identifier is used only to group and sort; result JSONL contains enum values and counts, never return IDs or references. Provider status accepts only `accepted`, `pending`, `confirmed`, `rejected`, or `unknown`; an unrecognized mock value is saved as `unknown`. Tests prove stable ordering, aligned empty groups, enum-only serialization, and that old result rows without operation detail are reported as `detail not saved` without inference.

The owner ran the 60 cases with the P4-5 result writer. **54/60 passed** (43/48 tuning, 11/12 held out); the same six failures remain: EV-API-06, EV-API-08, EV-ER-06, EV-MI-03, EV-MI-06, and held-out EV-API-09. EV-IR-08 now records, for its one return, operation states `failed` and `succeeded`, provider statuses `rejected` and `confirmed`, and confirmed-provider count `1`. The duplicate-refund result is **0 and determinable from saved per-operation fields**. The canonical ignored `metrics-report.md` was regenerated from the owner's fresh P4-5 JSONL. Focused tests: `test_eval_result_writer.py` 22 passed, `test_eval_runner.py` 29 passed, and `test_eval_metrics_report.py` 11 passed. Ruff passed; strict mypy passed for 194 source files; all four import-linter contracts passed. No application changes or product fixes were made. To repeat the run and report, set `TEST_DATABASE_URL` in the PowerShell session to the guarded test database, then run:

```powershell
if ([string]::IsNullOrWhiteSpace($env:TEST_DATABASE_URL)) { throw "Set TEST_DATABASE_URL to the guarded test database first" }
$runId = [guid]::NewGuid().ToString("N")
$results = "evals\reports\full-60-p4-5-$runId.jsonl"
$report = "evals\reports\metrics-p4-5-$runId.md"
Push-Location .\backend
try {
    ..\.venv\Scripts\python.exe -m evals.run_evals --all --output $results
    $evalExit = $LASTEXITCODE
    if ($evalExit -notin @(0, 1)) { throw "Evaluation runner or database guard failed" }
    if (-not (Test-Path -LiteralPath $results)) { throw "No fresh result file was written" }
    ..\.venv\Scripts\python.exe -m evals.metrics_report --results $results --output $report
    if ($LASTEXITCODE -ne 0) { throw "Metrics report generation failed" }
    if ($evalExit -eq 1) { Write-Warning "Some cases failed; inspect $results and $report" }
}
finally {
    Pop-Location
}
```

This rerun uses the guarded database and stubbed provider calls; it does not run a live LLM. P4-5 is REVIEW. No product fixes have started.

## P3-14 definite reconciliation failure (2026-11-27)

Before the fix, the guarded failure test observed a failed refund and failed ticket while the run remained `awaiting_reconciliation`. The refund failure and reservation release commit first. The service then updates run and ticket status in one ordered-lock transaction, so a failure in either status update rolls both back. Focused refund tests: 7 passed; Ruff, strict mypy (194 files), and all 4 import contracts passed. Full backend suite: 1220 passed, 2 failed, 3 warnings; P3-14 remains IN_PROGRESS.

## P4-6 full eval pytest opt-in (2026-11-28)

The full-dataset integration test is marked `eval_full` and excluded by default with pytest's marker filter. To run only that test intentionally, set `TEST_DATABASE_URL` to the guarded test database and run from `backend`:

```powershell
..\.venv\Scripts\python.exe -m pytest tests\integration\test_eval_runner_full.py -m eval_full -q --basetemp=.pytest-tmp-eval-full
```

The test expects exactly the five currently known failures (API-06, ER-06, MI-03, MI-06, API-09); a new failure or a known failure starting to pass makes it fail.

## P5-1 frontend audit follow-up (2026-11-28)

Added customer and reviewer layout wrappers around the shared shell, completed the documented typography and motion tokens, strengthened role navigation and signed-in identity tests, and rendered customer record 403/404 responses as the same neutral not-found screen. Frontend tests (103 passed), lint, and typecheck passed. The owner marked P5-1 Done on 2026-11-29.

## P5-2 generated API types and query polling (2026-11-29)

The committed schema snapshot is `backend/tests/snapshots/openapi.json` (P1-16). Verify it with `..\.venv\Scripts\python.exe -m pytest backend\tests\unit\test_openapi_snapshot.py -q --basetemp=backend/.pytest-tmp-p5-2-snapshot`. Regenerate frontend types from `frontend/` with `npm run gen:api`; the approved generator is pinned at `@hey-api/openapi-ts` 0.99.0 and the generated files remain under `frontend/src/api/generated/`. Generation produced two files and no generated diff.

The API layer now has a typed reviewer-queue request and `useReviewerQueue(tab)`; its response `total` remains the server value, with no browser recount. `POLL_INTERVAL_MS` is 4000. Ticket and reviewer-queue polling pauses while the tab is hidden; ticket polling stops for terminal statuses, and queue polling is tied to active hook observers. `useTicketStatusTransition` exposes the API-provided announcement text and one animation trigger per newly observed status; a QueryClient marker prevents duplicate triggers after component remount and is cleared with the auth cache.

Verification: `npm run test` — 113 passed across 7 files; `npm run lint`, `npm run typecheck`, and `npm run build` passed. The production bundle check confirmed the development gallery is absent. An initial test run timed out in the existing `react/no-danger` lint-probe test; the file passed alone (3/3), and the final full suite passed. P5-2 is REVIEW; owner decides Done.

## P5-3 shared components (2026-11-29)

Aligned StatusChip with every design 5.3 status label, tone and icon; Processing uses a static loader icon. Shipment statuses remain separate, with In transit using the Info tone and unknown values using a neutral fallback. StatusChip accepts the one-time trigger from the P5-2 status transition hook; TicketStatusIndicator exposes the API status text in a polite live region. MoneyText remains based on whole, non-negative integer paise and Indian grouping.

Added reusable Timeline, Stepper, ChatBubble, ChatCard, EvidenceGrid, DecisionPanel, Skeleton and Dialog components. Timeline labels and customer-facing status text are supplied by the API. Message and filename content is rendered as plain text. Evidence preview accepts JPEG/PNG through the existing safe blob helper, uses a generic download filename, and revokes object URLs on close or unmount. DecisionPanel uses API-fed checklist, expiry and state props, confirms approval in a dialog, and requires a non-blank rejection reason. Catalog animations run only for explicitly marked new content or status changes and are disabled for reduced motion.

Verification: focused shared-component tests passed 54/54. Full `npm run test` first had the existing ESLint rule probe time out at 15 seconds (136 passed, 1 failed); the probe passed alone in 4.95 seconds and the full suite passed on retry: 137 passed across 8 files. `npm run lint`, `npm run typecheck`, `npm run build`, production-gallery exclusion, and `git diff --check` passed. P5-3 is REVIEW, not DONE.

## P5-4a ticket detail run reference (2026-11-29)

Customer `GET /tickets/{ticket_id}` now includes optional, nullable `run_id` (default `null`). The ticket is first resolved through the existing customer-ownership service; only then does the service query the latest workflow run ordered by `started_at DESC NULLS LAST, id DESC`. A ticket with no run returns `null`. The OpenAPI snapshot was regenerated with `scripts.update_openapi_snapshot`; frontend types were regenerated with `npm run gen:api`, producing `run_id?: string | null` under `frontend/src/api/generated/`.

`EvidenceSummary` currently contains only `kind` and `count`; it has no evidence ID, display name, or size. PRD §14 defines the evidence summary on ticket detail and upload/download by evidence ID, but does not define `GET /tickets/{ticket_id}/evidence`. P5-4b is proposed (not started): approve and document the metadata-list contract, then use it for refreshed evidence details; P5-4a does not add or consume that endpoint.

Verification: the schema test was first observed failing because `TicketDetailResponse` had no `run_id`; after implementation it passed (1). Guarded `tests/integration/test_orders_tickets.py` passed 21 tests, including equal-`started_at` tie-breaking and identical foreign/missing 404s. `tests/unit/test_openapi_snapshot.py` passed 21 tests. Ruff passed, strict mypy passed for 195 files, all 4 import-linter contracts passed, and `git diff --check` passed. Generated types were not hand-edited. P5-4a is REVIEW; customer screens have not started.

## P5-4b pending PRD patch (2026-11-29)

Owner-approved wording to propose for PRD section 14; the spec itself is unchanged:

> `GET /tickets/{ticket_id}/evidence` | List the signed-in customer's evidence metadata, oldest first. Accepts `limit` (default 50, maximum 100) and `offset` (default 0); returns `items` and `total`. Each item contains `id`, `kind`, `original_name`, `content_type`, `size_bytes`, and `created_at`. Foreign and missing tickets return the same 404.

The implemented route is owner-scoped, but the PRD does not currently list it. This is a pending documentation patch, not approval to edit `prd.md`.

## P5-4 Step A customer screens (2026-11-29)

Implemented screens 1 (login), 2 (dashboard), 3 (start complaint), and 8 (read-only saved conversation history). A 401 always displays the same generic credential error. Dashboard numbers come from API totals, and the Open complaints icon uses a neutral token color. The complaint order picker uses the signed-in customer's orders query; pending submission blocks repeated clicks. The complaints list opens the saved message thread through /complaints/{id}?view=history; that view reads GET /tickets/{id}/messages and has no composer.

Verification: focused history tests passed 2/2; full frontend suite passed 141/141 across 8 files; `npm run lint`, `npm run typecheck`, and `npm run build` passed. The build's production-gallery exclusion check passed. P5-4 is REVIEW for Step A only; steps B and C remain unstarted.

## P5-4 Step B1 chat views (2026-11-29)

Customer chat now displays message bodies as plain text and renders cards only when the saved message includes both card_type and card_payload. Recognized card types use the server payload; unknown types show a safe generic fallback. Refund proposal amounts are passed directly to MoneyText. In-transit shipment status uses the existing Info chip. For saved upload-request cards, the Chat view offers the same upload control as Evidence. JPEG/PNG is checked in the browser, the 5 MB size guide only warns, and the server remains authoritative. Upload progress comes from XMLHttpRequest upload byte events; structured rejection codes map to fixed friendly text. Evidence previews use the existing safe blob helper and revoke object URLs on close or unmount. No dependency or generated type changed.

Verification: full frontend suite passed 161/161 across 8 files with `npm run test -- --maxWorkers=1`; lint, typecheck, build, and the production-gallery exclusion check passed. The `react/no-danger` probe exceeded its 30-second timeout in a parallel run but passed alone; the final one-worker suite passed. P5-4 is REVIEW for Steps A and B1 only; B2 and C remain unstarted.

The owner reports the development database was at Alembic revision `20261115_01` and was upgraded to `head`. After pulling migrations, documented dev startup/run commands must include `alembic upgrade head` on the development database before starting the backend. The proposal to deduplicate evidence uploads by matching SHA-256 on the same ticket is pending the owner's decision; R15 currently records hashes but does not define deduplication.

## P5-4 Step B2 ticket details (2026-11-29)

Ticket detail now loads the owned ticket's optional `run_id`, then uses the typed run and run-events query hooks. The active tab is stored in `?view=` and keyboard arrow navigation updates that value. The Overview tab uses the API ticket status for the progress stepper; all 12 ticket statuses are covered by tests, with needs-information, waiting, being-checked, escalated, not-approved, not-eligible and failed shown as branch banners containing the shared StatusChip and exact server `status_text`. No status wording is authored by the frontend.

Timeline displays only server labels and timestamps, orders events oldest first, formats time explicitly in Asia/Kolkata, and never renders payloads. Blank labels use the generic “Activity recorded” fallback. Missing `run_id` yields the empty state without a run request; a run 404 or service error stays within the Timeline tab. Ticket status alone drives the header chip, announcement and pulse; Timeline ring pulse is limited to a visible Timeline tab and a non-terminal ticket. Evidence continues to use metadata from the ticket evidence list, plain-text filenames, existing size/date formatters and the safe blob download helper.

Verification: full frontend suite passed 185/185 across 8 files with `npm run test -- --maxWorkers=1`; `npm run lint`, `npm run typecheck`, `npm run build` (including production-gallery exclusion), and `git diff --check` passed. Responsive behavior at 360px is covered by token-based mobile CSS and a stylesheet assertion; no browser screenshot was run. P5-4 remains REVIEW; Step C is not started.

## P5-4 Step C status and resolution views (2026-11-30)

Ticket status text stays sourced from the API. For `not_eligible`, the overview uses the newest saved agent status-card payload's `status_text` so the policy reason is preserved; `not_approved` continues to use ticket `status_text`. The customer API does not expose refund-operation state or `workflow_key`; it exposes saved message sender role, body and card fields. The completion view therefore requires a resolved ticket plus a saved system message whose body exactly matches the ticket's API `status_text`; resolved status alone never reveals completion. The success message is created in the backend's succeeded-refund path. The summary amount comes from the saved refund-proposal card's integer `amount_minor` through MoneyText. There is no server completion-title or next-steps field, so the approved static title appears only after the confirmation gate and next steps are omitted.

Verification: full frontend suite passed 202/202 across 8 files with `npm run test -- --maxWorkers=1`; focused customer screen tests passed 69/69; `npm run lint`, `npm run typecheck`, and `npm run build` passed, including the production-gallery exclusion check. The 360px check uses the existing responsive breakpoint and a stylesheet assertion; no browser screenshot was run. No backend or generated API files changed. P5-4 remains REVIEW; the owner decides DONE.

## P5-5b-0 reviewer decision metadata (2026-12-02)

Reviewer approval detail now includes optional nullable `decided_by_name` and `decided_at`, populated from the saved approval decision and reviewer user record. Pending approvals return nulls. Customer ticket, message, and run-event responses do not expose either field. The OpenAPI snapshot was regenerated and its only schema additions are these two nullable fields; frontend types were not regenerated, pending owner approval. `handled_manually` filtering uses the `ReviewerNoteKind.HANDLED_MANUALLY` enum value rather than a hand-typed string.

Verification: guarded `tests/integration/test_reviewer_queue.py` passed 13 tests; OpenAPI snapshot tests passed 21; Ruff and strict mypy passed (195 source files). P5-5b-0 is REVIEW, not DONE; reviewer screen implementation remains separate.

## P5-5 follow-up (2026-12-02)

The reviewer frontend uses one HANDLED_NOTE_KIND constant checked against generated ReviewerNoteKind. Reject behavior is request-tested: exactly 4,000 characters sends, 4,001 and whitespace-only send no decision request, and double confirmation sends one request. The first focused test run exposed missing over-limit validation; the UI now rejects it before opening confirmation. Full frontend tests passed 231/231 across 10 files; lint and typecheck passed. P5-5 is REVIEW; owner decides DONE.

## P5-7 accessibility pass (2026-12-03)

Failure-first tests confirmed missing `aria-describedby` links for complaint order/message and chat errors, an empty alt on the just-uploaded thumbnail, and a 3px focus offset instead of the design's 2px. The fixes link each complaint error to its corresponding field, link chat send errors to the message box, use the selected upload filename for thumbnail alt text, and align the global focus ring.

The reviewer queue announces a ticket status change once per observed status transition; repeated unchanged query results do not repeat it. The reviewer decision banner's live region is verified to update once across multiple refetches. Dependency-free contrast checks use the approved `frontend/src/styles/tokens.css`: 4.5:1 for normal text and small status chips, 3:1 for large text. Muted text on active navigation is not used; its measured ratio is 4.17:1. A deliberately bad `#777777` on white pair measured 4.478:1 and failed the 4.5 threshold; the fixture was removed before the passing suite. All intended token pairs pass; no exceptions are listed.

Component tests verify keyboard tabs and dialogs, real table roles, accessible button names in both role shells, every status chip's label/tone/icon, role-alert field associations, keyboard access to photo input/upload, and reduced-motion stylesheet coverage. Dashboard and reviewer queue each show at most one skeleton loop group while loading and none after data loads. JSDOM cannot open the operating system file picker; that remains a manual browser check.

Verification: `vitest run --pool=threads --maxWorkers=1 --no-file-parallelism --reporter=dot` — 285 passed across 13 files; `npm run lint`, `npm run typecheck`, and `npm run build` passed. The first full suite timed out the existing ESLint rule-probe test at 30 seconds (284 passed); the probe passed alone (1/1), and the full sequential run passed. No dependencies or spec files changed. P5-7 is REVIEW, not DONE.

**Pending design doc patch proposal (do not apply without approval):** Replace the opening note that colors are “approximated” and need color-picker confirmation with: “The owner-approved values in `frontend/src/styles/tokens.css` are the approved contrast targets. P0-8 is DONE; do not change these token values without owner approval.”
