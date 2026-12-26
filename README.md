# ASGA — Agentic Sovereign Governance Architecture

**Guardrails for AI coding agents.** Check change plans, protect release files,
limit retries and verify evidence in CI. The core runs locally on Python 3.11+
with no third-party dependencies.

## See a policy stop a rollout

From a fresh checkout, run the two independent fixtures below. The first requests
25% initial traffic against a 10% limit. Expect exit 1, not a deployment.

```bash
python3 -m asga preflight --plan examples/packs/service-release/plan.fail.json --format json
```

Read `ASGA-P001` with `python3 -m asga explain ASGA-P001`. Reduce traffic in
the proposed plan, not the policy or a historical receipt. The second fixture
uses 5% and exits 0:

```bash
python3 -m asga preflight --plan examples/packs/service-release/plan.pass.json
```

Passing preflight does not authorize production. Instructions guide the agent,
hooks intercept supported edits, and required CI checks verify evidence. A human
owns the final decision. See the [architecture and threat model](docs/architecture.md).

| Next step | Guide |
| --- | --- |
| Set up a repository or install Claude and Copilot hooks | [Onboarding](docs/onboarding.md) |
| Customize a policy | [Starter packs](examples/packs/README.md) and [editor schemas](docs/schemas.md) |
| Compare policies, diagnose failures and measure decisions | [Reporting and integrations](docs/reporting.md) |
| Verify protected approvals and provenance | [Release evidence](docs/evidence.md) and [distribution verification](docs/distribution.md) |
| Review what the checks actually establish | [Control mappings](docs/controls.md) |

> **Prompt-based skills (`SKILL.md`, `AGENTS.md`, `GEMINI.md`) are advisory by design.**
> ASGA pairs portable Agent Skills with a lightweight, zero-dependency, repo-owned runtime governance layer so autonomous coding agents move fast **without** governance drift, silent gate skips, or unauthorized production mutations.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](pyproject.toml)
[![Agent Skills Compatible](https://img.shields.io/badge/SKILL.md-Open%20Standard-success.svg)](skills/asga/SKILL.md)

*Note: This is an independent open-source reference kit packaging public Agentic Sovereign Governance Architecture (ASGA) patterns for general software development — it does not claim authorship of the underlying concepts; credit belongs to the respective researchers, open-standard authors, and open-source contributors cited in [Design Lineage & Further Reading](#design-lineage--further-reading).*

---

## Why ASGA?

Modern engineering teams use multiple AI coding harnesses side by side—**GitHub Copilot**, **Claude Code**, **Gemini CLI**, **OpenAI Codex**, and **Cursor**—guided by `SKILL.md` workflows and workspace instructions. In real production repositories, three structural failure modes emerge:

1. **Governance Drift:** Operational rules (regions, SLO budgets, safety checks, approval gates) get duplicated across `.github/copilot-instructions.md`, `AGENTS.md`, `GEMINI.md`, and leaf `SKILL.md` files—then silently diverge as policies evolve.
2. **Advisory Bypass:** Because `SKILL.md` is natural language in a context window, an agent under long-horizon pressure can misread a threshold, trust ephemeral `/tmp` outputs, or edit production release manifests before required checks finish.
3. **Rented-Model Coupling:** Critical safety invariants end up depending on one frontier model's instruction-following fidelity or chat session history instead of deterministic, version-controlled repository state.

**ASGA** solves all three by separating **rented cognitive reasoning** (LLMs + external review models) from **sovereign deterministic enforcement** owned inside your Git repository.

---

## The ASGA Stack (Layers 0–4 + Bounded Loop Circuit Breaker)

```mermaid
flowchart TD
    L0["Layer 0: Real-Time Path Guard (guard-path)\nPreToolUse & pre-commit hook blocks unapproved edits to protected_paths"]
    L1["Layer 1: Canonical Policy, Anti-Drift & Skill Lock (check-governance)\nSingle policy spec + pointer verification + SKILL.md SHA-256 tree pinning"]
    L2["Layer 2: Fail-Closed Preflight Gate (preflight)\nBuilt-in rollout preset OR zero-code declarative plan_rules + prospective cutoffs"]
    Loop["Bounded Unattended Loop Controller (budget)\nHard iteration/wall-time caps + 1-retry circuit breaker -> awaiting_human_approval"]
    L3["Layer 3: Hash-Bound Receipts & Writeback (check-writeback)\nSHA-256-linked test & assurance receipts (advisory_only: true); section-scoped waivers"]
    L4["Layer 4: Receipt Minter & Release Lineage Gate (mint-release-receipt / check-release)\nVerifies preflight + baseline metric_gates + writeback + human approval"]

    L0 --> L1 --> L2 --> Loop --> L3 --> L4
```

| Capability | CLI Command | Failure Mode Eliminated | Overhead |
|---|---|---|---|
| **Layer 0 — Protected-Path Guard** | `python3 -m asga guard-path ...` | Agents mutating `releases.json` / `deploy/*.json` mid-session before approval | `< 0.03s` |
| **Layer 1 — Policy & Skill Lock** | `python3 -m asga check-governance` | Stale rules, broken links, or tampered third-party `SKILL.md` / `scripts/` | `< 0.05s` |
| **Layer 2 — Declarative Preflight** | `python3 -m asga preflight --plan ...` | Running CI, DB migrations, or rollouts with invalid blast-radius settings | `< 0.05s` |
| **Layer 3 — Hash-Bound Writeback** | `python3 -m asga check-writeback ...` | Lost `/tmp` review outputs, substring spoofing, or cross-run waiver reuse | `< 0.05s` |
| **Layer 4 — Minter & Release Gate** | `python3 -m asga mint-release-receipt` / `check-release` | Manual SHA-256 copy-paste errors or unverified production bumps | `< 0.10s` |
| **Unattended Circuit Breaker** | `python3 -m asga budget ...` | Runaway agent retry storms, blown wall-time budgets, or auto-deployments | `< 0.03s` |
| **PR / CI Scorecard** | `python3 -m asga status --markdown` | Opaque CI logs; renders a single-pane Markdown table for `$GITHUB_STEP_SUMMARY` | `< 0.10s` |

Read the full architectural specification and threat matrix in [docs/architecture.md](docs/architecture.md).

---

## 60-Second Quickstart (Zero Dependencies)

ASGA uses **only the Python 3.11+ standard library**—no third-party packages, SaaS accounts, or network calls required.

```bash
git clone https://github.com/mutedloop/asga.git
cd asga

# 1. Verify this repository's own docs, skills, links, and policy tokens (Layer 1)
python3 -m asga check-governance

# 2. Preflight both a grandfathered historical plan and a prospective rollout plan (Layer 2)
python3 -m asga preflight \
  --plan examples/service-release/changes/plan-2025-11-15-legacy.json \
  --policy asga.policy.json
python3 -m asga preflight \
  --plan examples/service-release/changes/plan-2026-03-10-checkout-v240.json \
  --policy asga.policy.json

# 3. Verify SHA-256-bound assurance & institutional memory writeback (Layer 3)
python3 -m asga check-writeback \
  --plan examples/service-release/changes/plan-2026-03-10-checkout-v240.json \
  --changelog examples/service-release/CHANGELOG.md \
  --run-note examples/service-release/RUN_NOTES.md \
  --receipt examples/service-release/receipts/checkout-v240.assurance.json \
  --report examples/service-release/receipts/checkout-v240.benchmark.json \
  --policy asga.policy.json

# 4. Verify the production release manifest across legacy (v2.3.0) + prospective (v2.4.0) services (Layer 4)
python3 -m asga check-release \
  --manifest examples/service-release/releases.json \
  --policy asga.policy.json

# 5. Render the single-pane Markdown scorecard & run all 3 domain examples + tests
python3 -m asga status \
  --policy asga.policy.json \
  --manifest examples/service-release/releases.json \
  --markdown
python3 -m asga check-release \
  --manifest examples/db-migration/releases.json \
  --policy examples/db-migration/asga.policy.json
python3 examples/bounded-refactor-loop/simulate_campaign.py
python3 -m unittest discover -s tests -v
```

---

## Check scorecard coverage

```bash
python3 -m asga doctor --manifest examples/service-release/releases.json
python3 -m asga status --strict --json --manifest examples/service-release/releases.json
```

`status` fails on failed checks but allows omitted inputs. `doctor` and `status --strict`
also exit 1 if document checks, a skill lock, or a release manifest are not configured.
The Markdown report lists missing inputs and how to supply them. In JSON, `ok` reflects
the command verdict, `configured_checks_ok` reports the checks that ran, and
`coverage.complete` means all scorecard inputs were supplied, not that they passed.
A supplied but nonexistent manifest is a failed check, not an omission.

Preflight and writeback are evaluated through release lineage only where applicable.
The scorecard does not verify live hook installation, campaign budgets, or production readiness.

## 3-Line GitHub Action for Any Language Repo (TS / Go / Rust / Python)

Because ASGA ships a zero-dependency composite [action.yml](action.yml), any repository can enforce governance, `SKILL.md` supply-chain locks, and release lineage in `.github/workflows/`—publishing a Markdown scorecard directly to the PR summary:

```yaml
- uses: mutedloop/asga@a42e926bea3acc3d5ef82f29f730d95ca82acbb5 # v0.2.0
  with:
    policy: asga.policy.json
    release-manifest: releases.json
```

---

## Install as an Agent Skill (`SKILL.md`)

This repository ships an open-standard skill at [skills/asga/SKILL.md](skills/asga/SKILL.md) compatible with **GitHub Copilot**, **Claude Code**, **Gemini CLI**, **OpenAI Codex CLI**, **Cursor**, and **OpenCode**.

### Option A — Install via `skills` CLI, `gh skill`, or Claude Code Plugin Marketplace

```bash
# Vercel Agent Skills CLI (Claude Code, Copilot, Codex, Cursor, Gemini CLI, OpenCode, +70 more)
npx skills add mutedloop/asga

# GitHub CLI skill manager
gh skill install mutedloop/asga

# Claude Code plugin marketplace (reads .claude-plugin/marketplace.json)
# Run inside Claude Code:
#   /plugin marketplace add mutedloop/asga
#   /plugin install asga@asga-skills
```

### Option B — Vendor directly into your repository (recommended for sovereign pinning)

```bash
mkdir -p .agents/skills
cp -R /path/to/asga/skills/asga .agents/skills/asga

# Preview non-destructive starter policy + multi-harness pointers
# (--harnesses accepts 'all' or comma-separated: codex,claude,copilot,gemini,cursor)
python3 .agents/skills/asga/scripts/bootstrap_asga.py --target . --harnesses all --dry-run
```

Once installed, ask your coding agent:

> *"Use the `asga` skill to audit our `AGENTS.md`, `CLAUDE.md`, `.github/`, and release scripts for prose-only governance gaps, and propose a prospective-only Layer 1–4 rollout."*

### Cross-Harness Discovery Matrix

ASGA avoids vendor-specific prompt rewrites. Every LLM reads the same canonical rules via thin discovery pointers verified by `check-governance`:

| Agent / LLM Harness | Auto-Loaded Pointer File | Skill Discovery |
|---|---|---|
| **Anthropic Claude Code** | [CLAUDE.md](CLAUDE.md) (`@AGENTS.md` + Markdown links) | [.claude-plugin/marketplace.json](.claude-plugin/marketplace.json) / `.claude/skills/` |
| **GitHub Copilot (VS Code, CLI, Coding Agent)** | [.github/copilot-instructions.md](.github/copilot-instructions.md) + [AGENTS.md](AGENTS.md) | `.agents/skills/` or `.github/skills/` |
| **OpenAI Codex CLI, Windsurf, OpenCode, Goose** | [AGENTS.md](AGENTS.md) | `.agents/skills/` |
| **Google Gemini CLI / Code Assist** | [GEMINI.md](GEMINI.md) (`@./AGENTS.md` + Markdown links) | `.agents/skills/` or `.gemini/skills/` |
| **Cursor** | [.cursor/rules/asga.mdc](.cursor/rules/asga.mdc) + [AGENTS.md](AGENTS.md) | `.agents/skills/` or `.cursor/rules/` |

---

## Included End-to-End Examples

1. **[examples/service-release/](examples/service-release/README.md):** Microservice canary rollout (`checkout-api` `v2.4.0`) alongside a grandfathered legacy service (`auth-service` `v2.3.0`).
2. **[examples/db-migration/](examples/db-migration/README.md):** **Zero-code declarative governance** for PostgreSQL schema migrations (`enforce_rollout_preset: false` + JSON `plan_rules` & baseline-regression `metric_gates`).
3. **[examples/bounded-refactor-loop/](examples/bounded-refactor-loop/README.md):** Multi-package unattended TypeScript refactoring simulation demonstrating the `1`-retry circuit breaker isolating a broken module while converged modules stop at `awaiting_human_approval`.

---

## Repository Layout

```text
asga/
├── action.yml                       # Reusable 3-line composite GitHub Action
├── asga.policy.json                 # Self-hosted canonical policy contract
├── skills-lock.asga.json            # Deterministic SHA-256 tree lock for skills/asga/
├── AGENTS.md                        # Canonical cross-agent governance pointer
├── CLAUDE.md                        # Claude Code discovery pointer (@AGENTS.md + links)
├── GEMINI.md                        # Gemini CLI discovery pointer (@./AGENTS.md + links)
├── .claude-plugin/marketplace.json  # Claude Code plugin marketplace manifest
├── .cursor/rules/asga.mdc           # Cursor always-on workspace rule pointer
├── .github/
│   ├── copilot-instructions.md      # GitHub Copilot pointer file
│   └── workflows/ci.yml             # Matrix CI dogfooding action.yml + examples + tests
├── asga/                            # Zero-dependency Python 3.11+ stdlib engine
│   ├── guard.py                     # Layer 0: PreToolUse & pre-commit path guard
│   ├── policy.py                    # Layer 1: policy schema + link/fence/token checker
│   ├── skill_lock.py                # Layer 1b: SKILL.md supply-chain tree hash pinning
│   ├── preflight.py                 # Layer 2: rollout preset + declarative plan_rules
│   ├── receipts.py                  # Layer 3: SHA-256 receipt & section-scoped waivers
│   ├── release_gate.py              # Layer 4: release lineage + declarative metric_gates
│   ├── minter.py                    # Fail-closed SHA-256 release receipt minter
│   ├── status.py                    # Single-pane Markdown/JSON governance scorecard
│   ├── budget.py                    # Bounded unattended loop & circuit-breaker ledger
│   └── cli.py                       # Unified `python3 -m asga` CLI
├── skills/asga/                     # Open-standard installable Agent Skill
│   ├── SKILL.md                     # Audit & implementation workflow instructions
│   ├── references/adoption-playbook.md
│   └── scripts/bootstrap_asga.py    # Non-destructive multi-harness scaffolder
├── templates/                       # Pointer + PreToolUse hook + pre-commit templates
├── examples/                        # service-release, db-migration, bounded-refactor-loop
├── docs/architecture.md             # Deep-dive design principles & threat matrix
└── tests/test_asga.py               # Unit & adversarial tamper tests across all layers
```

---

## Design Lineage & Further Reading

ASGA synthesizes practical lessons from production multi-agent engineering workflows alongside 2026 Agentic Skills and Sovereign AI governance work:

- **Open Agent Skills Standard (`SKILL.md`):** [agentskills.io](https://agentskills.io) — progressive disclosure and cross-harness skill portability across Copilot, Claude Code, Gemini CLI, and Codex.
- **Advisory vs. Enforceable Skills:** Architectural analyses highlighting why `SKILL.md` instructions are advisory context and require deterministic runtime wrappers for safety-critical boundaries.
- **Pointer-Based Governance Anti-Drift:** The *"One source of truth, everything else is a pointer"* pattern for eliminating rule divergence across `AGENTS.md`, `GEMINI.md`, and `.github/` files.
- **Calibrated Autonomy & Rented-vs-Owned Intelligence:** Reference frameworks such as the *11Protocol Agentic Sovereign Enterprise (ASE) Framework* and *Sovereign Intent* architectures, separating swappable model reasoning from enterprise-owned policy, state, and human answerability.
- **Academic Foundations (2026):** *SoK: Agentic Skills — Beyond Tool Use in LLM Agents* ([arXiv:2602.20867](https://arxiv.org/abs/2602.20867)) and *Agent Skills for Large Language Models: Architecture, Acquisition, Security, and the Path Forward* ([arXiv:2602.12430](https://arxiv.org/abs/2602.12430)).

---

## License

Released under the [MIT License](LICENSE).
