# Control mapping v1

Review this mapping quarterly and whenever a framework, harness contract or
ASGA gate changes. Record the exact ASGA commit and policy used for each run.
These are evidence sources for review, not a certification, an assessment of
organizational compliance, or a guarantee that local controls were enabled.

| Reference | ASGA check and evidence | What remains external |
| --- | --- | --- |
| [NIST AI RMF 1.0](https://www.nist.gov/itl/ai-risk-management-framework/nist-ai-rmf-playbook), GOVERN | `check-governance --json` and policy change review | Assign owners, authority and risk tolerance. A token match cannot assess instruction quality. |
| NIST AI RMF 1.0, MAP | `policy diff` and `policy simulate` identify affected historical plans | Inventory systems, stakeholders, usage contexts and impacts outside the selected plans. |
| NIST AI RMF 1.0, MEASURE | `python3 -m benchmarks.governance` and `audit summary` quantify fixture outcomes and recorded interventions | Validate representativeness, missing events and production impact independently. |
| NIST AI RMF 1.0, MANAGE | `preflight`, `budget status`, `check-release` and [human approval evidence](evidence.md) | Incident response, rollback execution, monitoring and authorized deployment belong to the operator. |
| [OpenSSF Scorecard](https://github.com/ossf/scorecard/blob/main/docs/checks.md), Pinned-Dependencies and CI-Tests | Review action SHA pins and archived CI results; `check-skill-lock` covers additional local skill trees | Run Scorecard separately. Neither the lock nor a green run proves branch protection, dependency safety or independent code review. |
| [SLSA provenance v1](https://slsa.dev/provenance/v1) and [in-toto Statement v1](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md) | `python3 -m asga.evidence` emits an unsigned statement; `check-release` enforces configured evidence. See [distribution checks](distribution.md) for built packages. | Provision trusted builders, verifier and trust roots independently. A digest alone does not identify its author or establish a SLSA level. |
| [Agent Skills specification](https://agentskills.io/specification) | `check-skill-lock` checks pinned package contents; [hook fixtures](onboarding.md) exercise two adapter contracts. | Integrity does not imply semantic safety, full spec conformance, host activation or interception of every write. |
