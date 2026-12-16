# AGENTS.md — Sovereign Governance Pointer

> One canonical source of truth. Everything else is a pointer.

- **Canonical policy contract:** [asga.policy.json](asga.policy.json) and [asga/policy.py](asga/policy.py).
- **Architecture & threat model:** [docs/architecture.md](docs/architecture.md).
- **Agent Skill workflow:** [skills/asga/SKILL.md](skills/asga/SKILL.md).

## Standing Invariants

1. Run `python3 -m asga check-governance` whenever instructions, skills, or policy constants change.
2. Treat prompt/skill prose and external model reviews as strictly advisory (`advisory_only: true`); deterministic Python gates own acceptance.
3. Never rewrite historical configs or release receipts to satisfy a prospective policy change; advance cutoffs in [asga.policy.json](asga.policy.json) instead.
4. Keep final production release authorization explicitly human-owned.
