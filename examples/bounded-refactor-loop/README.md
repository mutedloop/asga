# Example: Bounded Unattended Refactoring Loop & Circuit Breaker

When teams run coding agents in unattended multi-step loops (e.g., migrating 15
packages to strict TypeScript checks, upgrading dependencies, or fixing lint
rules), two things commonly go wrong:

1. **Infinite Retry Storms:** One stubborn package fails tests repeatedly, burning
   hours of tokens while blocking healthy packages.
2. **Unauthorized Auto-Merge / Deployment:** An unattended loop finishes and
   pushes straight to production without human sign-off.

[asga/budget.py](../../asga/budget.py) (`python3 -m asga budget ...`) provides a
file-locked, deterministic state machine that enforces:
- `max_iterations` per branch,
- `max_retries_per_stage` (default `1` — second failure on the same stage trips
  the circuit breaker to `blocked` while independent branches continue),
- pause-aware `max_wall_minutes` admission windows, and
- a strict terminal boundary at **`awaiting_human_approval`** (deployment is
  structurally outside the autonomous graph).

## Run the Simulation

```bash
python3 examples/bounded-refactor-loop/simulate_campaign.py
```

### Expected Outcome Across 3 Independent Packages

- `billing-service`: passes `plan -> preflight -> execute -> verify -> writeback`
  on iteration 1 -> **`awaiting_human_approval`**.
- `notifications-worker`: fails `verify` once (uses `1/1` retry allowance),
  repairs the type error, and converges -> **`awaiting_human_approval`**.
- `legacy-xml-parser`: fails `verify` twice -> **circuit breaker trips to
  `blocked`**, isolating the failure cleanly for human inspection.
