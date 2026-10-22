# Architecture: Customer Support Resolution Agent

Version: 1.0 (derived from prd.md v1.3)
Owner: Gayathri Bura
Purpose of this file: HOW the system is structured: tech stack, repository layout, backend layers, agents and workflow, API flows, database, and frontend. WHAT the system must do and the business rules live in prd.md. If this file conflicts with prd.md, stop and ask the owner. Do not guess.

Related files (written separately): prd.md, design.md, rules.md, tracker.md, memory.md.

---

## 1. Architecture at a glance

Three deployable parts plus the database, all run locally with Docker Compose:

```
                        ┌─────────────────────────────┐
                        │  frontend (React + TS)      │
                        │  customer UI + reviewer UI  │
                        └──────────────┬──────────────┘
                                       │ HTTPS/JSON, cookie auth, polling
                        ┌──────────────▼──────────────┐
                        │  backend (FastAPI, Python)  │
                        │                             │
                        │  api  →  services  →  db    │
                        │            ▲                │
                        │            │ (only via      │
                        │            │  tools)        │
                        │  agents + workflows         │
                        │  (LangGraph, LLM, RAG)      │
                        └───┬──────────────────┬──────┘
                            │                  │
             ┌──────────────▼───┐      ┌───────▼─────────────────┐
             │ PostgreSQL       │      │ mock_services (FastAPI) │
             │ app schema       │      │ payments, shipping,     │
             │ langgraph schema │      │ ticketing               │
             │ (+ pgvector)     │      └─────────────────────────┘
             └──────────────────┘
                  + evidence volume (uploaded photos)
```

Core principle carried from the PRD: **the model proposes, application code decides.** The agents package can only read data and draft proposals. Everything that decides or moves money lives in `services/`, behind the API and the workflow's code nodes.

### 1.1 Separation rules
- **Frontend** never talks to the database, the LLM or the mock services. It only calls the backend API.
- **Backend** owns all business rules, authentication, authorization, statuses and customer-facing status wording.
- **Agents** live inside the backend as a package (`backend/app/agents`) and workflow package (`backend/app/workflows`). They are not a separate service in V1.
- **Mock services** are a separate small FastAPI app that simulates external systems. The backend reaches them only through client classes in `backend/app/clients`.

## 2. Technology stack

Items marked (proposed) are choices not fixed by the PRD. Confirm before building.

### 2.1 Backend

| Concern | Choice | Notes |
| --- | --- | --- |
| Language | Python 3.11 or later | Type hints everywhere |
| Web framework | FastAPI | Typed routers, dependency injection for auth |
| Validation | Pydantic v2 | API schemas, agent output schemas, settings |
| Database | PostgreSQL | pgvector image if embeddings are used |
| ORM and migrations | SQLAlchemy 2.x, Alembic | Sync or async must be chosen once (proposed: sync SQLAlchemy with psycopg for simpler transactions and locking) |
| Workflow | LangGraph | Checkpointer in Postgres (separate schema), `interrupt()` and `Command(resume=...)` |
| LLM | Provider not chosen yet (Q1) | Wrapped behind one client class so the provider can change |
| Retrieval | Keyword or filtered search first; pgvector optional | Policies are few and small |
| HTTP client | httpx | Calls to mock services, with timeouts |
| Auth | Signed JWT in an httpOnly cookie, passwords hashed with argon2 (proposed) | Role claim: customer or reviewer |
| Testing | pytest, pytest-asyncio if async, httpx test client | Real Postgres in tests |
| Packaging | pyproject.toml with a lockfile (proposed: uv) | Pinned dependencies |
| Lint and types | ruff, mypy (proposed) | Run in CI and before commits |

### 2.2 Frontend

| Concern | Choice | Notes |
| --- | --- | --- |
| Framework | React with TypeScript (proposed: Vite) | Fixed by PRD: React |
| Routing | React Router (proposed) | Role-guarded route groups |
| Server state and polling | TanStack Query (proposed) | `refetchInterval` for 3 to 5 second polling |
| API types | Generated from the backend OpenAPI schema (proposed) | Avoids hand-written drift |
| Styling | CSS modules or Tailwind (proposed, pick one) | Match design.md |
| Testing | Vitest and React Testing Library (proposed) | Component tests for status rendering |

### 2.3 Infrastructure

| Concern | Choice |
| --- | --- |
| Local environment | Docker Compose (postgres, backend, mock_services, frontend) |
| File storage | Docker volume mounted at the evidence path |
| Configuration | Environment variables; `.env.example` committed, `.env` git-ignored |

## 3. Repository layout

One monorepo with clearly separated top-level folders.

```
customer-support-resolution-agent/
├── docs/
│   ├── prd.md
│   ├── architecture.md
│   ├── design.md
│   ├── rules.md
│   ├── tracker.md
│   └── memory.md
│
├── frontend/                          React + TypeScript app
│   ├── src/
│   │   ├── main.tsx
│   │   ├── app/                       router, providers, route guards
│   │   ├── api/                       typed API client, generated types, query hooks
│   │   ├── features/
│   │   │   ├── auth/                  login page, session hook
│   │   │   ├── customer/
│   │   │   │   ├── dashboard/
│   │   │   │   ├── chat/              category cards, message list, cards, input, upload
│   │   │   │   ├── tickets/           list, details tabs (overview, chat, evidence, timeline)
│   │   │   │   └── history/
│   │   │   └── reviewer/
│   │   │       ├── queue/             tabs, table, flags
│   │   │       └── detail/            proposal, evidence, checklist, decision form
│   │   ├── components/                shared UI: status chip, money text, timeline, layout shells
│   │   ├── lib/                       formatters (display only), constants
│   │   └── styles/
│   ├── public/
│   ├── package.json
│   ├── vite.config.ts
│   └── Dockerfile
│
├── backend/                           Python application (API + agents + workflow)
│   ├── app/
│   │   ├── main.py                    app factory, router registration, startup recovery hook
│   │   ├── config.py                  settings from environment (Pydantic settings)
│   │   │
│   │   ├── api/                       HTTP layer only
│   │   │   ├── deps.py                auth dependencies, db session, current user, role guards
│   │   │   ├── errors.py              error responses and exception handlers
│   │   │   └── routers/
│   │   │       ├── auth.py
│   │   │       ├── orders.py
│   │   │       ├── tickets.py
│   │   │       ├── messages.py
│   │   │       ├── evidence.py
│   │   │       ├── runs.py
│   │   │       ├── approvals.py       reviewer queue, detail, decision
│   │   │       └── health.py
│   │   │
│   │   ├── schemas/                   Pydantic models for API requests and responses
│   │   │
│   │   ├── domain/                    pure logic, no I/O
│   │   │   ├── enums.py               statuses, outcomes, reason codes, roles
│   │   │   ├── money.py               integer paise helpers
│   │   │   ├── state_machines.py      refund operation, ticket and run transitions
│   │   │   ├── status_messages.py     fixed customer wording keyed to status (prd 11.5)
│   │   │   └── clock.py               injectable clock
│   │   │
│   │   ├── services/                  business logic; the only place that decides
│   │   │   ├── auth_service.py
│   │   │   ├── ownership.py           ownership checks used by every service
│   │   │   ├── eligibility.py         deterministic rules engine (prd section 7)
│   │   │   ├── policy_params.py       rule parameter loading and version selection
│   │   │   ├── ticket_service.py      ticket lifecycle and status updates
│   │   │   ├── message_service.py     saved conversation and cards
│   │   │   ├── evidence_service.py     upload validation, storage, access checks
│   │   │   ├── proposal_service.py    immutable proposals, payload hash
│   │   │   ├── approval_service.py    approvals, expiry, reviewer checks
│   │   │   ├── refund_service.py      reserve, execute, verify, reconcile
│   │   │   ├── run_service.py         workflow runs, status, recovery
│   │   │   ├── queue_service.py       reviewer queue tabs and flags
│   │   │   └── audit_service.py       audit events with redaction
│   │   │
│   │   ├── db/
│   │   │   ├── session.py             engine and session factory
│   │   │   ├── models/                SQLAlchemy models, one file per table group
│   │   │   └── repositories/          queries; no business decisions
│   │   │
│   │   ├── clients/                   adapters to external systems (mocks in V1)
│   │   │   ├── payment_client.py      idempotent refund calls, status lookup
│   │   │   ├── shipping_client.py
│   │   │   └── ticketing_client.py
│   │   │
│   │   ├── policies/                  RAG support
│   │   │   ├── documents/             synthetic policy files with versions
│   │   │   ├── ingest.py              chunking and storing
│   │   │   └── retrieval.py           version-filtered search with citations
│   │   │
│   │   ├── tools/                     typed tools the agents may call
│   │   │   ├── read_tools.py          get_order, get_return_status, get_payment_status,
│   │   │   │                          get_refund_status, search_policy, get_ticket,
│   │   │   │                          get_ticket_messages
│   │   │   ├── write_tools.py         create_refund_proposal, update_ticket, post_ticket_message
│   │   │   ├── registry.py            named tool sets (allowlists) per agent
│   │   │   └── results.py             structured success and failure results
│   │   │
│   │   ├── agents/                    LLM-facing code only
│   │   │   ├── llm_client.py          provider wrapper, retries, call limits, cost logging
│   │   │   ├── prompts/               versioned prompt files
│   │   │   ├── schemas.py             structured outputs (classification, evidence, proposal)
│   │   │   ├── classifier.py
│   │   │   ├── single_agent.py        V1 baseline
│   │   │   ├── investigation_agent.py optional specialist
│   │   │   ├── policy_agent.py        optional specialist
│   │   │   └── resolution_agent.py    optional specialist
│   │   │
│   │   └── workflows/                 LangGraph orchestration
│   │       ├── state.py               typed workflow state
│   │       ├── graph.py               graph construction and routing
│   │       ├── nodes/                 one file per node (llm nodes and code nodes)
│   │       ├── routing.py             outcome to route mapping
│   │       ├── checkpointer.py        Postgres checkpointer setup
│   │       └── runner.py              start, resume, recover runs
│   │
│   ├── migrations/                    Alembic versions
│   ├── scripts/
│   │   ├── seed_data.py               customers, reviewers, orders, returns, tickets
│   │   └── ingest_policies.py
│   ├── evals/
│   │   ├── datasets/                  about 60 cases, with held-out split
│   │   ├── run_evals.py
│   │   └── reports/
│   ├── tests/
│   │   ├── unit/                      eligibility, state machines, money, status messages
│   │   ├── integration/               API and database
│   │   └── failure_scenarios/         timeouts, crashes, concurrency, injection
│   ├── pyproject.toml
│   ├── alembic.ini
│   └── Dockerfile
│
├── mock_services/                     separate FastAPI app simulating external systems
│   ├── app/
│   │   ├── main.py
│   │   ├── payments/                  idempotent refund API, fault injection
│   │   ├── shipping/
│   │   └── ticketing/
│   ├── pyproject.toml
│   └── Dockerfile
│
├── docker-compose.yml
├── .env.example
├── .gitignore
└── README.md
```

## 4. Backend layers and dependency rules

### 4.1 Layers (top calls down, never up)

```
api/routers   ──►  services  ──►  db/repositories
                      │       ──►  clients  ──►  mock_services
                      │       ──►  domain (pure)
workflows/nodes ──►  tools ──►  services
workflows/nodes ──►  agents (LLM calls)
agents ──►  tools (allowlisted only)
```

### 4.2 Hard rules
- R-A1. Routers contain no business logic. They validate input, call one service function, and shape the response.
- R-A2. Ownership and role checks live in services (`ownership.py`), not only in routers, so the workflow path is protected too.
- R-A3. `agents/` must not import `db/`, `services/` or `clients/`. Agents reach data only through tools.
- R-A4. Tools call services; they never contain business rules of their own.
- R-A5. No agent has `execute_approved_refund`. Execution is a code node in the workflow that calls `refund_service` directly after approval validation.
- R-A6. Only `services/` write ticket status, and only through `domain/state_machines.py`.
- R-A7. Customer-facing status text comes only from `domain/status_messages.py`.
- R-A8. Every external call goes through `clients/` with a timeout and structured errors.
- R-A9. `domain/` has no I/O and no imports from other app layers.

Optional enforcement: an import-linter configuration that fails the build when these directions are violated (proposed).

## 5. Agents and workflow (inside the backend)

### 5.1 What is LLM and what is code

| Step | Type | Where |
| --- | --- | --- |
| Authenticate, load user | Code | api deps, run start |
| Classify complaint | LLM (structured output) | `agents/classifier.py` |
| Gather order, return, payment facts | Code via tools (agent chooses which tools, allowlisted) | `tools/read_tools.py` |
| Retrieve policy passages | Code via tool | `policies/retrieval.py` |
| Check missing information | Code (rules engine) | `services/eligibility.py` |
| Run eligibility rules and compute amount | Code | `services/eligibility.py` |
| Draft resolution proposal | LLM (structured output) | `agents/single_agent.py` |
| Validate proposal against rules | Code | `services/proposal_service.py` |
| Route (answer, approve, ask, escalate) | Code | `workflows/routing.py` |
| Save proposal and request approval | Code | workflow node, `proposal_service`, `approval_service` |
| Wait for reviewer | LangGraph `interrupt()` | dedicated node |
| Revalidate and execute refund | Code | `refund_service` |
| Verify provider result, update ticket | Code | `refund_service`, `ticket_service` |
| Compose customer message | Code templates; LLM may word explanations only | `status_messages.py`, agent text |

### 5.2 Workflow graph

```
start
  │
  ▼
load_context (code)  ── user, ticket, order ownership verified
  │
  ▼
classify (LLM)
  │
  ▼
gather_facts (agent + read tools)
  │
  ▼
retrieve_policy (tool)
  │
  ▼
run_rules (code)  ── outcome + reason codes + computed amount
  │
  ├─ NEEDS_INFORMATION ──► ask_customer ──► interrupt(wait for message) ──► gather_facts
  ├─ INELIGIBLE / NOT_YET_ELIGIBLE ──► answer_only ──► finish
  ├─ ESCALATE ──► escalate ──► finish
  └─ ELIGIBLE
        │
        ▼
     draft_proposal (LLM)
        │
        ▼
     validate_proposal (code)  ── amount equals computed amount, else reject or recompute once
        │
        ▼
     save_proposal (code)  ── immutable, payload hash, creates pending approval
        │
        ▼
     wait_for_approval (interrupt only, no side effects in this node)
        │
        ▼
     apply_decision (code)  ── reject path ──► not_approved ──► finish
        │ approved
        ▼
     execute_refund (code)  ── revalidate, reserve, call provider (section 7)
        │
        ▼
     verify_and_update (code)  ── ticket status, audit, customer message
        │
        ▼
     finish
```

Notes:
- `wait_for_approval` contains only the `interrupt()` call. All persistence happens in `save_proposal` before it, because an interrupted node restarts from its beginning when resumed.
- Order-status tickets run the same graph but end after `run_rules` with an answer; they never reach `draft_proposal`.
- The single-agent baseline implements `gather_facts` and `draft_proposal` as one tool-using agent. The optional specialist split replaces them with Investigation, Policy and Resolution agents, with the same inputs and outputs.

### 5.3 Workflow state (typed)

Fields: `run_id`, `ticket_id`, `authenticated_user_id`, `customer_id`, `order_id`, `complaint_category`, `verified_facts`, `policy_references`, `missing_information`, `eligibility_outcome`, `reason_codes`, `computed_amount_minor`, `proposed_action_id`, `approval_id`, `execution_status`, `external_result_reference`, `retry_counts`, `error_details`, `final_response`, `step_count`, `model_call_count`.

State holds ids and small structured facts. Money truth lives in database tables, never only in state.

### 5.4 Agent rules
- Each agent receives an allowlist from `tools/registry.py`. Investigation: read tools only. Policy: `search_policy` only. Resolution: no tools; it receives facts and policy as input and returns a structured proposal.
- Identity and ids that grant access (customer id, reviewer id) are injected by the tool layer from workflow state, not from model arguments.
- Model outputs are Pydantic-validated; one repair attempt, then escalate (FR-24).
- Customer messages, uploaded file names, and retrieved policy text are untrusted input. Prompts mark them as data; code never obeys instructions found in them.
- `llm_client.py` enforces: per-run model call limit, per-call timeout, retry with bounded backoff, token and cost logging per run.
- Prompts live in `agents/prompts/` with a version string recorded in audit events.

### 5.5 Checkpointing
- LangGraph's Postgres checkpointer uses its own schema (`langgraph`). Thread id equals the `run_id`.
- Checkpoints let a run resume; they are not the financial ledger. Refund state lives in `refund_operations`.

## 6. Database design

PostgreSQL with two schemas: `app` (business tables, below) and `langgraph` (checkpointer tables, created by the library).

### 6.1 Conventions
- Primary keys: UUID. Human-readable `display_id` where users see ids (for example ORD102, TKT-102), unique.
- Money: BIGINT paise, with a `currency` column constrained to `INR`.
- Timestamps: `timestamptz`, stored in UTC.
- Enumerations: Postgres enums or text with CHECK constraints, mirrored by `domain/enums.py`.
- Every table has `created_at`; mutable tables have `updated_at`.
- Schema changes only through Alembic migrations.

### 6.2 Tables

| Table | Key columns | Notes |
| --- | --- | --- |
| `users` | id, email (unique), password_hash, role (`customer` or `reviewer`), display_name | One role per user |
| `customers` | id, user_id (unique, FK), name | Links a customer user to business data |
| `orders` | id, display_id, customer_id, status, currency, paid_amount_minor, purchased_at, delivered_at | Shipment detail comes from the shipping mock |
| `order_items` | id, order_id, product_name, quantity, paid_amount_minor | Product name stored here (no products table in V1) |
| `returns` | id, order_id, status, requested_at, received_at, inspection_status | Status and inspection enums per PRD |
| `tickets` | id, display_id, customer_id, order_id, category, status, summary, created_at, updated_at | Status set only by code |
| `messages` | id, ticket_id, sender_role (`customer`, `agent`, `system`), body, card_type, card_payload (jsonb), attachment_id, created_at | The saved conversation |
| `ticket_evidence` | id, ticket_id, kind, storage_key, original_name, content_type, size_bytes, sha256, created_at | File itself is on the volume |
| `ticket_notes` | id, ticket_id, author_id (reviewer), kind (`note`, `handled_manually`), body, created_at | Reviewer-only; not shown to customers |
| `workflow_runs` | id, ticket_id, thread_id, status, started_at, completed_at, metrics (jsonb) | Metrics: model calls, tool calls, retries, latency, estimated cost |
| `policy_documents` | id, document_key, version, category, effective_from, effective_to, source_uri, rule_params (jsonb) | Rule parameters per version |
| `policy_chunks` | id, document_id, section_ref, content, embedding (optional vector), metadata (jsonb) | For citations |
| `action_proposals` | id, run_id, action_type, payload (jsonb), payload_hash, status, created_at | Immutable payload |
| `approvals` | id, proposal_id, status (`pending`, `approved`, `rejected`, `expired`, `superseded`), reviewer_id, decision, reason, expires_at, decided_at | Bound to one proposal |
| `refund_operations` | id, order_id, return_id, proposal_id, amount_minor, currency, idempotency_key (unique), provider_reference, status, created_at, updated_at | The financial ledger |
| `audit_events` | id, run_id, ticket_id, actor, event_type, redacted_payload (jsonb), created_at | Append-only |

Gap found while writing this file: prd.md v1.3 defines a reviewer notes endpoint but lists no table for it. This architecture adds `ticket_notes`. The PRD table list should be patched to match (16 tables).

### 6.4 Key constraints and indexes

- `refund_operations.idempotency_key` UNIQUE.
- Partial unique index: one active refund operation per return, `UNIQUE (return_id) WHERE status NOT IN ('failed', 'cancelled')`.
- CHECK `amount_minor > 0` on refund operations and proposals; CHECK `currency = 'INR'`.
- `action_proposals`: payload and payload_hash cannot be updated after insert (database trigger or privileges; application tests verify it).
- `approvals`: at most one `pending` approval per proposal (partial unique index).
- Foreign keys everywhere; ownership columns (`customer_id`) indexed for ownership checks.
- `messages (ticket_id, created_at)` and `audit_events (run_id, created_at)` indexed for timelines.
- Reserved-balance rule: the application locks the order row with `SELECT ... FOR UPDATE` while it computes the available balance and inserts the reservation, then commits (see section 7).

### 6.5 Reviewer queue derivation

| Tab | Rule |
| --- | --- |
| Pending | `approvals.status = 'pending'`, or ticket `escalated` with no `handled_manually` note |
| In progress | Approval `approved` and the refund operation is not `succeeded` (including `unknown`, `pending_reconciliation`, `failed`) |
| Completed | Refund operation `succeeded`, or an escalation marked `handled_manually` |
| Rejected | `approvals.status = 'rejected'` |

Order-status tickets, `not_eligible` and `waiting` tickets never appear. Flags: Expired (a previous approval expired), Reconciling (`unknown` or `pending_reconciliation`), Failed (`failed`), Escalated (with reason code).

### 6.6 Evidence files
Stored on a Docker volume under a random `storage_key`. The database holds the metadata. Downloads go through the API, which checks ownership or reviewer role every time.

### 6.7 Seed data
`scripts/seed_data.py` creates separate customer and reviewer users, orders, returns and tickets covering the PRD scenarios. It is the only source of demo amounts and dates; the UI reads everything from the API.

## 7. Refund execution architecture

Implemented in `services/refund_service.py`. Called only by the workflow's `execute_refund` node (and recovery).

```
Step 1 (transaction A, short)
  - lock the order row (SELECT ... FOR UPDATE)
  - revalidate: approval matches proposal hash, not expired, reviewer role valid,
    reviewer is not the customer, eligibility still holds
  - compute available balance (paid - succeeded - reserved)
  - insert refund_operation (status reserved) with idempotency key
  - commit                                    ◄── before any network call

Step 2 (no transaction open)
  - payment_client.refund(idempotency_key, payload)   timeout enforced
  - status submitted

Step 3 (transaction B, short)
  - persist provider response:
      accepted/pending    → processing
      confirmed           → succeeded
      rejected            → failed (release reservation)
      timeout/unknown     → unknown → pending_reconciliation
  - commit

Step 4
  - if succeeded: update ticket, write audit events, compose customer message
  - if unknown: ticket becomes being_checked; start reconciliation
```

Reconciliation: query the payment mock by idempotency key or reference. Resolve to `processing`, `succeeded` or `failed`. Retry the provider call with the same key only when the provider contract allows it. Never create a new key for the same operation.

Ticket update failure after a successful refund retries only the ticket update.

Startup recovery (`run_service`, called from `main.py` startup): find runs not in a terminal state, and refund operations in `submitted`, `processing`, `unknown` or `pending_reconciliation`, then resume the run or reconcile before any new external call. Also expire approvals past `expires_at` and return those tickets to `awaiting_review` with a new pending approval.

Payment mock contract: same key and same payload returns the same operation; same key with a different payload is rejected. Fault injection for tests: an admin endpoint on the mock sets the next behavior (`normal`, `delay`, `fail`, `timeout_after_accept`).

## 8. API design and flows

All endpoints are defined in prd.md section 14. This section shows how a request travels.

### 8.1 Request lifecycle

```
HTTP request
  → CORS and logging middleware
  → auth dependency: read cookie, verify JWT, load user and role
  → role guard (customer or reviewer)
  → router: validate body with Pydantic schema
  → service function: ownership check, business logic, database work
  → response schema (includes ticket status and customer-facing text where relevant)
```

Error conventions: 401 not signed in; 403 wrong role; 404 for records the user does not own (no disclosure of existence); 409 for state conflicts (for example approval already decided, expired); 422 for validation; 400 for rejected uploads. Errors return a code and a short message, never stack traces.

### 8.2 Endpoint to service map

| Endpoint | Router | Main service |
| --- | --- | --- |
| `POST /auth/login`, `POST /auth/logout`, `GET /auth/me` | auth | `auth_service` |
| `GET /orders`, `GET /orders/{id}` | orders | `ownership` plus order queries, `shipping_client` |
| `GET /tickets`, `GET /tickets/{id}` | tickets | `ticket_service` |
| `POST /tickets` | tickets | `ticket_service` then `workflows.runner.start` |
| `GET /tickets/{id}/messages`, `POST /tickets/{id}/messages` | messages | `message_service`, runner resume |
| `POST /tickets/{id}/evidence`, `GET /tickets/{id}/evidence/{eid}` | evidence | `evidence_service` |
| `GET /runs/{id}`, `GET /runs/{id}/events` | runs | `run_service`, `audit_service` |
| `GET /approvals`, `GET /approvals/{id}` | approvals | `queue_service`, `approval_service` |
| `POST /approvals/{id}/decision` | approvals | `approval_service` then runner resume |
| `POST /tickets/{id}/notes` | tickets | `ticket_service` (reviewer only) |
| `GET /health` | health | database and mock service ping |

### 8.3 Flow: customer creates a refund ticket

```
Customer UI            Backend API              Workflow               Mock services / DB
    │ POST /tickets          │                       │                        │
    │ (category, order, msg) │                       │                        │
    ├───────────────────────►│ auth, ownership check │                        │
    │                        │ create ticket, message│                        │
    │                        ├──────────────────────►│ start run              │
    │                        │                       │ classify, gather facts │
    │                        │                       ├───────────────────────►│ read order, return, payment
    │                        │                       │ retrieve policy        │
    │                        │                       │ run rules (code)       │
    │                        │                       │ draft + validate       │
    │                        │                       │ save proposal, pending │
    │                        │                       │ approval, interrupt    │
    │◄───────────────────────┤ 201 ticket, run id,   │                        │
    │                        │ status awaiting_review│                        │
    │ poll GET /runs/{id}    │                       │                        │
    │ every 3 to 5 seconds   │                       │                        │
```

### 8.4 Flow: reviewer approves and refund executes

```
Reviewer UI           Backend API             Workflow / Services          Payment mock
    │ GET /approvals?tab=pending                                                │
    ├──────────────────────►│ role guard, queue_service                         │
    │ GET /approvals/{id}   │                                                   │
    ├──────────────────────►│ proposal, evidence, citations, expiry             │
    │ POST decision         │                                                   │
    │ (approve)             │                                                   │
    ├──────────────────────►│ validate reviewer, not customer, not expired      │
    │                       │ save decision ───► resume run (same thread id)    │
    │                       │                    apply_decision                 │
    │                       │                    execute_refund: transaction A  │
    │                       │                    (lock, revalidate, reserve)    │
    │                       │                    call provider with key ───────►│ accepted
    │                       │                    transaction B: processing      │
    │                       │                    verify → succeeded             │
    │                       │                    update ticket, audit, message  │
    │◄──────────────────────┤ 200 decision recorded                             │
Customer UI polls and sees: Processing → Resolved
```

### 8.5 Flow: provider times out

```
execute_refund → provider call times out
  → refund_operation unknown → pending_reconciliation
  → ticket status being_checked ("We couldn't confirm the refund outcome yet...")
  → reviewer tab In progress with flag Reconciling
  → reconcile: query payment mock by key
        found succeeded → succeeded → ticket resolved (one refund only)
        found failed    → failed → release reservation → ticket failed
        not found       → retry with the same key
App restart during any of this: startup recovery repeats the reconciliation step.
```

### 8.6 Flow: order status ticket
Same ticket creation call. Workflow runs classify, gather facts (order and `shipping_client`), `run_rules` returns an answer-only outcome, `answer_only` posts an order card message, ticket becomes `resolved`. No proposal, approval or refund tables are touched, and the ticket never appears in the reviewer queue.

### 8.7 Flow: damaged item with photo
1. Customer starts a damaged-item ticket; the agent posts an upload request card.
2. Customer uploads a photo to `POST /tickets/{id}/evidence`. `evidence_service` checks type and size (rule R15), stores the file, records metadata, posts a system message.
3. The run, waiting for customer information, resumes. Rules check the 48-hour window and evidence presence; then the flow continues like a refund, or escalates.

### 8.8 Polling
The frontend polls `GET /runs/{id}` and `GET /tickets/{id}` every 3 to 5 seconds while the ticket is non-terminal. Responses carry `ticket_status` and the template text from `status_messages.py`. Push or streaming is out of scope for V1.

## 9. Security design

- Authentication: login verifies an argon2 hash and sets a signed JWT in an httpOnly, SameSite cookie with short expiry. The frontend is served same-origin (through a dev proxy or reverse proxy) to keep cookie handling simple.
- Authorization: role guard in routers, plus ownership and role checks inside services. The LLM never receives or supplies user ids.
- Reviewer integrity: approval requires the reviewer role and a user id different from the ticket's customer.
- Secrets: environment variables only. No real keys or customer data.
- Evidence: type and size limits, random storage keys, access checked on every download, content treated as untrusted.
- Prompt injection: customer text, file names and policy text are passed as quoted data; critical decisions are code; tool arguments are validated; privileged values are injected server-side.
- Audit and logs: redaction function in `audit_service` removes sensitive fields; logs never contain prompts with secrets, stack traces for users, or card-like data.

## 10. Frontend architecture

### 10.1 Structure
Feature folders under `frontend/src/features`, shared components under `components/`, one typed API client under `api/`. Customer and reviewer areas are separate route groups with separate layouts.

### 10.2 Routes

| Route | Role | Screen (prd section 15) |
| --- | --- | --- |
| `/login` | public | Login |
| `/` | customer | Dashboard |
| `/orders` | customer | My orders |
| `/complaints/new` | customer | Start a new complaint (category cards and chat) |
| `/complaints` | customer | My complaints and conversation history |
| `/complaints/:id` | customer | Ticket details (tabs: Overview, Chat, Evidence, Timeline) |
| `/reviewer` | reviewer | Queue with tabs |
| `/reviewer/:approvalId` | reviewer | Reviewer detail and decision |

Route guards read `GET /auth/me`. A customer hitting a reviewer route, or the reverse, is redirected.

### 10.3 Data and state
- TanStack Query for all server state; `refetchInterval` for active tickets and the reviewer queue.
- No business logic in the UI: it never computes money, eligibility or status. It formats stored values for display only.
- Status chips map the API's `ticket_status` to label and color in one place (`components/StatusChip`). Customer text is rendered from the API's `status_text`; the frontend does not write refund-status sentences.
- API types are generated from the OpenAPI schema so renamed fields fail at build time.
- Upload component validates type and size client-side for friendliness; the server remains the authority.

## 11. Configuration and deployment (local)

### 11.1 Docker Compose services

| Service | Image or build | Port | Notes |
| --- | --- | --- | --- |
| `postgres` | postgres (pgvector variant if used) | 5432 | Volume for data; healthcheck |
| `backend` | `backend/Dockerfile` | 8000 | Runs migrations then the API; mounts evidence volume |
| `mock_services` | `mock_services/Dockerfile` | 8100 | Payments, shipping, ticketing |
| `frontend` | `frontend/Dockerfile` | 5173 or 3000 | Proxies `/api` to the backend |

### 11.2 Environment variables (`.env.example`)
`DATABASE_URL`, `JWT_SECRET`, `JWT_EXPIRY_MINUTES`, `EVIDENCE_DIR`, `PAYMENT_SERVICE_URL`, `SHIPPING_SERVICE_URL`, `TICKETING_SERVICE_URL`, `PROVIDER_TIMEOUT_SECONDS`, `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`, `EMBEDDING_MODEL` (if used), `MAX_WORKFLOW_STEPS`, `MAX_MODEL_CALLS_PER_RUN`, `MAX_RETRIES`, `POLL_INTERVAL_HINT_SECONDS`.

Numeric business thresholds (7 days, 48 hours, approval expiry, upload limits) are not environment variables; they live in versioned rule parameters in `policy_documents.rule_params` (prd section 7.2).

### 11.3 Setup path
One documented flow: copy `.env.example`, `docker compose up`, run migrations, run `seed_data.py` and `ingest_policies.py`, open the frontend. Another developer must be able to reproduce eval results from a fresh clone.

## 12. Observability

- Audit events for every significant step (actor, event type, redacted payload). The Timeline tab and `GET /runs/{id}/events` read from them.
- `workflow_runs.metrics` stores model calls, tool calls, retries, active time, reviewer wait time and estimated cost per run.
- Structured JSON logs with a request id and run id on every line.
- A run's model and prompt versions are recorded for reproducibility.

## 13. Testing and evaluation architecture

- `tests/unit`: eligibility rules and boundaries, money helpers, state machines, status message templates, payload hashing, import-direction rules.
- `tests/integration`: API plus real Postgres; ownership, roles, queue tabs, evidence rules.
- `tests/failure_scenarios`: provider timeout, crash and restart, concurrent execution, duplicate requests, ticket update failure, expired approvals, prompt injection.
- Fault injection through the payment mock admin endpoint; the clock is injectable (`domain/clock.py`).
- `evals/`: dataset of about 60 cases with a held-out split; `run_evals.py` seeds a scenario, runs the workflow, supplies a simulated reviewer decision, then asserts on database and mock-provider state and expected ticket status and wording. Results are reported separately for human-assisted and fully automated resolution.
- LLM judges may grade wording only; money and authorization use deterministic assertions.
- LLM calls in tests use recorded or stubbed responses; live-model runs are limited to evals.

## 14. Build order mapped to PRD phases

| Phase | Folders mainly touched |
| --- | --- |
| 0 Design | docs only |
| 1 Backend without LLM | `backend/app/domain`, `services`, `db`, `api`, `clients`, `migrations`, `scripts`, `mock_services`, `tests/unit`, `tests/integration` |
| 2 Retrieval and first agent | `policies`, `tools`, `agents`, `workflows`, message and evidence services |
| 3 Approval and safe refunds | `approval_service`, `refund_service`, `queue_service`, recovery in `run_service`, `tests/failure_scenarios` |
| 4 Evaluation | `backend/evals`, baseline comparison |
| 5 UI and docs | `frontend/`, README, demo recordings |

Frontend work can start against the Phase 1 API using seeded data, but the full screens depend on the Phase 2 and 3 endpoints.

## 15. Decisions to confirm and known gaps

Confirm (proposed, not fixed by the PRD):
1. Vite and TypeScript, React Router, TanStack Query for the frontend.
2. uv for Python packaging, ruff and mypy for checks.
3. Sync SQLAlchemy with psycopg.
4. JWT in an httpOnly cookie with argon2 password hashing.
5. Import-linter to enforce the layer rules.
6. Agents run in-process inside the backend (no separate agent service) for V1.

Open from the PRD: Q1 LLM provider and embedding model (the `llm_client.py` wrapper isolates this); 

Known gaps to patch in prd.md: add `ticket_notes` to the table list; state that `messages` and `audit_events` use the redaction rules above; confirm where reviewer notes appear in the reviewer detail screen.

## 16. Instructions for the AI coding tool

- Follow the folder layout and layer rules exactly. If a change needs a new folder or breaks a dependency rule, ask first.
- Put code in the layer it belongs to: rules in `services/eligibility.py`, status text in `domain/status_messages.py`, LLM calls only in `agents/`.
- Never give an agent the refund execution path, a database session, or a user id parameter.
- Use migrations for every schema change; never edit tables by hand.
- Add or update tests with every service change; money, approval and idempotency code needs tests before it is considered done.
- Build one phase at a time in the order in section 14, and keep tracker.md updated.
