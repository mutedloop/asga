"""Enhancement 3b: Single-Pane Governance Status Scorecard (`status --markdown`).

Generates a structured JSON or GitHub Flavored Markdown scorecard across all
configured ASGA layers — ready to append directly to `$GITHUB_STEP_SUMMARY` in CI.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .policy import SovereignPolicy, check_governance_conformance
from .release_gate import validate_release_manifest
from .skill_lock import verify_skill_lock


def collect_governance_status(
    *,
    repo_root: Path,
    policy: SovereignPolicy,
    manifest_path: Path | None = None,
    skill_lock_path: Path | None = None,
) -> dict[str, Any]:
    """Evaluate configured ASGA layers and return a unified status dictionary."""
    root = repo_root.resolve()
    layers: list[dict[str, Any]] = []
    missing: dict[str, str] = {}
    if not policy.governed_docs and not policy.required_doc_tokens:
        missing["documents"] = "Configure governed_docs or required_doc_tokens in the policy."

    effective_lock = skill_lock_path
    if effective_lock is None and policy.skill_lockfile is not None:
        effective_lock = root / policy.skill_lockfile

    gov_issues = check_governance_conformance(
        root,
        policy,
        include_skill_lock=(effective_lock is None),
    )
    layers.append({
        "layer": "Layer 1 — Policy & Skill Anti-Drift",
        "ok": not gov_issues,
        "detail": (
            f"Policy verified; {len(policy.governed_docs)} governed doc(s), "
            f"{len(policy.required_doc_tokens)} token target(s)"
            if not gov_issues
            else f"{len(gov_issues)} issue(s): {gov_issues[0]}"
        ),
        "issues": gov_issues,
    })

    if effective_lock is not None:
        lock_issues = verify_skill_lock(root, effective_lock)
        layers.append({
            "layer": "Supply Chain — SKILL.md Tree Lock",
            "ok": not lock_issues,
            "detail": (
                f"Pinned skills verified ({effective_lock.name})"
                if not lock_issues
                else f"{len(lock_issues)} issue(s): {lock_issues[0]}"
            ),
            "issues": lock_issues,
        })

    else:
        missing["skill_lock"] = "Configure skill_lockfile or pass --skill-lock."

    if manifest_path is not None:
        rel_issues = validate_release_manifest(manifest_path.resolve(), policy)
        layers.append({
            "layer": "Layer 4 — Sovereign Release Lineage",
            "ok": not rel_issues,
            "detail": (
                f"Manifest verified ({manifest_path.name})"
                if not rel_issues
                else f"{len(rel_issues)} issue(s): {rel_issues[0]}"
            ),
            "issues": rel_issues,
        })

    else:
        missing["release_lineage"] = "Pass --manifest to verify release lineage."

    overall_ok = all(entry["ok"] for entry in layers)
    return {
        "ok": overall_ok,
        "configured_checks_ok": overall_ok,
        "coverage": {
            "complete": not missing,
            "missing": missing,
            "scope": (
                "Preflight and writeback run only where required by release lineage. "
                "Runtime hooks and campaign budgets are not assessed."
            ),
        },
        "protected_paths_count": len(policy.protected_paths),
        "layers": layers,
    }


def render_status_markdown(status: dict[str, Any]) -> str:
    """Render a GitHub Flavored Markdown scorecard suitable for $GITHUB_STEP_SUMMARY."""
    verdict = "PASS" if status["ok"] else "FAIL"
    coverage = status["coverage"]
    completeness = "COMPLETE" if coverage["complete"] else "INCOMPLETE"
    lines = [
        f"## ASGA Governance Scorecard — `{verdict}` (coverage: {completeness})",
        "",
        "| Check | Status | Summary |",
        "|---|---|---|",
    ]
    for item in status["layers"]:
        badge = "PASS" if item["ok"] else "FAIL"
        summary = str(item["detail"]).replace("|", "\\|")
        lines.append(f"| {item['layer']} | **{badge}** | {summary} |")
    for check, hint in coverage["missing"].items():
        lines.append(f"| {check} | **NOT CONFIGURED** | {hint} |")
    lines.extend(["", coverage["scope"]])
    lines.append("")
    lines.append(
        f"*Protected path globs configured: `{status['protected_paths_count']}`*"
    )
    return "\n".join(lines) + "\n"
