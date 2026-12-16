# AGENTS.md (Starter Template)

> One canonical source of truth. Everything else is a pointer.

- **Canonical policy:** [../asga.policy.json](../asga.policy.json)
- **Workflow skill:** [../skills/asga/SKILL.md](../skills/asga/SKILL.md)

## Always-On Rules

- Run `python3 -m asga check-governance` after editing instructions, skills, or policy constants.
- Run `python3 -m asga preflight --plan <plan.json>` and require `PASS` before executing staging or cloud rollouts.
- Persist hash-bound verification receipts (`report_sha256`, `advisory_only: true`) — never rely on `/tmp` outputs.
- Require `python3 -m asga check-release --manifest <releases.json>` `PASS` and explicit human approval before production release bumps.
