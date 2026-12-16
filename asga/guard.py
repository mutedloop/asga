"""Layer 0: Real-Time Protected-Path Interception Guard (`guard-path`).

Used in Claude Code `PreToolUse` hooks, Git `pre-commit` hooks, or agent tool
wrappers to block direct mutations to production deployment manifests (`protected_paths`)
unless an explicit human authorization receipt or passing release manifest exists.
"""

from __future__ import annotations

from collections.abc import Sequence
from fnmatch import fnmatchcase
import json
from pathlib import Path
from typing import Any

from .policy import SovereignPolicy, nonempty_str
from .release_gate import validate_release_manifest


def matches_protected_path(rel_posix: str, patterns: Sequence[str]) -> str | None:
    """Return the first matching protected_paths glob, or None."""
    normalized = rel_posix.lstrip("./")
    for pattern in patterns:
        clean_pat = pattern.strip().lstrip("./")
        if clean_pat and fnmatchcase(normalized, clean_pat):
            return pattern
    return None


def extract_claude_hook_file_path(stdin_text: str) -> str | None:
    """Extract target file path from a Claude Code PreToolUse JSON payload."""
    if not stdin_text.strip():
        return None
    payload: Any = json.loads(stdin_text)
    if not isinstance(payload, dict):
        return None
    tool_input = payload.get("tool_input")
    if isinstance(tool_input, dict):
        for key in ("file_path", "path", "target_file"):
            candidate = nonempty_str(tool_input.get(key))
            if candidate is not None:
                return candidate
    return None


def guard_file_mutation(
    target_file: Path,
    repo_root: Path,
    policy: SovereignPolicy,
    *,
    authorization_receipt: Path | None = None,
    manifest_path: Path | None = None,
) -> tuple[bool, str]:
    """Return (allowed, message) for an attempted or staged edit to target_file.

    - For pre-edit hooks (`PreToolUse` / `--claude-hook`), omit `manifest_path` and
      require an explicit `authorization_receipt` granting `allowed_paths` matching
      `target_file` (since the file on disk has not been modified yet).
    - For post-edit / `pre-commit` checks, pass `manifest_path` to verify that the
      modified files on disk still satisfy SHA-256 release lineage.
    """
    root = repo_root.resolve()
    resolved_target = (
        target_file.resolve()
        if target_file.is_absolute()
        else (root / target_file).resolve()
    )
    if not resolved_target.is_relative_to(root):
        return False, f"BLOCKED: target path escapes repository root: {target_file}"

    rel_posix = resolved_target.relative_to(root).as_posix()
    matched_pattern = matches_protected_path(rel_posix, policy.protected_paths)
    if matched_pattern is None:
        return True, f"ALLOWED: {rel_posix} is not in protected_paths"

    if authorization_receipt is not None:
        rcpt_resolved = authorization_receipt.resolve()
        if not rcpt_resolved.is_relative_to(root) or not rcpt_resolved.is_file():
            return (
                False,
                f"BLOCKED ({matched_pattern}): authorization receipt missing or outside repo: "
                f"{authorization_receipt}",
            )
        try:
            rcpt = json.loads(rcpt_resolved.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return False, f"BLOCKED ({matched_pattern}): invalid authorization receipt JSON: {exc}"
        if not isinstance(rcpt, dict):
            return False, f"BLOCKED ({matched_pattern}): authorization receipt must be a JSON object"

        approved = rcpt.get("approved") is True or rcpt.get("deployment_approved") is True
        has_auth = nonempty_str(rcpt.get("human_authorization")) is not None
        allowed_globs = rcpt.get("allowed_paths")
        scope_ok = (
            isinstance(allowed_globs, list)
            and bool(allowed_globs)
            and all(nonempty_str(g) is not None for g in allowed_globs)
            and matches_protected_path(rel_posix, [str(g) for g in allowed_globs]) is not None
        )
        if approved and has_auth and scope_ok:
            return (
                True,
                f"ALLOWED ({matched_pattern}): path-scoped grant verified in "
                f"{rcpt_resolved.relative_to(root)}",
            )
        return (
            False,
            f"BLOCKED ({matched_pattern}): receipt {rcpt_resolved.name} must set "
            "approved=true (or deployment_approved=true), non-empty human_authorization, "
            f"and allowed_paths matching {rel_posix!r}",
        )

    if manifest_path is not None and manifest_path.is_file():
        issues = validate_release_manifest(manifest_path.resolve(), policy)
        if not issues:
            return True, f"ALLOWED ({matched_pattern}): post-edit release manifest lineage is valid"
        return (
            False,
            f"BLOCKED ({matched_pattern}): {rel_posix} is protected and release lineage "
            f"has {len(issues)} issue(s): {issues[0]}",
        )

    return (
        False,
        f"BLOCKED ({matched_pattern}): {rel_posix} is a protected production path. "
        "Complete preflight, baseline verification, and writeback, then request human "
        "approval (or supply a path-scoped --authorization-receipt) before editing.",
    )
