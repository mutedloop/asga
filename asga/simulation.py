"""Read-only comparisons of working-tree policy and a Git revision."""

import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
from typing import Any

from .policy import SovereignPolicy, parse_iso_date
from .preflight import validate_change_preflight


def register(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("policy", help="Compare policies or replay plan history without writing")
    commands = parser.add_subparsers(dest="operation", required=True)
    for operation in ("diff", "simulate"):
        action = commands.add_parser(operation)
        action.add_argument("--base", default="HEAD", help="Git revision containing the baseline policy")
        action.add_argument("--policy", type=Path, default=Path("asga.policy.json"))
        if operation == "simulate":
            action.add_argument("--history", type=Path, required=True, help="Directory of JSON plans")


def _git(directory: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=directory, capture_output=True, text=True)
    if result.returncode:
        raise ValueError(result.stderr.strip() or "Unable to read Git baseline")
    return result.stdout


def _evaluate(plan: dict[str, Any], policy: SovereignPolicy) -> dict[str, Any]:
    try:
        report = validate_change_preflight(plan, policy)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "prospective": report["prospective_policy"]}


def simulate(history: Path, before: SovereignPolicy, after: SovereignPolicy) -> dict[str, Any]:
    if not history.is_dir():
        raise ValueError("--history must be a directory containing JSON plans")
    rows = []
    counts: Counter[str] = Counter(dict.fromkeys(
        ("grandfathered", "newly_failing", "newly_passing", "unchanged_pass", "unchanged_fail"), 0
    ))
    for path in sorted(history.rglob("*.json")):
        if not path.resolve().is_relative_to(history.resolve()):
            raise ValueError(f"Plan outside history: {path}")
        try:
            plan = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
        if not isinstance(plan, dict) or not parse_iso_date(plan.get("created_date")) or not plan.get("service"):
            raise ValueError(f"{path}: expected a dated service plan")
        old, new = _evaluate(plan, before), _evaluate(plan, after)
        if new["ok"] != old["ok"]:
            result = "newly_passing" if new["ok"] else "newly_failing"
        elif not new["ok"]:
            result = "unchanged_fail"
        else:
            result = "unchanged_pass" if new["prospective"] else "grandfathered"
        counts[result] += 1
        rows.append({"path": str(path.relative_to(history)), "result": result, "base": old, "candidate": new})
    if not rows:
        raise ValueError("No JSON plans found in --history")
    return {"counts": counts, "plans": rows}


def run(args: argparse.Namespace) -> int:
    path = args.policy.resolve()
    revision = _git(path.parent, "rev-parse", "--verify", "--end-of-options", args.base + "^{commit}").strip()
    baseline = json.loads(_git(path.parent, "show", f"{revision}:./{path.name}"))
    candidate = json.loads(path.read_text(encoding="utf-8"))
    before = SovereignPolicy.from_dict(baseline)
    after = SovereignPolicy.from_dict(candidate)
    if not all(parse_iso_date(p.prospective_plan_cutoff) for p in (before, after)):
        raise ValueError("Invalid prospective plan cutoff")
    changes = {
        key: {"base": baseline.get(key), "candidate": candidate.get(key)}
        for key in sorted(baseline.keys() | candidate.keys())
        if key not in baseline or key not in candidate or baseline[key] != candidate[key]
    }
    output: dict[str, Any] = {"revision": revision, "changes": changes}
    if args.operation == "simulate":
        output.update(simulate(args.history, before, after))
    print(json.dumps(output, indent=2))
    return 0
