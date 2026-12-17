# Customer Support Resolution Agent

An in-progress portfolio project for a synthetic online electronics retailer. The system will gather verified support facts, apply deterministic business rules, require human approval for refunds, and use mock external services.

The project is currently in Phase 0: repository setup. Application code and run commands will be added task by task.

## Limitation

Reviewer All Tickets shows customer names to reviewers by design; no emails, messages, notes or evidence.

## Local payment mock address

Set `PAYMENT_SERVICE_URL` to `http://127.0.0.1:8100/payments` when using the local mock. The mock binds to IPv4 loopback; on Windows, `localhost` may resolve to IPv6 and fail to reach that listener.
