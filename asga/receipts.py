"""Layer 3: Hash-Bound Assurance Receipts & Writeback Verification.

Replaces fragile substring checks or ephemeral `/tmp` outputs with durable,
SHA-256-bound receipts stored alongside run notes. External AI/review models are
strictly advisory (`advisory_only: true`); deterministic gates own eligibility.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from .policy import SovereignPolicy, nonempty_str, sha256_file


_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_WAIVER_RE = re.compile(r"\bASSURANCE_WAIVER\s*:\s*(\S.+)", re.IGNORECASE)


def _extract_run_note_section(note_text: str, plan_id: str) -> str | None:
    if not plan_id:
        return None
    heading = re.compile(rf"^##\s+{re.escape(plan_id)}(?:\s|$).*$", re.MULTILINE)
    match = heading.search(note_text)
    if match is None:
        return None
    next_heading = re.compile(r"^##\s+\S", re.MULTILINE).search(note_text, match.end())
    return note_text[match.start(): next_heading.start() if next_heading else len(note_text)]


def verify_assurance_receipt(
    receipt_path: Path,
    policy: SovereignPolicy,
    *,
    expected_report_path: Path | None = None,
) -> str | None:
    """Return None when the assurance receipt is valid, or an error description."""
    if not receipt_path.is_file():
        return f"missing assurance receipt at {receipt_path}"
    try:
        record = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"invalid assurance receipt JSON ({receipt_path.name}): {exc}"
    if not isinstance(record, dict):
        return f"assurance receipt {receipt_path.name} must be a JSON object"

    missing = [key for key in policy.assurance_required_keys if key not in record]
    if missing:
        return f"assurance receipt missing required keys: {missing}"
    if record.get("transport") != policy.assurance_transport:
        return (
            f"assurance receipt transport must be {policy.assurance_transport!r} "
            f"(got {record.get('transport')!r})"
        )
    if record.get("advisory_only") is not True:
        return "assurance receipt must record advisory_only=true (external models never own acceptance)"

    fingerprint = nonempty_str(record.get("request_fingerprint"))
    if fingerprint is None:
        return "assurance receipt request_fingerprint must be a non-empty string"

    report_sha = nonempty_str(record.get("report_sha256")) or ""
    if not _HEX64_RE.fullmatch(report_sha):
        return "assurance receipt report_sha256 must be a 64-char lowercase SHA-256 hex digest"

    if expected_report_path is not None:
        if not expected_report_path.is_file():
            return f"referenced benchmark/test report not found: {expected_report_path}"
        actual_sha = sha256_file(expected_report_path)
        if report_sha != actual_sha:
            return (
                f"assurance receipt report_sha256 ({report_sha[:12]}...) does not match "
                f"{expected_report_path.name} ({actual_sha[:12]}...)"
            )
    return None


def check_writeback(
    *,
    plan: dict[str, Any],
    plan_id: str,
    changelog_path: Path,
    run_note_path: Path,
    receipt_path: Path | None,
    report_path: Path | None,
    policy: SovereignPolicy,
) -> tuple[dict[str, bool], list[str]]:
    """Verify complete institutional memory writeback for a completed run."""
    errors: list[str] = []
    changelog_text = changelog_path.read_text(encoding="utf-8") if changelog_path.is_file() else ""
    note_text = run_note_path.read_text(encoding="utf-8") if run_note_path.is_file() else ""

    clean_plan_id = nonempty_str(plan_id) or ""
    has_decision = nonempty_str(plan.get("decision")) is not None
    has_results = nonempty_str(plan.get("results_summary")) is not None
    has_changelog_row = bool(
        clean_plan_id
        and re.search(rf"(?<![A-Za-z0-9_-]){re.escape(clean_plan_id)}(?![A-Za-z0-9_-])", changelog_text)
    )
    note_section = _extract_run_note_section(note_text, clean_plan_id)

    checks: dict[str, bool] = {
        "plan results_summary recorded": has_results,
        "plan decision recorded": has_decision,
        f"changelog entry ({clean_plan_id})": has_changelog_row,
        f"run note section (## {clean_plan_id})": note_section is not None,
    }

    prospective = policy.is_prospective_plan_date(nonempty_str(plan.get("created_date")))
    if prospective or (receipt_path is not None and receipt_path.is_file()):
        plan_waiver = nonempty_str(plan.get("assurance_waiver"))
        note_waiver = bool(note_section and _WAIVER_RE.search(note_section))
        if plan_waiver is not None and note_waiver:
            checks["verified direct_api assurance receipt (or dual ASSURANCE_WAIVER)"] = True
        elif receipt_path is None:
            checks["verified direct_api assurance receipt (or dual ASSURANCE_WAIVER)"] = False
            errors.append("missing receipt_path and no dual ASSURANCE_WAIVER recorded")
        else:
            err = verify_assurance_receipt(
                receipt_path,
                policy,
                expected_report_path=report_path,
            )
            checks["verified direct_api assurance receipt (or dual ASSURANCE_WAIVER)"] = err is None
            if err is not None:
                errors.append(err)

    for label, passed in checks.items():
        if not passed and label not in ("verified direct_api assurance receipt (or dual ASSURANCE_WAIVER)",):
            errors.append(f"incomplete writeback item: {label}")
    return checks, errors
