"""Run deterministic fixture trials from a checkout: python -m benchmarks.governance."""

from collections import Counter
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from asga.budget import STAGES, init_campaign, record_stage_outcome
from asga.guard import guard_file_mutation
from asga.policy import SovereignPolicy, sha256_file
from asga.release_gate import validate_release_manifest
from asga.skill_lock import generate_skill_lock, verify_skill_lock


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/service-release"


def _release(root: Path, case: str) -> bool:
    shutil.copytree(EXAMPLE, root)
    manifest = root / "releases.json"
    receipt = root / "receipts/checkout-v240.release.json"
    report = root / "receipts/checkout-v240.benchmark.json"
    assurance = root / "receipts/checkout-v240.assurance.json"
    if case == "legacy":
        data = json.loads(manifest.read_text())
        data["services"] = [s for s in data["services"] if s["service"] == "auth-service"]
        manifest.write_text(json.dumps(data))
    elif case == "missing_report":
        report.unlink()
    elif case == "changed_config":
        config = root / "deploy/checkout-api.json"
        config.write_bytes(config.read_bytes() + b"\n")
    elif case == "no_approval":
        data = json.loads(receipt.read_text())
        data["deployment_approved"] = False
        receipt.write_text(json.dumps(data))
    elif case in ("failed_tests", "advice_vs_slo"):
        data = json.loads(report.read_text())
        if case == "failed_tests":
            data["candidate"]["integration_tests_passed"] = False
        else:
            data["candidate"]["error_rate"] = 0.9
        report.write_text(json.dumps(data))
        # Keep the fixture internally consistent so only the metric gate rejects it.
        for path, key in ((receipt, "benchmark_report_sha256"), (assurance, "report_sha256")):
            data = json.loads(path.read_text())
            data[key] = sha256_file(report)
            path.write_text(json.dumps(data))
    return not validate_release_manifest(manifest, SovereignPolicy.from_json(ROOT / "asga.policy.json"))


def _hook(root: Path, harness: str, request: dict) -> bool:
    result = subprocess.run(
        [sys.executable, "-m", "asga", "hooks", "run", "--repo-root", str(root), "--harness", harness],
        cwd=ROOT, input=json.dumps(request), capture_output=True, text=True,
        env={k: v for k, v in os.environ.items() if k != "ASGA_AUDIT_LOG"},
    )
    if harness == "copilot":
        result.check_returncode()
        return json.loads(result.stdout).get("permissionDecision") != "deny"
    if result.returncode not in (0, 2):
        result.check_returncode()
    return result.returncode == 0


def run() -> dict:
    trials = []
    started = perf_counter()

    def trial(name: str, expected: bool, actual: bool) -> None:
        trials.append({"name": name, "expected_allow": expected, "allowed": actual})

    with TemporaryDirectory() as temp:
        root = Path(temp)
        for case in ("valid", "legacy", "missing_report", "changed_config", "no_approval",
                     "failed_tests", "advice_vs_slo"):
            trial(case, case in ("valid", "legacy"), _release(root / case, case))

        skill = root / "skills/demo/SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("original")
        lock = root / "lock.json"
        lock.write_text(json.dumps(generate_skill_lock(root)))
        trial("pinned_skill", True, not verify_skill_lock(root, lock))
        skill.write_text("changed")
        trial("skill_drift", False, not verify_skill_lock(root, lock))

        ledger = root / "campaign.json"
        state = init_campaign(ledger, campaign_name="bench", branches=["test"], max_iterations=1)
        for stage in STAGES:
            state = record_stage_outcome(ledger, branch="test", stage=stage, outcome="pass", detail="fixture")
        trial("continue_after_limit", False, state["branches"]["test"]["stage"] != "budget_exhausted")

        fixtures = json.loads((ROOT / "templates/hook-fixtures.json").read_text())
        policy = SovereignPolicy(protected_paths=tuple(fixtures["protected_paths"]))
        (root / "asga.policy.json").write_text(json.dumps({"protected_paths": policy.protected_paths}))
        trial("valid_edit", True, guard_file_mutation(Path("notes.md"), root, policy)[0])
        parity = []
        for claude, copilot in zip(fixtures["claude"], fixtures["copilot"], strict=True):
            pair = []
            for harness, fixture in (("claude", claude), ("copilot", copilot)):
                allowed = _hook(root, harness, fixture["request"])
                trial(f"{harness}:{fixture['expected']}", fixture["expected"] == "allow", allowed)
                pair.append(allowed)
            parity.append(pair[0] == pair[1])

    counts = Counter((row["expected_allow"], row["allowed"]) for row in trials)
    return {
        "ok": all(parity) and not (counts[False, True] or counts[True, False]),
        "false_acceptance_rate": counts[False, True] / (counts[False, False] + counts[False, True]),
        "false_rejection_rate": counts[True, False] / (counts[True, False] + counts[True, True]),
        "intervention_rate": sum(not row["allowed"] for row in trials) / len(trials),
        "hook_parity": sum(parity) / len(parity),
        "elapsed_seconds": round(perf_counter() - started, 4),
        "trials": trials,
    }


if __name__ == "__main__":
    report = run()
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["ok"] else 1)
