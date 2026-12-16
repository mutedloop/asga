# ASGA Layer-by-Layer Adoption Playbook

Use this reference when implementing or extending Agentic Sovereign Governance
Architecture (ASGA) in an existing codebase.

---

## 1. Pointer Topology ("One Source of Truth, Everything Else is a Pointer")

Multi-agent teams routinely support GitHub Copilot, Claude Code, Gemini CLI,
OpenAI Codex, and Cursor simultaneously. Copying full operational rules across
every tool's config file guarantees **governance drift**.

### Recommended Layout

```text
<repo-root>/
├── asga.policy.json                   # Canonical machine-checked policy constants
├── AGENTS.md                          # Canonical cross-agent pointer -> docs & skills
├── CLAUDE.md                          # Thin Claude Code pointer (@AGENTS.md + links)
├── GEMINI.md                          # Thin Gemini pointer (@./AGENTS.md + links)
├── .cursor/rules/asga.mdc             # Thin Cursor workspace pointer
├── .github/
│   ├── copilot-instructions.md        # Standing safety invariants + skill router
│   └── skills/                        # Explicit human slash-command entrypoints
│       └── release-audit/SKILL.md     # (disable-model-invocation: true)
└── .agents/
    └── skills/                        # Auto-discovered phase/leaf skills
        ├── preflight-run/SKILL.md
        ├── assurance-review/SKILL.md
        └── prod-deploy/SKILL.md
```

Note on `@` includes: Claude Code (`CLAUDE.md`) and Gemini CLI (`GEMINI.md`) natively
inline `@AGENTS.md` / `@./AGENTS.md`, whereas GitHub Copilot, Codex, and Cursor
follow standard Markdown links (`[AGENTS.md](AGENTS.md)`). Always include standard
Markdown links alongside `@` directives so every harness and `check-governance`
resolves them identically.

### Conformance Invariants (`check-governance`)

- Every file listed in `governed_docs` exists on disk.
- All Markdown code fences (`` ``` `` or `~~~`) are balanced.
- Every relative Markdown link outside fenced code blocks resolves to an existing file.
- Required canonical tokens (e.g., allowed cloud regions, SLO ceilings, cutoff
  versions) match `asga.policy.json` so stale documentation fails CI immediately.

---

## 2. Prospective Cutoffs & Grandfathering (`preflight`)

Tightening governance in an active production repo fails if engineers have to
backfill 50 historical configs or rewrite old release notes.

- **Date cutoff for plans (`prospective_plan_cutoff`):** Plans dated before the
  cutoff validate against legacy bounds; plans on or after the cutoff enforce the
  stricter policy automatically.
- **SemVer/version cutoff for releases (`prospective_release_cutoff`):** Existing
  deployed services stay valid as-is; bumping a service version at or above the
  cutoff activates full lineage verification.
- **Auditable human overrides:** Instead of disabling the validator (`--no-verify`),
  support explicit fields such as `"canary_override_authorization": "Approved by <owner>: <reason>"`
  so exceptions remain visible in git blame and release audits.

---

## 3. Hash-Bound Receipts & Advisory Separation (`check-writeback`)

Avoid two common agentic anti-patterns:
1. Writing verification or model-review outputs only to `/tmp/...` where they vanish
   after the session ends.
2. Checking writeback completion via substring matching (e.g., `"approved" in notes`),
   which passes even on placeholder text.

### Canonical Assurance Receipt Schema

```json
{
  "reviewer_id": "sec-review-model-v2",
  "rubric_version": "2026.1",
  "request_fingerprint": "req-9b81e2c4",
  "recommendation": "proceed_to_canary",
  "confidence": 0.91,
  "risk_level": "low",
  "advisory_only": true,
  "transport": "direct_api",
  "report_sha256": "<64-char lowercase sha256 of the deterministic test/benchmark JSON>"
}
```

If an external review service is temporarily unreachable and a human explicitly
waives it, require a **dual-recorded waiver** (`assurance_waiver` in the structured
plan **and** `ASSURANCE_WAIVER: <reason>` in the human-readable run note).

---

## 4. Sovereign Release Lineage (`check-release`)

Before any production manifest bump passes CI or local audit, verify the full
causal chain:

1. `deployment_approved` is boolean `true` with a non-empty `human_authorization`.
2. `deploy_config_sha256` matches the exact deployment config file on disk.
3. `benchmark_report_sha256` matches the deterministic test/canary report, and
   that report includes both `baseline_control` and passing `candidate` SLO / `metric_gates`.
4. `check_writeback` passes for the referenced change plan, changelog row, run
   note section, and assurance receipt.

Use `python3 -m asga mint-release-receipt ...` so reviewers never hand-copy `SHA-256`
digests; the minter verifies Layers 2–3 before writing the receipt.

---

## 5. Declarative Domain Rules, Real-Time Path Guards & Unattended Budgets

- **Zero-code custom domains (`enforce_rollout_preset: false`):** Configure
  dot-path `plan_rules` (`type`, `enum`, `equals`, `min`, `max`, `scope`,
  `override_field`) and `metric_gates` (`min`, `max`, `equals`, `baseline_field` +
  `max_regression_pct`) directly in `asga.policy.json` to govern database migrations,
  Terraform plans, or SDK releases without modifying Python code.
- **Layer 0 pre-tool interception (`guard-path`):** List sensitive production globs
  under `protected_paths` and wire `python3 -m asga guard-path --claude-hook` into
  `.claude/settings.json` (`PreToolUse`) so unauthorized edits fail before touching disk.
- **Skill supply-chain lock (`lock-skills` / `skill_lockfile`):** Pin deterministic
  file-tree `SHA-256` digests for `.agents/skills/*`, `.claude/skills/*`, and `skills/*`
  so upstream skill mutations or script injections fail `check-governance`.
- **Bounded unattended loops (`budget`):** Wrap autonomous multi-branch work in
  `python3 -m asga budget` (`max_iterations`, `max_retries_per_stage: 1`,
  pause-aware `max_wall_minutes`), isolating broken branches in `blocked` while
  stopping passing branches at `awaiting_human_approval`.
