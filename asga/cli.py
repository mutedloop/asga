"""Command-line interface for the ASGA reference governance engine."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from . import audit, diagnostics, hooks, onboarding, simulation
from .budget import (
    campaign_summary,
    init_campaign,
    pause_campaign,
    record_stage_outcome,
    resume_campaign,
)
from .guard import extract_claude_hook_file_path, guard_file_mutation
from .minter import mint_release_receipt
from .policy import SovereignPolicy, check_governance_conformance
from .preflight import validate_change_preflight
from .receipts import check_writeback
from .release_gate import validate_release_manifest
from .skill_lock import generate_skill_lock, verify_skill_lock
from .status import collect_governance_status, render_status_markdown


def _load_policy(policy_arg: Path | None, default_root: Path) -> SovereignPolicy:
    if policy_arg is not None:
        return SovereignPolicy.from_json(policy_arg.expanduser().resolve())
    candidate = default_root / "asga.policy.json"
    if candidate.is_file():
        return SovereignPolicy.from_json(candidate)
    return SovereignPolicy()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="asga",
        description="Agentic Sovereign Governance Architecture (ASGA) runtime checks.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    audit.register(sub)
    hooks.register(sub)
    onboarding.register(sub)
    simulation.register(sub)
    explain = sub.add_parser("explain", help="Look up a stable diagnostic ID")
    explain.add_argument("code")

    gov = sub.add_parser("check-governance", help="Layer 1: verify docs, skills, links, and tokens")
    gov.add_argument("--repo-root", type=Path, default=Path.cwd())
    gov.add_argument("--policy", type=Path, default=None)
    gov.add_argument("--json", action="store_true")

    pre = sub.add_parser("preflight", help="Layer 2: fail-closed validation of a change/rollout plan")
    pre.add_argument("--plan", type=Path, required=True)
    pre.add_argument("--policy", type=Path, default=None)
    pre.add_argument("--historical-replay", action="store_true")
    pre.add_argument("--legacy-canary", action="store_true")
    pre.add_argument("--json", action="store_true")

    wb = sub.add_parser("check-writeback", help="Layer 3: verify run note, changelog, and assurance receipt")
    wb.add_argument("--plan", type=Path, required=True)
    wb.add_argument("--changelog", type=Path, required=True)
    wb.add_argument("--run-note", type=Path, required=True)
    wb.add_argument("--receipt", type=Path, default=None)
    wb.add_argument("--report", type=Path, default=None)
    wb.add_argument("--policy", type=Path, default=None)
    wb.add_argument("--json", action="store_true")

    rel = sub.add_parser("check-release", help="Layer 4: verify production release manifest lineage")
    rel.add_argument("--manifest", type=Path, required=True)
    rel.add_argument("--policy", type=Path, default=None)
    rel.add_argument("--json", action="store_true")

    grd = sub.add_parser("guard-path", help="Layer 0: real-time pre-edit / pre-commit protected-path guard")
    grd.add_argument("--file", type=Path, default=None, help="Target file path to guard")
    grd.add_argument("--claude-hook", action="store_true", help="Read Claude Code PreToolUse JSON from stdin")
    grd.add_argument("--repo-root", type=Path, default=Path.cwd())
    grd.add_argument("--policy", type=Path, default=None)
    grd.add_argument("--manifest", type=Path, default=None)
    grd.add_argument("--authorization-receipt", type=Path, default=None)
    grd.add_argument("--json", action="store_true")

    mnt = sub.add_parser("mint-release-receipt", help="Verify gates and mint SHA-256-bound release receipt")
    mnt.add_argument("--service", required=True)
    mnt.add_argument("--version", required=True)
    mnt.add_argument("--plan", type=Path, required=True)
    mnt.add_argument("--deploy-config", type=Path, required=True)
    mnt.add_argument("--benchmark-report", type=Path, required=True)
    mnt.add_argument("--changelog", type=Path, required=True)
    mnt.add_argument("--run-note", type=Path, required=True)
    mnt.add_argument("--assurance-receipt", type=Path, default=None)
    mnt.add_argument("--authorized-by", required=True)
    mnt.add_argument("--out", type=Path, required=True)
    mnt.add_argument("--base-dir", type=Path, required=True)
    mnt.add_argument("--policy", type=Path, default=None)
    mnt.add_argument("--json", action="store_true")

    sts = sub.add_parser(
        "status", aliases=["doctor"],
        help="Governance scorecard (doctor requires complete scorecard coverage)",
    )
    sts.add_argument("--strict", action="store_true", help="Fail on incomplete coverage (default for doctor)")
    sts.add_argument("--repo-root", type=Path, default=Path.cwd())
    sts.add_argument("--policy", type=Path, default=None)
    sts.add_argument("--manifest", type=Path, default=None)
    sts.add_argument("--skill-lock", type=Path, default=None)
    sts.add_argument("--markdown", action="store_true")
    sts.add_argument("--json", action="store_true")

    lck = sub.add_parser("lock-skills", help="Compute deterministic SHA-256 tree lock for SKILL.md folders")
    lck.add_argument("--repo-root", type=Path, default=Path.cwd())
    lck.add_argument(
        "--skills-dir",
        dest="skills_dirs",
        action="append",
        default=None,
        help="Skill parent directory relative to repo root (repeatable)",
    )
    lck.add_argument("--out", type=Path, required=True)

    clk = sub.add_parser("check-skill-lock", help="Verify SKILL.md directories against locked SHA-256 digests")
    clk.add_argument("--repo-root", type=Path, default=Path.cwd())
    clk.add_argument("--lockfile", type=Path, required=True)
    clk.add_argument("--json", action="store_true")

    for gate in (gov, pre, wb, rel, grd, sts, clk):
        gate.add_argument("--format", choices=("json", "sarif"), help="Structured diagnostic output")

    bdg = sub.add_parser("budget", help="Bounded unattended loop budget & circuit-breaker controller")
    bdg_sub = bdg.add_subparsers(dest="budget_command", required=True)

    b_init = bdg_sub.add_parser("init", help="Initialize a bounded unattended campaign")
    b_init.add_argument("--state", type=Path, required=True)
    b_init.add_argument("--name", required=True)
    b_init.add_argument("--branch", dest="branches", action="append", required=True)
    b_init.add_argument("--max-iterations", type=int, default=10)
    b_init.add_argument("--max-retries-per-stage", type=int, default=1)
    b_init.add_argument("--max-wall-minutes", type=int, default=60)

    b_rec = bdg_sub.add_parser("record", help="Record a stage pass/fail outcome")
    b_rec.add_argument("--state", type=Path, required=True)
    b_rec.add_argument("--branch", required=True)
    b_rec.add_argument("--stage", required=True)
    b_rec.add_argument("--outcome", choices=("pass", "fail"), required=True)
    b_rec.add_argument("--detail", required=True)
    b_rec.add_argument("--converged", action="store_true")

    b_pause = bdg_sub.add_parser("pause", help="Pause campaign (stops active wall-clock timer)")
    b_pause.add_argument("--state", type=Path, required=True)
    b_pause.add_argument("--reason", required=True)

    b_res = bdg_sub.add_parser("resume", help="Resume paused campaign")
    b_res.add_argument("--state", type=Path, required=True)
    b_res.add_argument("--reason", required=True)

    b_st = bdg_sub.add_parser("status", help="Inspect campaign budget and branch status")
    b_st.add_argument("--state", type=Path, required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if getattr(args, "format", None):
            if getattr(args, "claude_hook", False):
                raise ValueError("Hook output cannot be combined with --format")
            args.json = True
        return _dispatch(args)
    except (OSError, ValueError) as exc:
        if getattr(args, "format", None) == "sarif":
            command = "status" if args.command == "doctor" else args.command
            source = next((getattr(args, key) for key in ("policy", "manifest", "plan", "lockfile", "file")
                           if getattr(args, key, None)), Path("asga.policy.json"))
            print(json.dumps(diagnostics.sarif(diagnostics.findings(command, source, [str(exc)])), indent=2))
        elif getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 2


def _decision(
    args: argparse.Namespace, policy: SovereignPolicy | None, path: Path,
    issues: list[str], payload: dict[str, Any],
) -> None:
    command = "status" if args.command == "doctor" else args.command
    harness = "claude" if getattr(args, "claude_hook", False) else "cli"
    audit.record(command, "allow" if payload["ok"] else "deny", policy, harness)
    if args.json:
        items = diagnostics.findings(command, path, issues)
        report = diagnostics.sarif(items) if args.format == "sarif" else dict(payload, diagnostics=items)
        print(json.dumps(report, indent=2))


def _dispatch(args: argparse.Namespace) -> int:
    if args.command == "explain":
        print(json.dumps(diagnostics.explain(args.code), indent=2))
        return 0
    if args.command == "audit":
        return audit.run(args)
    if args.command == "hooks":
        return hooks.run(args)
    if args.command == "init":
        return onboarding.run(args)
    if args.command == "policy":
        return simulation.run(args)
    if args.command == "check-governance":
        root = args.repo_root.expanduser().resolve()
        policy = _load_policy(args.policy, root)
        issues = check_governance_conformance(root, policy)
        _decision(args, policy, args.policy or root / "asga.policy.json", issues, {"ok": not issues, "issues": issues})
        if args.json:
            return int(bool(issues))
        if issues:
            print(f"ASGA governance conformance FAILED ({len(issues)} issues):", file=sys.stderr)
            for issue in issues:
                print(f"- {issue}", file=sys.stderr)
        else:
            print(
                f"ASGA governance conformance PASS: {len(policy.governed_docs)} governed docs verified."
            )
        return 1 if issues else 0

    if args.command == "preflight":
        plan_path = args.plan.expanduser().resolve()
        policy = _load_policy(args.policy, plan_path.parent)
        try:
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            report = validate_change_preflight(
                plan,
                policy,
                historical_replay=args.historical_replay,
                allow_legacy_canary=args.legacy_canary,
            )
        except (OSError, ValueError) as exc:
            _decision(args, policy, plan_path, [str(exc)], {"ok": False, "error": str(exc)})
            if not args.json:
                print(f"FAIL {plan_path.name}: {exc}", file=sys.stderr)
            return 1
        _decision(args, policy, plan_path, [], {"ok": True, "report": report})
        if not args.json:
            extra = (
                f"canary={report['canary_traffic_pct']}% "
                if "canary_traffic_pct" in report
                else f"rules={len(policy.plan_rules)} "
            )
            print(
                f"PASS {plan_path.name}: service={report['service']} "
                f"mode={report['execution_mode']} {extra}"
                f"prospective={report['prospective_policy']}"
            )
        return 0

    if args.command == "check-writeback":
        plan_path = args.plan.expanduser().resolve()
        policy = _load_policy(args.policy, plan_path.parent)
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        checks, errors = check_writeback(
            plan=plan,
            plan_id=str(plan.get("plan_id", plan_path.stem)),
            changelog_path=args.changelog.expanduser().resolve(),
            run_note_path=args.run_note.expanduser().resolve(),
            receipt_path=args.receipt.expanduser().resolve() if args.receipt else None,
            report_path=args.report.expanduser().resolve() if args.report else None,
            policy=policy,
        )
        ok = not errors
        _decision(args, policy, plan_path, errors, {"ok": ok, "checks": checks, "errors": errors})
        if not args.json:
            print(f"Writeback check: {'PASS' if ok else 'FAIL'}")
            for name, passed in checks.items():
                print(f"  [{'x' if passed else ' '}] {name}")
            for err in errors:
                print(f"  ! {err}", file=sys.stderr)
        return 0 if ok else 1

    if args.command == "check-release":
        manifest_path = args.manifest.expanduser().resolve()
        policy = _load_policy(args.policy, manifest_path.parent)
        issues = validate_release_manifest(manifest_path, policy)
        _decision(args, policy, manifest_path, issues, {"ok": not issues, "issues": issues})
        if args.json:
            return int(bool(issues))
        if issues:
            print(f"Release lineage check FAILED ({len(issues)} issues):", file=sys.stderr)
            for issue in issues:
                print(f"- {issue}", file=sys.stderr)
        else:
            print(f"Release lineage check PASS: {manifest_path.name} verified.")
        return 1 if issues else 0

    if args.command == "guard-path":
        root = args.repo_root.expanduser().resolve()
        policy = _load_policy(args.policy, root)
        target_path = args.file
        if target_path is None and args.claude_hook:
            extracted = extract_claude_hook_file_path(sys.stdin.read())
            if extracted is None:
                return 0
            target_path = Path(extracted)
        if target_path is None:
            raise ValueError("supply --file <path> or --claude-hook")
        allowed, message = guard_file_mutation(
            target_path,
            root,
            policy,
            authorization_receipt=(
                args.authorization_receipt.expanduser().resolve()
                if args.authorization_receipt
                else None
            ),
            manifest_path=args.manifest.expanduser().resolve() if args.manifest else None,
        )
        _decision(args, policy, root / target_path, [] if allowed else [message], {"ok": allowed, "message": message})
        if allowed:
            if not args.claude_hook and not args.json:
                print(message)
        elif not args.json:
            print(message, file=sys.stderr)
        # Exit 2 on Claude hook block so PreToolUse halts the tool call with stderr feedback.
        return 0 if allowed else (2 if args.claude_hook else 1)

    if args.command == "mint-release-receipt":
        base = args.base_dir.expanduser().resolve()
        policy = _load_policy(args.policy, base)
        receipt = mint_release_receipt(
            service=args.service,
            version=args.version,
            plan_path=args.plan.expanduser().resolve(),
            deploy_config_path=args.deploy_config.expanduser().resolve(),
            benchmark_report_path=args.benchmark_report.expanduser().resolve(),
            changelog_path=args.changelog.expanduser().resolve(),
            run_note_path=args.run_note.expanduser().resolve(),
            assurance_receipt_path=(
                args.assurance_receipt.expanduser().resolve()
                if args.assurance_receipt
                else None
            ),
            authorized_by=args.authorized_by,
            out_path=args.out.expanduser().resolve(),
            base_dir=base,
            policy=policy,
        )
        if args.json:
            print(json.dumps({"ok": True, "receipt": receipt}, indent=2))
        else:
            print(
                f"Minted release receipt {args.out}: service={receipt['service']} "
                f"v{receipt['release_version']} sha256={receipt['deploy_config_sha256'][:12]}..."
            )
        return 0

    if args.command in ("status", "doctor"):
        root = args.repo_root.expanduser().resolve()
        policy = _load_policy(args.policy, root)
        status = collect_governance_status(
            repo_root=root,
            policy=policy,
            manifest_path=args.manifest.expanduser().resolve() if args.manifest else None,
            skill_lock_path=args.skill_lock.expanduser().resolve() if args.skill_lock else None,
        )
        if args.strict or args.command == "doctor":
            status["ok"] = status["ok"] and status["coverage"]["complete"]
        findings = [issue for layer in status["layers"] for issue in layer["issues"]]
        if args.strict or args.command == "doctor":
            findings.extend(status["coverage"]["missing"].values())
        _decision(args, policy, args.policy or root / "asga.policy.json", findings, status)
        if not args.json:
            sys.stdout.write(render_status_markdown(status))
        return 0 if status["ok"] else 1

    if args.command == "lock-skills":
        root = args.repo_root.expanduser().resolve()
        search_dirs = args.skills_dirs or ["skills", ".agents/skills", ".github/skills", ".claude/skills"]
        lock_payload = generate_skill_lock(root, search_dirs)
        out = args.out.expanduser().resolve()
        if not out.is_relative_to(root):
            raise ValueError(f"lockfile output path escapes repo root: {out}")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(lock_payload, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {out.relative_to(root)} ({len(lock_payload['skills'])} skill package(s) pinned).")
        return 0

    if args.command == "check-skill-lock":
        root = args.repo_root.expanduser().resolve()
        lock_path = args.lockfile.expanduser().resolve()
        issues = verify_skill_lock(root, lock_path)
        _decision(args, None, lock_path, issues, {"ok": not issues, "issues": issues})
        if args.json:
            return int(bool(issues))
        if issues:
            print(f"Skill lock check FAILED ({len(issues)} issues):", file=sys.stderr)
            for issue in issues:
                print(f"- {issue}", file=sys.stderr)
        else:
            print(f"Skill lock check PASS: {lock_path.name} verified.")
        return 1 if issues else 0

    if args.command == "budget":
        state_path = args.state.expanduser().resolve()
        if args.budget_command == "init":
            state = init_campaign(
                state_path,
                campaign_name=args.name,
                branches=args.branches,
                max_iterations=args.max_iterations,
                max_retries_per_stage=args.max_retries_per_stage,
                max_wall_minutes=args.max_wall_minutes,
            )
        elif args.budget_command == "record":
            state = record_stage_outcome(
                state_path,
                branch=args.branch,
                stage=args.stage,
                outcome=args.outcome,
                detail=args.detail,
                converged=args.converged,
            )
            stage = state["branches"][args.branch]["stage"]
            decision = stage if stage in audit.DECISIONS else ("retry" if args.outcome == "fail" else "allow")
            audit.record("budget", decision, None)
        elif args.budget_command == "pause":
            state = pause_campaign(state_path, reason=args.reason)
        elif args.budget_command == "resume":
            state = resume_campaign(state_path, reason=args.reason)
        else:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        print(json.dumps(campaign_summary(state), indent=2))
        return 0

    return 2
