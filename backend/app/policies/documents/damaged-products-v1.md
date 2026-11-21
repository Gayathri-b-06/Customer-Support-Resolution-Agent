# Damaged products policy

```json
{
  "document_key": "damaged-products",
  "version": "v1",
  "category": "damaged_item",
  "effective_from": "2025-01-01T00:00:00+00:00",
  "effective_to": null,
  "source_reference": "Synthetic policy library / damaged products / v1",
  "rule_params": {"return_window_days": 7, "damage_report_window_hours": 48, "approval_expiry_hours": 24, "reconciliation_max_age_hours": 24, "evidence_max_bytes": 5242880, "evidence_allowed_types": ["image/jpeg", "image/png"], "store_timezone": "Asia/Kolkata", "currency": "INR"}
}
```

## 1. Damage reports

A damaged-item report is considered when it is recorded within 48 hours of delivery. The report needs a description and a photo. Missing evidence can be requested as additional information; conflicting facts, an outside-window report, or an unverifiable delivery requires escalation.

## 2. Return and review

Damage confirmation still requires a return recorded as received and an inspection passed before a refund can execute. A failed damage inspection requires escalation. Every refund needs authorized human approval. Shipping fees are not refunded and replacements are not offered.

## 3. Shared rule values

A standard return is considered within 7 calendar days of delivery. Approval expires after 24 hours. The reconciliation age limit is 24 hours. The maximum file size is 5 MB (5,242,880 bytes). Accepted evidence types are image/jpeg and image/png. Store business dates use Asia/Kolkata and refund currency is INR.

## 4. Rule parameters

| Name | Value |
| --- | --- |
| `return_window_days` | 7 |
| `damage_report_window_hours` | 48 |
| `approval_expiry_hours` | 24 |
| `reconciliation_max_age_hours` | 24 |
| `evidence_max_bytes` | 5242880 |
| `evidence_allowed_types` | ["image/jpeg", "image/png"] |
| `store_timezone` | "Asia/Kolkata" |
| `currency` | "INR" |
