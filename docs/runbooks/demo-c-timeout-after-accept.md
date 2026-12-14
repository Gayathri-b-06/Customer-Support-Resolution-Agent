# Demo C: timeout after provider accepts

This run uses synthetic order `ORD-DEMO-2`. It demonstrates a lost/late payment
response, a single provider operation, and startup reconciliation. The first
provider lookup changes the accepted mock record to confirmed; startup recovery
then records the verified refund as succeeded.

## 1. Check this PowerShell session

Run from the repository root. Do not print `DATABASE_URL`; the seeder checks it
before opening a connection and refuses any database except local `support_agent`.

```powershell
foreach ($name in "DATABASE_URL", "PAYMENT_SERVICE_URL", "SHIPPING_SERVICE_URL", "PROVIDER_TIMEOUT_SECONDS") {
    $value = [Environment]::GetEnvironmentVariable($name)
    "{0}: {1}" -f $name, (-not [string]::IsNullOrWhiteSpace($value))
}

if ([string]::IsNullOrWhiteSpace($env:DATABASE_URL)) { throw "Set DATABASE_URL for the local support_agent database first" }
if ([string]::IsNullOrWhiteSpace($env:PAYMENT_SERVICE_URL)) { throw "Set PAYMENT_SERVICE_URL first" }
if ([string]::IsNullOrWhiteSpace($env:SHIPPING_SERVICE_URL)) { throw "Set SHIPPING_SERVICE_URL first" }
if ([string]::IsNullOrWhiteSpace($env:PROVIDER_TIMEOUT_SECONDS)) { throw "Set PROVIDER_TIMEOUT_SECONDS first" }
if ($env:PAYMENT_SERVICE_URL.TrimEnd('/') -ne "http://127.0.0.1:8100/payments") { throw "PAYMENT_SERVICE_URL must be http://127.0.0.1:8100/payments" }
if ($env:SHIPPING_SERVICE_URL.TrimEnd('/') -ne "http://127.0.0.1:8100/shipping") { throw "SHIPPING_SERVICE_URL must be http://127.0.0.1:8100/shipping" }
```

**Screenshot 1:** the four presence checks and successful URL checks. Keep the
database URL value out of the screenshot.

## 2. Preview and insert the synthetic order

```powershell
Push-Location .\backend
try {
    ..\.venv\Scripts\python.exe -m scripts.seed_demo_refund --order-id ORD-DEMO-2 --dry-run
    if ($LASTEXITCODE -ne 0) { throw "Demo order dry run failed" }
} finally {
    Pop-Location
}
```

Review the preview: Ananya Rao, INR 249900 paise, delivered order, and received
return with inspection passed. Then insert exactly one order, item, and return:

```powershell
Push-Location .\backend
try {
    ..\.venv\Scripts\python.exe -m scripts.seed_demo_refund --order-id ORD-DEMO-2
    if ($LASTEXITCODE -ne 0) { throw "Demo order insert failed" }
} finally {
    Pop-Location
}
```

The dry run writes nothing. The real command writes to the guarded local dev
database. The fixture timestamp matches the fixed-clock seeder regression; the
real seeder uses the current clock minus three days. The shipping route does not
return `delivered_at`, so this timestamp is fixture metadata rather than a
workflow input.

Verify the explicit shipping route before using the order:

```powershell
Invoke-RestMethod -Method Get -Uri "$($env:SHIPPING_SERVICE_URL.TrimEnd('/'))/orders/ORD-DEMO-2"
```

Expect `status=delivered`, carrier `Synthetic Parcel`, and tracking reference
`MOCK-ORD-DEMO-2`.

**Screenshot 2:** the dry-run preview. **Screenshot 3:** the shipping response.
**Screenshot 4:** the successful insert message. In the app, log in as Ananya,
create a refund request for `ORD-DEMO-2`, and capture the new ticket and pending
approval in the reviewer queue.

## 3. Arm the one-shot payment fault immediately before approval

Keep the backend and mock services running. Run this command, then immediately
approve the pending item in the reviewer UI. The delay is one second longer than
the configured provider timeout and must remain at most 30 seconds.

```powershell
$timeoutSeconds = [double]$env:PROVIDER_TIMEOUT_SECONDS
$delaySeconds = $timeoutSeconds + 1
if ($delaySeconds -gt 30) { throw "Provider timeout is too long for the mock fault control" }
$mockBase = $env:PAYMENT_SERVICE_URL.TrimEnd('/') -replace '/payments$', ''
$body = @{ behavior = "timeout_after_accept"; delay_seconds = $delaySeconds } | ConvertTo-Json
Invoke-RestMethod -Method Put -Uri "$mockBase/admin/payments/next-behavior" -ContentType "application/json" -Body $body
```

This calls `PUT /admin/payments/next-behavior` with
`{"behavior":"timeout_after_accept","delay_seconds":N}`. The mock consumes
the setting once on the next valid `POST /payments/refunds`; the mock stores an
`accepted` operation before delaying the response.

**Screenshot 5:** the arm command's response. **Screenshot 6:** reviewer approval
and then the customer ticket showing **Being checked**. Do not click Approve
again.

## 4. Read the saved operation and look it up in the mock

In pgAdmin connected to the dev `support_agent` database, run this read-only
query:

```sql
SELECT
    t.display_id AS ticket_id,
    o.display_id AS order_id,
    ro.status AS refund_status,
    ro.idempotency_key,
    ro.provider_reference,
    ro.amount_minor,
    ro.currency,
    ro.created_at,
    ro.updated_at
FROM app.refund_operations AS ro
JOIN app.orders AS o ON o.id = ro.order_id
JOIN app.tickets AS t ON t.order_id = o.id
WHERE o.display_id = 'ORD-DEMO-2'
ORDER BY ro.created_at DESC;
```

Copy the `idempotency_key` from this synthetic operation into the next command.
It is an identifier, not a provider secret. The query uses the demo order, so no
ticket placeholder needs editing.

```powershell
$key = Read-Host "Paste the idempotency_key from the refund_operations query"
if ([string]::IsNullOrWhiteSpace($key)) { throw "An idempotency key is required" }
$mockBase = $env:PAYMENT_SERVICE_URL.TrimEnd('/') -replace '/payments$', ''
Invoke-RestMethod -Method Get -Uri "$mockBase/payments/refunds/by-key/$([uri]::EscapeDataString($key))"
```

**Screenshot 7:** the SQL row showing one operation, its status and key. Before
the mock lookup, the backend row should still be `pending_reconciliation`.
**Screenshot 8:** the first mock lookup response showing the same key's provider
record with status `confirmed`.

## 5. Restart the backend and verify startup reconciliation

Startup recovery visits all recoverable refund operations in this dev database,
not only `ORD-DEMO-2`. Check for other operations awaiting recovery before
restarting. Stop only the backend process with Ctrl+C, leave PostgreSQL and the
mock running, then restart it in the same backend terminal so its process
environment is preserved:

```sql
SELECT status, count(*) AS operation_count
FROM app.refund_operations
WHERE status IN ('reserved', 'submitted', 'processing', 'unknown', 'pending_reconciliation')
GROUP BY status
ORDER BY status;
```

This read-only query shows counts only. **Screenshot 9:** these counts before
restart, so other recovered operations are visible in the demo record.

```powershell
Push-Location .\backend
try {
    ..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
} finally {
    Pop-Location
}
```

Startup recovery looks up the operation using its saved idempotency key. Since
the first lookup in step 4 changed the provider record to `confirmed`, recovery
verifies that result and saves the operation as `succeeded`, the ticket as
**Resolved**, and the run as `completed`. The same-key replay returns that same
provider operation; it does not create another record.

**Screenshot 10:** backend startup/recovery output. **Screenshot 11:** the SQL
row after restart showing the same idempotency key, one operation, and
`succeeded`. **Screenshot 12:** the repeated mock lookup showing the same
provider reference and `confirmed` status. **Screenshot 13:** the customer
ticket showing **Resolved** with its saved refund confirmation.
