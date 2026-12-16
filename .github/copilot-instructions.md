# Copilot Instructions — ASGA Repository

- Canonical machine-checked governance policy lives in [asga.policy.json](../asga.policy.json).
- Before finishing any change to skills, Markdown docs, or validators, run:
  - `python3 -m asga check-governance`
  - `python3 -m asga check-release --manifest examples/service-release/releases.json --policy asga.policy.json`
  - `python3 -m unittest discover -s tests -v`
- Keep `asga/` zero-dependency (Python 3.11+ standard library only) so adopters can run governance gates anywhere without third-party supply-chain risk.
- External AI reviewers remain advisory (`advisory_only: true`); never bypass fail-closed preflight or release-lineage checks.
