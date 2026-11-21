# Shipping delays policy

```json
{
  "document_key": "shipping-delays",
  "version": "v1",
  "category": "order_status",
  "effective_from": "2025-01-01T00:00:00+00:00",
  "effective_to": null,
  "source_reference": "Synthetic policy library / shipping delays / v1",
  "rule_params": {"return_window_days": 7, "damage_report_window_hours": 48, "approval_expiry_hours": 24, "reconciliation_max_age_hours": 24, "evidence_max_bytes": 5242880, "evidence_allowed_types": ["image/jpeg", "image/png"], "store_timezone": "Asia/Kolkata", "currency": "INR"}
}
```

## 1. Verified shipping status

Order-status inquiries report the latest verified order and shipment details. If those details are unavailable, the case requests clarification or escalates. An order-status inquiry does not begin a refund or enter the approval queue.

## 2. Shared rule values

A standard return is considered within 7 calendar days of delivery. A damaged-item report was recorded within 48 hours of delivery. Approval expires after 24 hours. The reconciliation age limit is 24 hours. The maximum file size is 5 MB (5,242,880 bytes). Accepted evidence types are image/jpeg and image/png. Store business dates use Asia/Kolkata and refund currency is INR.

## 3. Rule parameters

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
