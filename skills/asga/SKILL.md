---
name: asga
description: >
  Design, audit, or implement Agentic Sovereign Governance Architecture (ASGA)
  in software engineering repositories. Use when hardening SKILL.md, AGENTS.md,
  GEMINI.md, or Copilot instructions against governance drift, adding fail-closed
  preflight gates, binding SHA-256 verification/review receipts, or enforcing
  human-authorized production release lineage.
---

# Agentic Sovereign Governance Architecture (ASGA)

Prompt-based instructions (`SKILL.md`, `AGENTS.md`, `GEMINI.md`, `.github/copilot-instructions.md`)
are **advisory by design** — under long-horizon context pressure, any model can
drift, skip a checklist item, or edit production manifests prematurely.

ASGA pairs portable `SKILL.md` workflows with **five lightweight, deterministic
runtime layers** plus bounded-loop circuit breakers owned inside the repository
(zero SaaS lock-in):

0. **Layer 0 — Real-Time Protected-Path Interception (`guard-path`):**
   Blocks `Edit` / `Write` tool calls (via Claude Code `PreToolUse` hooks or Git
   `pre-commit`) on `protected_paths` (`releases.json`, `deploy/*.json`, `infra/prod/*`)
   before changes hit disk unless release lineage or an authorization receipt passes.
1. **Layer 1 — Canonical Policy, Anti-Drift & Skill Lock (`check-governance` / `lock-skills`):**
   One machine-readable policy source owns limits, declarative rules, cutoffs, and
   required tokens. Instruction/skill files act as thin pointers verified for links,
   fences, token parity, and deterministic `SKILL.md` tree `SHA-256` hashes.
2. **Layer 2 — Fail-Closed Preflight (`preflight`):**
   Validates rollout or custom declarative `plan_rules` *before* expensive CI,
   migrations, or cloud mutations run. Enforces prospective cutoffs (`>= YYYY-MM-DD`)
   so new work follows stricter rules while historical configs stay reproducible.
3. **Layer 3 — Hash-Bound Receipts & Writeback (`check-writeback`):**
   Persists structured verification/review receipts bound by `SHA-256` to exact
   test/benchmark artifacts (never ephemeral `/tmp` files or substring checks).
   External AI/review models are strictly advisory (`advisory_only: true`).
4. **Layer 4 — Sovereign Release Lineage & Receipt Minter (`mint-release-receipt` / `check-release`):**
   Refuses to mint or pass prospective production version bumps unless preflight,
   baseline-controlled `metric_gates`, writeback, and explicit human
   `deployment_approved: true` authorization all verify cleanly.
5. **Bounded Unattended Loop Circuit Breaker (`budget`):**
   Caps autonomous multi-branch loops (`max_iterations`, `max_retries_per_stage = 1`,
   pause-aware `max_wall_minutes`), isolating failing branches as `blocked` and
   stopping converged branches at `awaiting_human_approval`.

## Workflow When Invoked

### Mode A — Audit an Existing Repository for Governance Gaps

1. Locate all agent instruction and skill files (`AGENTS.md`, `CLAUDE.md`,
   `GEMINI.md`, `.cursor/rules/*.mdc`, `.github/copilot-instructions.md`,
   `.github/skills/*/SKILL.md`, `.agents/skills/*/SKILL.md`, `.claude/skills/*/SKILL.md`).
2. Identify **prose-only invariants** — rules stated in Markdown (e.g., allowed
   regions, SLO thresholds, required test gates, protected release files, approval
   boundaries) that have no corresponding check in code or CI.
3. Identify **duplicated constants** across multiple Markdown files and validators
   that can silently diverge when operational policy evolves.
4. Present a concise gap table mapping each finding to Layers 1–4 before editing
   any repository files.

### Mode B — Bootstrap or Implement ASGA Layers

Load [references/adoption-playbook.md](references/adoption-playbook.md) for the
exact schemas and prospective-grandfathering patterns.

1. **Scaffold starter files (optional):** Run the bundled zero-dependency script
   with `--dry-run` first to preview non-destructive scaffolding:

   ```bash
   python3 skills/asga/scripts/bootstrap_asga.py --target <repo-root> --dry-run
   ```

2. **Preserve historical reproducibility:** Never rewrite frozen historical
   configs, changelogs, or deployed release records to satisfy a new rule. Gate
   new invariants behind an explicit `prospective_plan_cutoff` date or
   `prospective_release_cutoff` version, and provide an auditable human override
   field (e.g., `canary_override_authorization`) for approved exceptions.
3. **Convert duplicated prose into pointers & pin third-party skills:** Keep
   threshold tables and invariant constants in `asga.policy.json` (using declarative
   `plan_rules` and `metric_gates` for custom domains such as DB migrations, IaC,
   or SDK releases), replace copies in leaf skills with relative links, and lock
   installed skill directories via `python3 -m asga lock-skills --out skills-lock.asga.json`.
4. **Wire into hooks and CI:** Configure `guard-path` in `.claude/settings.json` /
   `.pre-commit-config.yaml` and run `status --markdown` (or the root composite
   GitHub Action) in `< 1s` offline with zero external network calls.

## Non-Negotiable Guardrails

- **Human sovereignty at irreversible boundaries:** Agents may automate bounded
  intermediate research, testing, and staging preparation, but production
  release approval, scope expansion, and gate waivers remain explicitly human-owned.
- **Rented vs. owned intelligence:** Never store durable operational policy only
  in chat memory or vendor-specific prompt settings; keep state, receipts, and
  validators version-controlled in the repository.
- **Deterministic acceptance:** External LLM/model reviews record calibrated
  signals (`advisory_only: true`) and never override failing deterministic gates.
