# Start a consumer repository

Use Python 3.11+ with ASGA installed in the interpreter used by your hooks.
From the repository root:

```sh
asga init --profile standard --dry-run
asga init --profile standard --yes
asga check-governance
```

`init` defaults to preview. `--repo-root DIR` (alias `--target`) selects another
existing directory. Detection lists local harness markers, `*/SKILL.md` in common
skill roots and GitHub Actions workflow filenames. It does not execute anything
it finds. `AGENTS.md` is a shared marker, not proof Codex is installed.

| Profile | Starter files and policy |
| --- | --- |
| `minimal` | `AGENTS.md` and `asga.policy.json`; no protected paths |
| `standard` (default) | Also add pointers for detected harnesses and protect `releases.json` and `deploy/*.json` |
| `regulated` | All pointers; also protect `asga.policy.json` and `.github/workflows/*` |

Override pointer selection with `--harnesses claude,copilot`, `all`, or any
combination of `codex,claude,copilot,gemini,cursor`. Profiles are starting
points, not compliance certifications. Adjust regions, cutoffs, thresholds and
paths before adoption. The wheel bundles the same starter definitions as the
[standalone bootstrap](../skills/asga/scripts/bootstrap_asga.py).

Existing files are skipped, not merged, including the policy on repeat runs.
Review skipped instructions for missing tokens, and manually enroll any new
pointers in an existing policy. Run `asga check-governance` again after merging.
Neither `init` nor hook installation changes workflows, skills, or locks.

## Optional native pre-edit checks

Configure a nonempty `protected_paths` list first. Choose `copilot`, `claude`,
or `all` (default). Run from the root:

```sh
asga hooks install --harness copilot --dry-run
asga hooks install --harness copilot
asga hooks doctor --harness copilot
asga hooks test
```

Installation creates only missing configuration files. If one exists, manually
merge the corresponding hook entry from the linked template. Doctor checks
for the template entry and reads the policy; it cannot confirm host activation,
permissions or executable availability. Test replays [recorded requests](../templates/hook-fixtures.json)
against a **fixture policy**, not your production policy or a live agent.

| Adapter | Coverage | Failure and timeout behavior |
| --- | --- | --- |
| [Copilot CLI/cloud](../templates/copilot-hooks.json), `.github/hooks/asga.json` | Bash `preToolUse`, `edit`/`create`, `toolArgs.path` (object or JSON string) | 10 seconds. Exit 0 with `{}` defers to host permissions; `permissionDecision: deny` with reason blocks. Nonzero process failures and timeouts may **not** block. |
| [Claude Code](../templates/claude-settings.json), `.claude/settings.json` | `PreToolUse`, `Edit`/`Write`/`MultiEdit` with `tool_input.file_path` or `NotebookEdit` with `notebook_path` | 10 seconds. Silent exit 0 defers to host permissions; exit 2 blocks with stderr feedback. Other process failures and timeouts may **not** block. |

`asga hooks run --harness copilot|claude --repo-root DIR` consumes one native
JSON request on stdin. The configured root anchors policy loading; event `cwd`
resolves relative edits. Malformed supported edits, invalid JSON, missing policy
or path escapes deny. The shared `guard_file_mutation` checks each supported
path. Protected edits return **require-human**, rendered as a block on both
hosts, never a permission grant. Follow the human-controlled release process.
Unrecognized tools defer to the host. Shell commands, patch streams, MCP tools
and indirect writes are not covered. Gemini, Codex and Cursor get instruction
pointers only pending native adapter and fixture validation.

For parity, `asga hooks pre-commit -- README.md deploy/prod.json` checks each
filename against the same guard, returning 1 if any blocks. It does not inspect
staged bytes or authorize releases. Merge the [pre-commit template](../templates/pre-commit-config.yaml)
selectively: its separate lineage step assumes a root `releases.json`. Local
hooks can be skipped, disabled, or time out. Keep governance, preflight,
writeback, skill-lock and release-lineage checks authoritative in CI and require
explicit human authorization for production.
