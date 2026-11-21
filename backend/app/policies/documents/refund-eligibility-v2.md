# Refund eligibility policy

```json
{
  "document_key": "refund-eligibility",
  "version": "v2",
  "category": "refund_request",
  "effective_from": "2025-01-01T00:00:00+00:00",
  "effective_to": null,
  "source_reference": "Synthetic policy library / refund eligibility / v2",
  "rule_params": {"return_window_days": 7, "damage_report_window_hours": 48, "approval_expiry_hours": 24, "reconciliation_max_age_hours": 24, "evidence_max_bytes": 5242880, "evidence_allowed_types": ["image/jpeg", "image/png"], "store_timezone": "Asia/Kolkata", "currency": "INR"}
}
```

## 1. Standard-return eligibility

A standard return is considered when it is requested within 7 calendar days of the recorded delivery date in Asia/Kolkata. Delivery is Day 0; a request on Day 8 or later is outside this policy. A missing or unverifiable delivery date requires escalation.

## 2. Condition and amount

Standard returns need recorded inspection information. A received return with a passed inspection may be considered; an unknown condition needs clarification or escalation, and a failed inspection is ineligible. The code uses INR integer paise for the paid amount of returned items only. Shipping fees are not refunded and replacements are not offered.

## 3. Approval and shared rule values

Every refund needs authorized human approval and that approval expires after 24 hours. The reconciliation age limit is 24 hours. A damaged-item report was recorded within 48 hours of delivery. The maximum file size is 5 MB (5,242,880 bytes). Accepted evidence types are image/jpeg and image/png. Store business dates use Asia/Kolkata and refund currency is INR.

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
