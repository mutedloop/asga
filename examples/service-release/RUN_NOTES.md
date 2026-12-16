# Engineering Run Notes

## CHK-2026-03-10-V240 — Checkout API Connection-Pool & Retry Refactor

- **Hypothesis:** Bounding per-worker DB connection acquisition and idempotent retry jitter reduces tail p95 latency below 150ms without raising error rate.
- **Preflight:** `PASS` (`canary_traffic_pct=5%`, `soak_minutes=45`, `us-east-1` + `eu-west-1`).
- **Matched baseline comparison:** `v2.4.0` achieved `142.5ms` p95 (vs. `158.0ms` on `v2.3.4` control) and `0.0012` error rate (`integration_tests_passed=true`).
- **Assurance receipt:** Verified `direct_api` receipt at `receipts/checkout-v240.assurance.json` (`recommendation=proceed_to_release`, `confidence=0.93`, `advisory_only=true`).
- **Decision:** Approved by release lead for `v2.4.0` production rollout.
