# Starter packs

Choose **one** release policy for a new project. The loop is independent and
can accompany either. These are inputs, not production approvals. Install ASGA
from a reviewed checkout (`python3 -m pip install .` from its root), then copy
the contents of your chosen directory into an **empty consumer directory**.
Run the commands below there. No schema validator or external reviewer is needed
to try the packs.

| Directory | Choose when | Customize before use |
| --- | --- | --- |
| [service-release](service-release/) | Staged traffic rollout | Regions, canary cap, soak time, latency and error budgets |
| [db-migration](db-migration/) | Schema changes with staging replay | Engine list, lock timeout, backup verification, duration and p95 regression limits |
| [bounded-refactor-loop](bounded-refactor-loop/) | Independent refactor branches | Campaign slug, branch list, iteration and active-time caps, retry allowance |

## Release policies

```sh
python3 -m asga check-governance --policy asga.policy.json
python3 -m asga preflight --policy asga.policy.json --plan plan.pass.json
python3 -m asga preflight --policy asga.policy.json --plan plan.fail.json
```

The last command must fail: a 25% canary exceeds 10%, or a 3000 ms lock
timeout exceeds 2000 ms. Both fixtures are dated exactly at the inclusive
cutoff. Start a **new** plan with your own ID, service, creation date and
measurements. Adjust `protected_paths` to the consumer root; add your governed
documents, required tokens and skill lock as applicable. The migration pack
replaces the rollout preset, not the writeback or human authorization gates.

For complete worked examples see [service release](../service-release/) and
[database migration](../db-migration/). Manifest references resolve relative
to `releases.json`. Collect real baseline and candidate evidence, record results,
decision, changelog and run notes, and obtain advisory assurance
(`advisory_only: true`). Only a human can authorize production. After review,
mint a new receipt and run `python3 -m asga check-release --manifest releases.json --policy asga.policy.json`.
Never reuse the sample approvals.

## Bounded loop

```sh
python3 start.py campaign.fail.json invalid-state.json
python3 start.py campaign.json campaign-state.json
python3 -m asga budget status --state campaign-state.json
python3 -m asga budget record --state campaign-state.json --branch billing --stage plan --outcome pass --detail "Plan reviewed"
```

The first command must reject zero iterations without creating a ledger.
The second creates a fresh ledger, refusing to overwrite one. The final command
is a dry exercise in this new project. In real work record actual outcomes in
order: `plan`, `preflight`, `execute`, `verify`, `writeback`. A second failure
at one stage blocks that branch under the sample budget. Mark a successful
writeback `--converged` only after verification; success stops at
`awaiting_human_approval`, never deployment.

## Upgrades

1. Diff the next tagged pack against the version you adopted. Merge selected
   changes into your policy; preserve local constraints and evidence.
2. For new prospective controls, advance `prospective_plan_cutoff` to the first
   governed date and `prospective_release_cutoff` to the first governed version
   as appropriate. These are global thresholds, not per-rule history. Replay
   older releases under their archived policy too. `always` rules, region and SLO
   checks are not date-grandfathered. Do not backdate plans or rewrite historical
   configs, manifests or receipts to make checks pass.
3. Exercise passing and failing cases on both sides of each changed boundary,
   rerun governance and release validation, and review the diff before adoption.
   For loop changes, start a new campaign and state path; never reset counters
   or edit existing ledgers.
