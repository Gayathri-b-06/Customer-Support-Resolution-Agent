# Refund eligibility policy — archived version

```json
{
  "document_key": "refund-eligibility",
  "version": "v1",
  "category": "refund_request",
  "effective_from": "2023-01-01T00:00:00+00:00",
  "effective_to": "2025-01-01T00:00:00+00:00",
  "source_reference": "Synthetic policy library / refund eligibility / archived v1",
  "rule_params": {"return_window_days": 14, "damage_report_window_hours": 48, "approval_expiry_hours": 24, "reconciliation_max_age_hours": 24, "evidence_max_bytes": 5242880, "evidence_allowed_types": ["image/jpeg", "image/png"], "store_timezone": "Asia/Kolkata", "currency": "INR"}
}
```

## 1. Archived standard-return eligibility

This archived version considered a standard return requested within 14 calendar days of the recorded delivery date. The delivery date was Day 0, and a missing delivery date required human review.

## 2. Shared rule values

A damaged-item report was recorded within 48 hours of delivery. A reviewer approval expires after 24 hours. The reconciliation age limit is 24 hours. The maximum file size is 5 MB (5,242,880 bytes). Accepted evidence types are image/jpeg and image/png. Store business dates use Asia/Kolkata and refund currency is INR.

## 3. Rule parameters

| Name | Value |
| --- | --- |
| `return_window_days` | 14 |
| `damage_report_window_hours` | 48 |
| `approval_expiry_hours` | 24 |
| `reconciliation_max_age_hours` | 24 |
| `evidence_max_bytes` | 5242880 |
| `evidence_allowed_types` | ["image/jpeg", "image/png"] |
| `store_timezone` | "Asia/Kolkata" |
| `currency` | "INR" |
