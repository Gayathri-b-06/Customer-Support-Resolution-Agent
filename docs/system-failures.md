# System failures and fixes

Purpose: record observed system failures, their confirmed causes, and safe fixes.
Never add passwords, connection strings, tokens, personal data, or other secrets.

## Entry format

- **Date:** when the issue was observed.
- **Symptom:** the safe, user-visible failure.
- **Cause:** the confirmed technical cause.
- **Fix:** the minimal corrective action.
- **Verification:** the command or result that confirms the fix.

## 2026-10-22 — Database health check failed

- **Symptom:** The backend health endpoint reported the database component as failed.
- **Cause:** A reserved `@` character in the PostgreSQL password was not percent-encoded in the database URL, so the URL parser treated part of the password as the hostname.
- **Fix:** Percent-encode the reserved character in the password component only (`@` becomes `%40`); preserve the database user, host, port, database name, and password value.
- **Verification:** A SQLAlchemy connection using the environment configuration executed `SELECT 1` successfully, and the backend health endpoint reported the database component as `ok`.

## 2026-10-22 — Mock-service health check failed

- **Symptom:** The backend health endpoint reported the mock-service component as failed while the database component was healthy.
- **Cause:** The mock service was unavailable to the backend on its configured local health endpoint.
- **Fix:** Start the mock service on its configured local port before starting or checking the backend.
- **Verification:** Request the mock-service `/health` endpoint, then request the backend `/health` endpoint and confirm both components report `ok`.

## 2026-10-27 — Ticket timestamp test compared timezone spellings

- **Symptom:** The ticket creation integration test failed when it compared the returned timestamp text to a UTC `Z` string.
- **Cause:** PostgreSQL returned the same fixed instant with its session timezone offset (`+05:30`), so the text differed even though the instant was correct.
- **Fix:** Compare parsed, timezone-aware datetime values rather than requiring one JSON timezone spelling.
- **Verification:** `tests/integration/test_orders_tickets.py` passed (9 tests) after comparing aware datetime values.

## 2026-10-27 — New endpoint code failed initial lint and typing checks

- **Symptom:** Ruff reported import ordering, long lines, and an unused import; mypy reported an evidence-kind response type mismatch.
- **Cause:** The first implementation pass had formatting issues and a database string needed narrowing to the response schema's allowed values.
- **Fix:** Format the imports and long expressions, remove the unused import, and validate/cast evidence kinds at the schema boundary.
- **Verification:** Ruff and strict mypy passed after the formatting/type fixes.

## 2026-10-27 — Retry test kept its collision override active

- **Symptom:** The test for a non-display-ID integrity error received the retry-exhaustion response.
- **Cause:** The preceding half of that test still monkeypatched the numeric maximum to force a ticket-ID collision.
- **Fix:** Restore the real numeric maximum query before injecting the unrelated integrity error.
- **Verification:** `tests/integration/test_orders_tickets.py` passed (12 tests) after restoring the real maximum query.

## 2026-10-27 — Ticket status-filter test expected every seed row

- **Symptom:** The backend-wide suite failed because the `received` filter returned 12 tickets, not 15.
- **Cause:** Three of the customer's seeded order-status tickets are `resolved`, so the filtered total should exclude them.
- **Fix:** Assert the seeded `received` subset count and verify every returned row has that status.
- **Verification:** The focused integration file passed (14 tests), and the full suite passed from both backend and project root (549 tests each).

## 2026-10-27 — Git could not create a task branch

- **Symptom:** `git switch -c` failed because Git could not create a ref lock under `.git`.
- **Cause:** The current workspace permission profile allows reading `.git` but denies writing there.
- **Fix:** Request an approved Git write operation for the task branch, staging, and commit.
- **Verification:** The approved Git operation created `codex/p1-10-orders-tickets`; task files were staged on that branch.

## 2026-10-27 — Internal-message endpoint test inspected deferred routes incorrectly

- **Symptom:** The message integration test first reported a route missing despite successful POST requests; a follow-up run then found a stale reference to the removed route set.
- **Cause:** This FastAPI version keeps included routers deferred, so direct iteration over `app.routes` did not expose their paths as expected, and the first edit left one assertion using the deleted local variable.
- **Fix:** Check the generated OpenAPI paths for the customer GET/POST routes and confirm no internal route is exposed; remove the stale assertion.
- **Verification:** The affected internal-message integration test passed (1 test).

## 2026-10-27 — P1-11 static checks found typing and formatting issues

- **Symptom:** Ruff found an unused import and a long test decorator line; strict mypy rejected SQLAlchemy's generic result row count, typed access to the FastAPI app override map, and an implicit package re-export.
- **Cause:** The initial code used result metadata without a declared type, accessed a dependency override through Starlette's broad ASGI type, and reached a repository module through a service namespace.
- **Fix:** Use `UPDATE ... RETURNING` to identify the updated ticket, cast the test client's app to `FastAPI`, import the repository module directly, and clean the test imports/formatting.
- **Verification:** Ruff and strict mypy passed after the fixes; targeted transaction tests passed (2), and both full suites passed (572 tests each).
