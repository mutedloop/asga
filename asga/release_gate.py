"""Layer 4: Sovereign Release Lineage Gate.

Prevents an AI coding agent (or hurried human) from editing production deployment
manifests until deterministic verification, baseline-controlled canary evidence,
writeback, and explicit human authorization are cryptographically bound.
Grandfathers existing pre-cutoff production versions without rewriting history.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .policy import SovereignPolicy, finite_number, nonempty_str, parse_semver, sha256_file
from .preflight import lookup_dot_path, validate_change_preflight
from .receipts import check_writeback


def _resolve_within(base_dir: Path, rel_path: str) -> Path | None:
    resolved = (base_dir / rel_path).resolve()
    return resolved if resolved.is_relative_to(base_dir) else None


def verify_benchmark_report(report_path: Path, policy: SovereignPolicy) -> list[str]:
    issues: list[str] = []
    if not report_path.is_file():
        return [f"missing benchmark/canary report: {report_path}"]
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"invalid benchmark report JSON ({report_path.name}): {exc}"]
    if not isinstance(report, dict):
        return [f"{report_path.name}: report must be a JSON object"]

    baseline = report.get("baseline_control")
    candidate = report.get("candidate")
    if not isinstance(baseline, dict) or not isinstance(candidate, dict):
        return [f"{report_path.name}: must include both 'baseline_control' and 'candidate' metrics"]

    if policy.enforce_rollout_preset:
        if candidate.get("integration_tests_passed") is not True:
            issues.append(f"{report_path.name}: candidate.integration_tests_passed must be true")
        p95 = finite_number(candidate.get("p95_latency_ms"))
        err_rate = finite_number(candidate.get("error_rate"))
        if p95 is None or p95 <= 0.0 or p95 > policy.max_p95_latency_ms:
            issues.append(
                f"{report_path.name}: candidate p95_latency_ms={candidate.get('p95_latency_ms')!r} "
                f"must be a finite number in (0, {policy.max_p95_latency_ms}]"
            )
        if err_rate is None or err_rate < 0.0 or err_rate > policy.max_error_rate:
            issues.append(
                f"{report_path.name}: candidate error_rate={candidate.get('error_rate')!r} "
                f"must be a finite number in [0, {policy.max_error_rate}]"
            )

    for gate in policy.metric_gates:
        field_path = nonempty_str(gate.get("field"))
        if field_path is None:
            issues.append(f"{report_path.name}: metric_gate missing 'field'")
            continue
        found, value = lookup_dot_path(report, field_path)
        if not found:
            issues.append(f"{report_path.name}: missing required metric {field_path!r}")
            continue
        if "equals" in gate:
            expected = gate["equals"]
            if isinstance(value, bool) != isinstance(expected, bool) or value != expected:
                issues.append(f"{report_path.name}: {field_path}={value!r} must equal {expected!r}")
        if "min" in gate or "max" in gate or "max_regression_pct" in gate:
            num = finite_number(value)
            if num is None:
                issues.append(f"{report_path.name}: {field_path}={value!r} must be a finite number")
                continue
            min_bound = finite_number(gate.get("min")) if "min" in gate else None
            max_bound = finite_number(gate.get("max")) if "max" in gate else None
            if min_bound is not None and num < min_bound:
                issues.append(f"{report_path.name}: {field_path}={num} < min {min_bound}")
            if max_bound is not None and num > max_bound:
                issues.append(f"{report_path.name}: {field_path}={num} > max {max_bound}")
            if "max_regression_pct" in gate:
                base_field = nonempty_str(gate.get("baseline_field"))
                max_reg = finite_number(gate.get("max_regression_pct"))
                found_base, base_raw = lookup_dot_path(report, base_field or "")
                base_num = finite_number(base_raw) if found_base else None
                if base_num is None or base_num <= 0.0 or max_reg is None:
                    issues.append(
                        f"{report_path.name}: invalid baseline_field {base_field!r} for regression check"
                    )
                else:
                    reg_pct = ((num - base_num) / base_num) * 100.0
                    if reg_pct > max_reg:
                        issues.append(
                            f"{report_path.name}: {field_path} regressed by {reg_pct:.2f}% "
                            f"vs {base_field} (limit {max_reg}%)"
                        )
    return issues


def validate_release_manifest(
    manifest_path: Path,
    policy: SovereignPolicy,
) -> list[str]:
    """Validate all services in a production release manifest."""
    if not manifest_path.is_file():
        return [f"release manifest not found: {manifest_path}"]

    base_dir = manifest_path.resolve().parent
    raw: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
    services = raw.get("services", [])
    if not isinstance(services, list) or not services:
        return [f"{manifest_path}: 'services' must be a non-empty list"]

    issues: list[str] = []
    for entry in services:
        if not isinstance(entry, dict):
            issues.append(f"{manifest_path}: each service entry must be an object")
            continue
        name = nonempty_str(entry.get("service")) or "<unnamed>"
        version = nonempty_str(entry.get("version"))
        if version is None or parse_semver(version) is None:
            issues.append(f"{name}: version {entry.get('version')!r} must be valid MAJOR.MINOR.PATCH SemVer")
            continue
        config_rel = nonempty_str(entry.get("deploy_config"))
        plan_rel = nonempty_str(entry.get("change_plan"))

        config_path = _resolve_within(base_dir, config_rel) if config_rel else None
        if config_path is None:
            issues.append(
                f"{name} ({version}): deploy_config invalid or escapes manifest directory: "
                f"{entry.get('deploy_config')!r}"
            )
            continue
        if not config_path.is_file():
            issues.append(f"{name} ({version}): deploy_config does not exist: {config_rel!r}")
            continue

        deploy_cfg = json.loads(config_path.read_text(encoding="utf-8"))
        cfg_version = nonempty_str(deploy_cfg.get("version"))
        if cfg_version is None or cfg_version.lstrip("v") != version.lstrip("v"):
            issues.append(
                f"{name}: deploy_config version {deploy_cfg.get('version')!r} "
                f"does not match manifest version {version!r}"
            )

        # Grandfather historical releases below the prospective cutoff.
        if not policy.is_prospective_release_version(version):
            continue

        receipt_rel = nonempty_str(entry.get("release_receipt"))
        if receipt_rel is None:
            issues.append(
                f"{name} ({version}): prospective release (>= v{policy.prospective_release_cutoff}) "
                "requires a 'release_receipt' path"
            )
            continue

        receipt_path = _resolve_within(base_dir, receipt_rel)
        if receipt_path is None:
            issues.append(f"{name} ({version}): release_receipt escapes manifest directory: {receipt_rel!r}")
            continue
        if not receipt_path.is_file():
            issues.append(f"{name} ({version}): release_receipt file not found: {receipt_rel}")
            continue

        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        if receipt.get("deployment_approved") is not True:
            issues.append(f"{name} ({version}): release_receipt must set deployment_approved=true")
        rcpt_ver = nonempty_str(receipt.get("release_version"))
        if rcpt_ver is None or rcpt_ver.lstrip("v") != version.lstrip("v"):
            issues.append(
                f"{name} ({version}): release_receipt version {receipt.get('release_version')!r} mismatch"
            )
        if nonempty_str(receipt.get("human_authorization")) is None:
            issues.append(f"{name} ({version}): release_receipt requires non-empty human_authorization")

        expected_cfg_sha = nonempty_str(receipt.get("deploy_config_sha256")) or ""
        actual_cfg_sha = sha256_file(config_path)
        if expected_cfg_sha != actual_cfg_sha:
            issues.append(
                f"{name} ({version}): deploy_config SHA-256 mismatch "
                f"(receipt={expected_cfg_sha[:12]}..., actual={actual_cfg_sha[:12]}...)"
            )

        plan_path = _resolve_within(base_dir, plan_rel) if plan_rel else None
        if plan_path is None or not plan_path.is_file():
            issues.append(f"{name} ({version}): change_plan missing or outside manifest root: {plan_rel!r}")
            continue
        plan_data = json.loads(plan_path.read_text(encoding="utf-8"))
        try:
            validate_change_preflight(plan_data, policy)
        except ValueError as exc:
            issues.append(f"{name} ({version}) preflight check failed: {exc}")

        report_rel = nonempty_str(receipt.get("benchmark_report"))
        report_path = _resolve_within(base_dir, report_rel) if report_rel else None
        if report_path is None:
            issues.append(f"{name} ({version}): benchmark_report missing or outside manifest root")
            continue
        issues.extend(
            f"{name} ({version}): {msg}"
            for msg in verify_benchmark_report(report_path, policy)
        )
        if report_path.is_file():
            if (nonempty_str(receipt.get("benchmark_report_sha256")) or "") != sha256_file(report_path):
                issues.append(f"{name} ({version}): benchmark_report_sha256 mismatch")

        assurance_rel = nonempty_str(receipt.get("assurance_receipt"))
        assurance_path = _resolve_within(base_dir, assurance_rel) if assurance_rel else None
        if assurance_rel is not None and assurance_path is None:
            issues.append(f"{name} ({version}): assurance_receipt escapes manifest root")
            continue

        changelog_rel = nonempty_str(receipt.get("changelog")) or "CHANGELOG.md"
        run_note_rel = nonempty_str(receipt.get("run_note")) or ""
        changelog_path = _resolve_within(base_dir, changelog_rel)
        run_note_path = _resolve_within(base_dir, run_note_rel) if run_note_rel else None
        if changelog_path is None or run_note_path is None:
            issues.append(f"{name} ({version}): changelog or run_note missing or outside manifest root")
            continue

        _, wb_errors = check_writeback(
            plan=plan_data,
            plan_id=nonempty_str(plan_data.get("plan_id")) or "",
            changelog_path=changelog_path,
            run_note_path=run_note_path,
            receipt_path=assurance_path,
            report_path=report_path if report_path.is_file() else None,
            policy=policy,
        )
        for err in wb_errors:
            issues.append(f"{name} ({version}) writeback check failed: {err}")

        if policy.release_evidence and report_path.is_file():
            from .evidence import check_evidence

            for err in check_evidence(base_dir, entry, raw.get("environment"), policy,
                                      actual_cfg_sha, plan_path, report_path, receipt_path):
                issues.append(f"{name} ({version}): {err}")

    return issues
