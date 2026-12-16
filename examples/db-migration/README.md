# Example: Zero-Code Declarative Governance for Database Migrations

This example demonstrates **Enhancement 2 (Declarative `plan_rules` & `metric_gates`)**
and **Enhancement 3 (`mint-release-receipt`)** — governing **PostgreSQL schema
migrations** purely via JSON in [asga.policy.json](asga.policy.json) without
writing or forking any Python validator code.

## Policy Highlights (`enforce_rollout_preset: false`)

- **`plan_rules`:**
  - `migration.engine` in `["postgresql-16", "postgresql-17"]` (`always`)
  - `migration.lock_timeout_ms` in `[100, 2000]` (`prospective`, overridable via `lock_override_authorization`)
  - `migration.backward_compatible == true` (`prospective`)
  - `migration.backup_snapshot_verified == true` (`always`)
- **`metric_gates`:**
  - `candidate.zero_data_loss == true`
  - `candidate.migration_duration_ms <= 5000.0`
  - `candidate.query_p95_ms` regresses by at most **`5.0%`** vs. `baseline_control.query_p95_ms`

## Run It

```bash
# 1. Preflight the prospective migration plan
python3 -m asga preflight \
  --plan examples/db-migration/changes/plan-2026-04-02-users-idx.json \
  --policy examples/db-migration/asga.policy.json

# 2. Verify release lineage (minted via `python3 -m asga mint-release-receipt`)
python3 -m asga check-release \
  --manifest examples/db-migration/releases.json \
  --policy examples/db-migration/asga.policy.json
```
