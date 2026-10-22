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
