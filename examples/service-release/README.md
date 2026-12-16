# Example: Governed Microservice Release Pipeline

This directory demonstrates all four ASGA layers on a realistic backend software
engineering workflow—rolling out `checkout-api` `v2.4.0` alongside an existing,
grandfathered `auth-service` `v2.3.0` deployment.

## Scenario

- **Policy (`../../asga.policy.json`):**
  - Prospective plan cutoff: `2026-01-01` (caps initial canary at `10%`, minimum soak `30` minutes, allowed regions `us-east-1` and `eu-west-1`, `p95 <= 250ms`, `error_rate <= 0.01`).
  - Prospective release cutoff: `2.4.0`.
- **Grandfathered artifacts (untouched history):**
  - [changes/plan-2025-11-15-legacy.json](changes/plan-2025-11-15-legacy.json): Historical `2025-11-15` rollout plan using a `25%` initial canary—passes preflight because its date precedes `2026-01-01`.
  - [deploy/auth-service.json](deploy/auth-service.json): Existing `v2.3.0` service in [releases.json](releases.json)—passes `check-release` without requiring retroactive receipts.
- **Prospective governed release (`checkout-api` `v2.4.0`):**
  - [changes/plan-2026-03-10-checkout-v240.json](changes/plan-2026-03-10-checkout-v240.json): Conforms to the `<= 10%` canary and `>= 30m` soak rules.
  - [receipts/checkout-v240.benchmark.json](receipts/checkout-v240.benchmark.json): Baseline-controlled integration & canary metrics (`p95 = 142.5ms` vs. baseline `158.0ms`, `error_rate = 0.0012`).
  - [receipts/checkout-v240.assurance.json](receipts/checkout-v240.assurance.json): Independent `direct_api` review receipt (`advisory_only: true`) bound to the benchmark report's `SHA-256`.
  - [CHANGELOG.md](CHANGELOG.md) & [RUN_NOTES.md](RUN_NOTES.md): Verified writeback records.
  - [receipts/checkout-v240.release.json](receipts/checkout-v240.release.json): Explicit human release approval binding [deploy/checkout-api.json](deploy/checkout-api.json) and the benchmark report by `SHA-256`.
