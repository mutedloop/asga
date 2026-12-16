"""Enhancement 3a: Fail-Closed Release Receipt Minter (`mint-release-receipt`).

Eliminates manual `shasum -a 256` copy-paste friction for human reviewers while
refusing to mint a release receipt unless Layer 2 preflight, baseline-controlled
benchmark gates, and Layer 3 writeback all pass.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .policy import SovereignPolicy, nonempty_str, parse_semver, sha256_file
from .preflight import validate_change_preflight
from .receipts import check_writeback
from .release_gate import verify_benchmark_report


def mint_release_receipt(
    *,
    service: str,
    version: str,
    plan_path: Path,
    deploy_config_path: Path,
    benchmark_report_path: Path,
    changelog_path: Path,
    run_note_path: Path,
    assurance_receipt_path: Path | None,
    authorized_by: str,
    out_path: Path,
    base_dir: Path,
    policy: SovereignPolicy,
) -> dict[str, Any]:
    """Verify all upstream gates and write a canonical SHA-256-bound release receipt."""
    clean_service = nonempty_str(service)
    clean_version = nonempty_str(version)
    clean_auth = nonempty_str(authorized_by)
    if clean_service is None:
        raise ValueError("service must be a non-empty string")
    if clean_version is None or parse_semver(clean_version) is None:
        raise ValueError(f"version {version!r} must be valid MAJOR.MINOR.PATCH SemVer")
    if clean_auth is None:
        raise ValueError("authorized_by (human_authorization) must be a non-empty string")

    root = base_dir.resolve()
    for label, candidate in (
        ("plan", plan_path),
        ("deploy_config", deploy_config_path),
        ("benchmark_report", benchmark_report_path),
        ("changelog", changelog_path),
        ("run_note", run_note_path),
        ("out", out_path),
    ):
        if not candidate.resolve().is_relative_to(root):
            raise ValueError(f"{label} path escapes manifest base_dir ({root}): {candidate}")

    if not deploy_config_path.is_file():
        raise ValueError(f"deploy_config not found: {deploy_config_path}")
    deploy_cfg = json.loads(deploy_config_path.read_text(encoding="utf-8"))
    cfg_ver = nonempty_str(deploy_cfg.get("version"))
    if cfg_ver is None or cfg_ver.lstrip("v") != clean_version.lstrip("v"):
        raise ValueError(
            f"deploy_config version {deploy_cfg.get('version')!r} does not match {clean_version!r}"
        )

    plan_data = json.loads(plan_path.read_text(encoding="utf-8"))
    validate_change_preflight(plan_data, policy)

    bench_issues = verify_benchmark_report(benchmark_report_path, policy)
    if bench_issues:
        raise ValueError(f"cannot mint receipt; benchmark check failed: {bench_issues[0]}")

    _, wb_errors = check_writeback(
        plan=plan_data,
        plan_id=nonempty_str(plan_data.get("plan_id")) or "",
        changelog_path=changelog_path,
        run_note_path=run_note_path,
        receipt_path=assurance_receipt_path,
        report_path=benchmark_report_path,
        policy=policy,
    )
    if wb_errors:
        raise ValueError(f"cannot mint receipt; writeback incomplete: {wb_errors[0]}")

    receipt_payload: dict[str, Any] = {
        "service": clean_service,
        "release_version": clean_version.lstrip("v"),
        "deployment_approved": True,
        "human_authorization": clean_auth,
        "deploy_config_sha256": sha256_file(deploy_config_path),
        "benchmark_report": benchmark_report_path.resolve().relative_to(root).as_posix(),
        "benchmark_report_sha256": sha256_file(benchmark_report_path),
        "changelog": changelog_path.resolve().relative_to(root).as_posix(),
        "run_note": run_note_path.resolve().relative_to(root).as_posix(),
    }
    if assurance_receipt_path is not None:
        if not assurance_receipt_path.resolve().is_relative_to(root):
            raise ValueError(f"assurance_receipt escapes base_dir: {assurance_receipt_path}")
        receipt_payload["assurance_receipt"] = (
            assurance_receipt_path.resolve().relative_to(root).as_posix()
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(receipt_payload, indent=2) + "\n", encoding="utf-8")
    return receipt_payload
