"""Regression checks for opt-in reporting and read-only policy simulation."""

from contextlib import redirect_stdout
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from asga.cli import main
from asga.policy import SovereignPolicy
from asga.simulation import simulate


ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "examples/service-release/changes/plan-2026-03-10-checkout-v240.json"


class ReportingTests(unittest.TestCase):
    def invoke(self, expected, *args):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(list(args)), expected)
        return json.loads(output.getvalue())

    def test_diagnostics_sarif_and_json_parity(self):
        with TemporaryDirectory() as tmp:
            plan = Path(tmp) / "bad plan.json"
            plan.write_text("{}")
            args = ["preflight", "--plan", str(plan)]
            report = self.invoke(1, *args, "--json")
            item = report["diagnostics"][0]
            self.assertEqual(item["code"], "ASGA-P001")
            self.assertEqual(item["message"], report["error"])
            self.assertEqual(self.invoke(0, "explain", item["code"])["remediation"], item["remediation"])
            run = self.invoke(1, *args, "--format", "sarif")["runs"][0]
            finding = run["results"][0]
            self.assertEqual(finding["ruleId"], item["code"])
            self.assertEqual(finding["level"], "error")
            self.assertTrue(finding["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
                            .endswith("bad%20plan.json"))
            self.assertEqual(self.invoke(0, "preflight", "--plan", str(PLAN),
                                         "--format", "sarif")["runs"][0]["results"], [])
            plan.write_text("{")
            result = self.invoke(2, "check-release", "--manifest", str(plan), "--format", "sarif")
            self.assertEqual(result["runs"][0]["results"][0]["ruleId"], "ASGA-R001")

    def test_audit_excludes_free_text_and_groups_run_decisions(self):
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "audit.jsonl"
            policy = Path(tmp) / "asga.policy.json"
            policy.write_text('{"protected_paths":["private/*"]}')
            with patch.dict(os.environ, ASGA_AUDIT_LOG=str(log), ASGA_RUN_ID="test-run"):
                self.invoke(1, "guard-path", "--repo-root", tmp, "--file", "private/confidential", "--json")
                self.invoke(0, "guard-path", "--repo-root", tmp, "--file", "notes", "--json")
                self.invoke(0, "budget", "init", "--state", str(Path(tmp) / "state"), "--name", "temp",
                            "--branch", "a")
                self.invoke(0, "budget", "record", "--state", str(Path(tmp) / "state"), "--branch", "a",
                            "--stage", "plan", "--outcome", "fail", "--detail", "confidential")
                summary = self.invoke(0, "audit", "summary", "--run", "test-run")
            self.assertEqual(summary["decisions"], {"allow": 1, "deny": 1, "retry": 1})
            self.assertNotIn("confidential", log.read_text())
            events = [json.loads(line) for line in log.read_text().splitlines()]
            self.assertEqual(len(events), 3)
            self.assertEqual(len(events[0]["policy_sha256"]), 64)

    def test_simulation_uses_real_git_base_without_writing_history(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            history = root / "plans"
            history.mkdir()
            policy = root / "policy.json"
            policy.write_text('{"max_canary_traffic_pct": 5}')
            for command in (["init", "-q"], ["add", "policy.json"],
                            ["-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
                             "commit", "--no-gpg-sign", "-qm", "baseline"]):
                subprocess.run(["git", *command], cwd=root, check=True)
            policy.write_text('{"max_canary_traffic_pct": 4}')
            plan = json.loads(PLAN.read_bytes())
            for day in ("2025-12-31", "2026-01-01"):
                (history / f"{day}.json").write_text(json.dumps(dict(plan, created_date=day)))
            snapshot = {p: p.read_bytes() for p in history.iterdir()}
            report = self.invoke(0, "policy", "simulate", "--policy", str(policy), "--history", str(history))
            self.assertEqual(report["changes"]["max_canary_traffic_pct"], {"base": 5, "candidate": 4})
            self.assertEqual(report["counts"]["grandfathered"], 1)
            self.assertEqual(report["counts"]["newly_failing"], 1)
            self.assertEqual(snapshot, {p: p.read_bytes() for p in history.iterdir()})
            (history / "invalid.json").write_text("[]")
            base = SovereignPolicy()
            with self.assertRaisesRegex(ValueError, "invalid.json"):
                simulate(history, base, replace(base, max_canary_traffic_pct=4))
