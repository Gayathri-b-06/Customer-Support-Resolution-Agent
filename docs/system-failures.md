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

## 2026-10-27 — Pytest default temporary directory is owned by another account

- **Symptom:** Even a parser-only test failed during fixture setup with WinError 5 while pytest scanned `pytest-of-Geetha` under the Windows temporary directory.
- **Cause:** The pytest temporary root belongs to a different Windows account and the current process cannot list it.
- **Fix:** Run pytest with a new, task-specific `--basetemp` directory under the workspace, after verifying that the target does not already exist; ignore that generated directory in Git.
- **Verification:** The parser tests passed (13) using the task-specific workspace temp directory.

## 2026-10-27 — Guarded test fixture would read `.env` when test environment variables are absent

- **Symptom:** The pytest process did not expose `TEST_DATABASE_URL` or `DATABASE_URL`; the guarded fixture used `Settings()`, which would load `.env`.
- **Cause:** The fixture sourced its guarded test connection through application settings instead of requiring process environment values.
- **Fix:** Read only `TEST_DATABASE_URL` and optional `DATABASE_URL` from the process environment. Preserve the local-host and test-database-name checks, and refuse to start when the test URL is missing.
- **Verification:** The environment-only guard test passed. PostgreSQL integration verification is waiting for `TEST_DATABASE_URL` to be available to the test process.

## 2026-10-27 — Initial parser tests assumed a temporary folder always existed

- **Symptom:** Two parser tests failed while checking cleanup after oversized uploads.
- **Cause:** The parser correctly delays directory and temp-file creation until it has accepted the first file bytes; a too-large first chunk can be rejected before any file is written.
- **Fix:** Accept an absent evidence directory as clean, and stream smaller test chunks to measure the maximum amount written before rejection.
- **Verification:** All 13 bounded-parser unit tests passed.

## 2026-10-27 — P1-12 database tests are isolated from the current shell

- **Symptom:** PostgreSQL integration fixtures refused to start because this Codex shell has no `TEST_DATABASE_URL`; running them produced setup errors before any database connection.
- **Cause:** The owner's process-scoped PowerShell variable is not inherited by the separate Codex process.
- **Fix:** Keep the guard environment-only and have the owner run the backend and root pytest commands from the PowerShell process where the dedicated test URL is already set. Never copy the URL into chat or a file.
- **Verification:** The environment-only guard test passed (1); parser tests and all unit tests passed. Full PostgreSQL verification remains pending the owner's run.

## 2026-10-27 — P1-12 first static pass found test cleanup issues

- **Symptom:** Ruff and strict mypy flagged import order, one long assertion, and a redundant cast in the new integration tests; the first import-linter invocation used a nonexistent Python module name.
- **Cause:** The test draft had not completed its final cleanup, and import-linter is installed as the `lint-imports` command.
- **Fix:** Correct the imports and assertion formatting, remove the cast, and invoke the supported `lint-imports` executable.
- **Verification:** Ruff, strict mypy, and import-linter passed; 448 unit tests and 17 bounded-parser tests passed.

## 2026-10-28 — Reused pytest temporary root denied cleanup

- **Symptom:** The guarded full suite ran 573 tests successfully but 47 tests using temporary paths errored with `WinError 5` while pytest tried to remove `backend/.pytest-tmp-p1-12`.
- **Cause:** The same explicitly named pytest base directory was reused, and Windows denied removal of that existing root. The error is in pytest temporary-directory cleanup, not a PostgreSQL assertion.
- **Fix:** Leave that existing directory untouched. For each test command, give pytest a fresh GUID-based base path under `backend/` so the runner creates a new directory rather than clearing the old one; ignore those generated paths in Git.
- **Verification:** Pending rerunning the full suites with fresh GUID-based base directories.

## 2026-10-28 — P1-12 full suite exposed six evidence-test defects

- **Symptom:** With a fresh pytest base directory, the full suite ran without permission errors but six evidence tests failed (614 passed).
- **Cause:** The small-limit test changed only one policy version; multipart encodes NUL in the filename as `%00`; two log assertions did not set the evidence logger level; the foreign-ticket body-read assertion ran after switching back to the owner; and the rollback test monkeypatched the service function at a module that was no longer its call site.
- **Fix:** Update every version for the selected policy document in the test, percent-decode the multipart filename before sanitizing it, set the named logger level in log-capture tests, assert body non-reading while signed in as the foreign customer, and patch the function where the evidence service calls it.
- **Verification:** Pending focused and full-suite reruns in the guarded PostgreSQL PowerShell process.

## 2026-10-28 — Pytest caplog did not capture two service warning assertions

- **Symptom:** After the other P1-12 failures were fixed, two tests still had empty `caplog.text` for expected evidence-service warnings (619 passed).
- **Cause:** The test client and logger capture setup did not reliably expose those warnings through pytest's root capture handler in this environment.
- **Fix:** Spy on the evidence service logger's `warning` method and assert the exact safe message and reason-code arguments, including that filenames, ticket identifiers, and storage paths are absent.
- **Verification:** Pending focused and full-suite reruns in the guarded PostgreSQL PowerShell process.

## 2026-10-28 — PowerShell test command used the wrong virtual-environment path

- **Symptom:** After entering `backend`, PowerShell could not find `\.venv\Scripts\python.exe` at the backend level.
- **Cause:** The virtual environment is in the repository root, one directory above `backend`.
- **Fix:** From `backend`, call `..\.venv\Scripts\python.exe`; from the repository root, call `.\.venv\Scripts\python.exe`.
- **Verification:** Pytest collected all 621 tests from the backend folder; database execution remains for the owner's PowerShell session.

## 2026-11-05 — Git stage path did not match the current directory

- **Task:** P1-14 follow-up.
- **Symptom and cause:** A stage command used the repository-root path while PowerShell was in `backend`, so Git staged nothing.
- **Fix:** Retry with the backend-relative path; only `app/api/errors.py` was staged.
- **Prevention:** Match Git paths to the shell's working directory and inspect the staged list before committing.

## 2026-11-05 — P1-15 Git index write was denied

- **Symptom and cause:** The first tracker-only commit attempt could not create `.git/index.lock` because the workspace permission boundary denied Git metadata writes.
- **Fix:** Retry the already-authorized commit with reviewed Git write access; only `docs/tracker.md` was staged and committed.
- **Prevention:** Use the approved Git write path when a workspace permits file edits but restricts `.git` metadata.

## 2026-11-05 — P1-15 integration run overlapped a schema reset

- **Symptom and cause:** An initial status-service run showed migration/schema errors and timestamp assertions; a second pytest process had started before the first finished, and the fixed test clock was earlier than database-generated timestamps.
- **Fix:** Reran only one suite at a time and moved the test clock later than the generated timestamps; the focused status suite passed.
- **Prevention:** Keep the pytest session id and wait for completion before another database suite; use fixed test times after database-created defaults.

## 2026-11-05 — P1-15 process inspection was blocked

- **Symptom and cause:** The Windows process query returned `Access denied` under the workspace permission boundary.
- **Fix:** Used the local PowerShell process list instead; no Python test process remained active.
- **Prevention:** Prefer process inspection available within the workspace permissions.

## 2026-11-05 — P1-15 wording test used a non-enum run status

- **Symptom and cause:** A PRD 11.5 row used `waiting` as a run status, but the domain enum does not include it; a test assertion failed.
- **Fix:** Used `completed` for the run status in the test data, consistent with the existing approved documentation proposal; no PRD or runtime rule changed.
- **Prevention:** Validate status-table test values against domain enums while preserving approved documentation proposals.

## 2026-11-05 — P1-15 staged diff check found an extra EOF blank line

- **Symptom and cause:** The staged diff check found an extra blank line at the end of the new integration test; the commit command continued because PowerShell ran the next statement.
- **Fix:** Removed the extra line and reran the staged diff check before a whitespace-only follow-up commit.
- **Prevention:** Stop a commit sequence when any validation command fails, and check untracked files after staging.

## 2026-11-05 — P1-15 root Ruff command used a backend-relative Python path

- **Symptom and cause:** PowerShell could not find `..\.venv\Scripts\python.exe` from the repository root.
- **Fix:** Reran Ruff with the root-relative `\.venv\Scripts\python.exe` path.
- **Prevention:** Select the virtualenv path based on the current working directory.

## 2026-11-06 — P1-16 OpenAPI response helper typing failed strict checks

- **Symptom and cause:** Ruff flagged a long health description, and mypy rejected the shared response mapping type expected by FastAPI.
- **Fix:** Wrapped the description and annotated the helper with FastAPI-compatible response mapping types.
- **Prevention:** Check helper annotations against the framework decorator signatures when adding shared OpenAPI metadata.

## 2026-11-06 — P1-16 snapshot contract tests exposed checker and metadata gaps

- **Symptom and cause:** The first focused snapshot run found a recursive portability-helper argument mismatch and `/auth/me` still had FastAPI's default 422 schema because its route omitted explicit 422 metadata.
- **Fix:** Corrected the helper signature and documented `/auth/me` 422 with the shared structured error response model; this changes OpenAPI metadata only.
- **Prevention:** Run the focused snapshot checks against every operation and verify framework-generated default responses are explicitly overridden where required.

## 2026-11-06 — P1-16 new helper failed Ruff and strict mypy

- **Symptom and cause:** Ruff found import/line formatting issues, while mypy found untyped JSON parsing and a `Mapping` to `dict` mismatch in the new snapshot helper.
- **Fix:** Sorted imports, wrapped long expressions, and added explicit typed conversions; the 20 focused tests, Ruff and strict mypy now pass.
- **Prevention:** Run lint and strict typing as soon as a shared test helper is introduced.

## 2026-11-06 — P1-16 full suite found a stale OpenAPI path assertion

- **Symptom and cause:** The full backend suite had one failure because an existing unit test still expected `/tickets/{display_id}` after the approved OpenAPI placeholder rename to `/tickets/{ticket_id}`.
- **Fix:** Not applied; the test was left unchanged pending owner direction because the approved path-name instruction also said all tests should remain unchanged.
- **Prevention:** Locate OpenAPI assertions before renaming documented placeholders and clarify whether those schema-only expectations may be updated.

## 2026-11-06 — P1-16 approved schema assertion update

- **Symptom and cause:** Both backend full-suite commands reproduced the stale placeholder assertion; the owner approved updating its expected schema key.
- **Fix:** Changed only that OpenAPI test expectation from `{display_id}` to `{ticket_id}`; runtime routes and URL values remain unchanged.
- **Prevention:** Keep schema-only tests aligned with the owner's approved OpenAPI parameter names.

## 2026-11-07 — P1-17 walkthrough verification failures

- **Symptom:** The first walkthrough run hit a Windows temporary-folder permission error and the photo upload returned 422.
- **Cause:** The mock log file was still open during folder cleanup, and FastAPI received the fixed-clock class instead of a clock instance.
- **Fix:** Stop the mock before leaving the temporary directory and override the clock dependency with `lambda: FixedClock()`; the guarded walkthrough then passed 8/8 in about 11 seconds.
- **Prevention:** Close subprocess resources before temp cleanup and return dependency instances from test overrides.

## 2026-11-07 — P1-17 walkthrough assumed one list response field

- **Symptom:** The walkthrough stopped while checking customer order ownership.
- **Cause:** The order response uses `display_id`; only ticket list items use `order_id`.
- **Fix:** Check the correct response field for each list, then rerun the walkthrough successfully.
- **Prevention:** Verify response schemas before writing end-to-end assertions.

## 2026-11-07 — P1-17 import-linter command used a module name

- **Symptom:** `python -m lint_imports` stopped because that module is not installed.
- **Cause:** This repository exposes import-linter as the `lint-imports` command.
- **Fix:** Use the project virtual-environment executable `..\.venv\Scripts\lint-imports.exe` from `backend`; it passes all four contracts.
- **Prevention:** Follow the recorded executable command instead of guessing a Python module name.

## 2026-11-07 — P1-17 failure-log path was relative to the wrong folder

- **Symptom:** Appending to `docs/system-failures.md` failed while the shell was inside `backend`.
- **Cause:** The log path was given as a project-root-relative path from the backend directory.
- **Fix:** Append from the project root; the failure entries are now recorded.
- **Prevention:** Use the repository-root working directory for documentation paths.

## 2026-11-07 — P1-17 root test command used a backend-relative interpreter path

- **Symptom:** PowerShell could not find `..\\.venv\\Scripts\\python.exe` from the project root.
- **Cause:** The backend-relative path was reused after changing the working directory.
- **Fix:** Use `.`\\.venv`\\Scripts`\\python.exe` from the project root.
- **Prevention:** Match the virtual-environment path to the current directory.

## 2026-11-07 — P1-17 repeated root interpreter path mistake

- **Symptom:** The final project-root test rerun again could not find the interpreter.
- **Cause:** I typed the parent-relative `..\\.venv` path instead of the root-relative `.` path.
- **Fix:** Reran with `.` plus `.venv\\Scripts\\python.exe`; the command completed successfully.
- **Prevention:** Verify the full command against the current working directory before starting a long suite.

## 2026-11-07 — P1-17 test session handle expired

- **Symptom:** Polling an earlier root pytest session returned an unknown process id without its final report.
- **Cause:** The command session ended before its output was retrieved.
- **Fix:** Checked that no Python test process remained and reran the root suite; it completed with 757 passing tests.
- **Prevention:** If a session handle expires, verify no test remains active and rerun the command to capture a final result.
### 2026-11-07 — P1-17
- What went wrong: Git could not create `.git/index.lock` while staging the reviewed files.
- Cause: the sandbox denied Git write access to repository metadata.
- Fix: retry the explicitly requested staging and commit with repository write permission.
- Avoid next time: check Git metadata permissions before staging in the restricted shell.
