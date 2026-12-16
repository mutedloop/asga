# Copilot Instructions (Starter Template)

- Treat `.github` instructions and `SKILL.md` files as workflow routing only; canonical limits and cutoffs live in [../asga.policy.json](../asga.policy.json).
- Verify anti-drift conformance with `python3 -m asga check-governance`.
- Never modify production release manifests without a verified release receipt (`python3 -m asga check-release`) and explicit written human approval.
