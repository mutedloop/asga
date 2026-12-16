# ASGA Reference Architecture & Threat Model

## 1. Core Premise

Agentic coding systems combine **probabilistic reasoning** (LLMs, subagents, external decision APIs) with **broad filesystem and shell authority**. When teams encode operational rules solely inside Markdown files (`SKILL.md`, `AGENTS.md`, `GEMINI.md`, `.github/copilot-instructions.md`), they implicitly assume that **context presence equals runtime enforcement**.

In practice, long-horizon workflows fail in predictable ways:

| Failure Mode | What Happens in Prose-Only Skill Repos | ASGA Architectural Control |
|---|---|---|
| **Cross-Harness Drift** | Rules copied across Copilot, Claude, and Gemini instruction files diverge after a policy update | **Layer 1 (`check-governance`)**: One canonical `asga.policy.json`; instruction files are thin pointers checked for link, fence, and token parity |
| **Premature / Invalid Execution** | Agent launches staging or cloud jobs using outdated defaults or wide blast-radius settings | **Layer 2 (`preflight`)**: Deterministic preflight gate blocks non-conforming plans before compute or rollout begins |
| **Ephemeral Evidence / Substring Spoofing** | Review output written to `/tmp` vanishes; substring check (`"reviewed" in notes`) passes on placeholder prose | **Layer 3 (`check-writeback`)**: Durable JSON receipt in Git bound by `SHA-256` to the exact test/benchmark report |
| **Advisory Overreach** | An external LLM reviewer "approves" a change despite a failing SLO or missing baseline comparison | **Layer 3 & 4 (`advisory_only: true`)**: Model receipts provide calibrated signal; deterministic code gates own eligibility |
| **Unauthorized Release Mutation** | Agent bumps production version/config before canary soak, writeback, or human sign-off completes | **Layer 0 (`guard-path`) + Layer 4 (`check-release`)**: Pre-tool hook blocks protected paths in real time; release validator verifies SHA-256 lineage + `deployment_approved: true` |
| **Skill Supply-Chain Tampering** | Updated third-party `SKILL.md` or bundled `scripts/` silently injects instructions or shell payloads | **Layer 1b (`lock-skills` / `skill_lockfile`)**: Full file-tree SHA-256 digest verified on every `check-governance` run |
| **Runaway Unattended Retry Loops** | Background agent retries a failing build/test 20 times, exhausting budgets or auto-merging partial work | **Circuit Breaker (`budget`)**: `max_retries_per_stage = 1` isolates failing branches in `blocked`; passing branches stop at `awaiting_human_approval` |
| **Retroactive History Breakage** | Tightening a rule breaks 30 historical configs, tempting engineers to rewrite audit history or pass `--no-verify` | **Prospective Cutoffs**: New rules activate at `prospective_plan_cutoff` / `prospective_release_cutoff`; older artifacts stay valid |

---

## 2. Five Architectural Principles

### Principle 1 — Rented Cognition, Owned Sovereignty
Treat foundation models, subagents, and external AI evaluators as **replaceable cognitive workers**. Never lock institutional memory, scoring formulas, state transitions, or acceptance authority inside chat history or a vendor-specific prompt console. If you switch harnesses or downgrade routine steps to a smaller/faster model tier tomorrow, safety guarantees must remain identical.

### Principle 2 — Progressive-Disclosure Skill Routing
Large monolithic instruction files dilute model attention and waste context tokens. Keep top-level workspace instructions concise:
- **Always-on workspace file (`AGENTS.md` / `copilot-instructions.md`):** Standing safety invariants + pointers to canonical policy and phase skills.
- **Explicit human slash skills (`.github/skills/`):** Entry workflows invoked intentionally by a human (`disable-model-invocation: true`).
- **Scoped leaf skills (`.agents/skills/` / `skills/`):** Loaded on demand for one phase (preflight, analysis, writeback, release).

### Principle 3 — Prospective Enforcement without Rewriting History
Audit logs and historical configurations are **immutable evidence**. When your team tightens a policy (for example, reducing initial canary traffic from `25%` to `10%` on `2026-01-01`, or requiring full release receipts from `v2.4.0` onward):
1. Encode the cutoff in `asga.policy.json`.
2. Grandfather pre-cutoff plans and deployed versions automatically.
3. Require structured, human-attributed override fields (`canary_override_authorization`) for approved prospective exceptions rather than bypassing the validator.

### Principle 4 — Independent Assurance with Bounded Authority
Separate the agent that **authors/executes** a change from the mechanism that **evaluates** it:
- Deterministic scripts compute metrics against a **matched baseline control** (`baseline_control` vs. `candidate`).
- Optional external AI/security review models consume that deterministic report (bound via `report_sha256`) and emit calibrated risk assessments with `"advisory_only": true`.
- Neither the coding agent nor the advisory model can waive a failing SLO or approve production deployment.

### Principle 5 — Cryptographic Lineage at Irreversible Boundaries
Every production release bump (`>= prospective_release_cutoff`) forms an offline-verifiable DAG of SHA-256 digests:

```mermaid
flowchart LR
    Plan["Change Plan\n(preflight PASS)"] --> Bench["Baseline + Canary Report\n(SLO gates PASS)"]
    Bench -->|report_sha256| Assure["Assurance Receipt\n(direct_api, advisory_only=true)"]
    Plan --> WB["Changelog + Run Note\n(check-writeback PASS)"]
    Assure --> WB
    Deploy["Service Deploy Config\n(deploy/checkout-api.json)"] -->|deploy_config_sha256| Rel["Release Receipt\n(deployment_approved=true\n+ human_authorization)"]
    Bench -->|benchmark_report_sha256| Rel
    WB --> Rel
    Rel --> Gate["check-release PASS"]
```

If any upstream file (`deploy/checkout-api.json`, `checkout-v240.benchmark.json`, `CHANGELOG.md`, or `RUN_NOTES.md`) is modified after sign-off, `python3 -m asga check-release` fails immediately with the exact hash or writeback mismatch.
