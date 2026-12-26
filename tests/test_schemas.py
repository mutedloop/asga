"""Exercise v1 editor contracts and consumer packs without runtime dependencies."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from asga.budget import STAGES, init_campaign, record_stage_outcome
from asga.policy import SovereignPolicy, check_governance_conformance
from asga.preflight import validate_change_preflight
from asga.release_gate import validate_release_manifest
from asga.skill_lock import generate_skill_lock, verify_skill_lock

try:
    from jsonschema import Draft202012Validator
except ModuleNotFoundError as exc:
    if exc.name != "jsonschema":
        raise
    Draft202012Validator = None


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
PACKS = EXAMPLES / "packs"
SCHEMAS = ROOT / "schemas/v1"
DOMAINS = ("service-release", "db-migration")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


class ConsumerTests(unittest.TestCase):
    def setUp(self):
        project = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(project.cleanup)
        self.project = Path(project.name)

    def test_release_packs(self):
        for domain, rejected in zip(DOMAINS, ("canary_traffic_pct", "migration.lock_timeout_ms")):
            with self.subTest(domain=domain):
                root = shutil.copytree(PACKS / domain, self.project / domain)
                policy = SovereignPolicy.from_json(root / "asga.policy.json")
                self.assertEqual(check_governance_conformance(root, policy), [])
                validate_change_preflight(load(root / "plan.pass.json"), policy)
                with self.assertRaisesRegex(ValueError, rejected):
                    validate_change_preflight(load(root / "plan.fail.json"), policy)

                # Replay the full reference lineage with the consumer's policy, not ASGA's.
                release = shutil.copytree(EXAMPLES / domain, root / "sample")
                manifest = release / "releases.json"
                self.assertEqual(validate_release_manifest(manifest, policy), [])
                benchmark = next((release / "receipts").glob("*.benchmark.json"))
                data = load(benchmark)
                metric = "p95_latency_ms" if domain == "service-release" else "query_p95_ms"
                data["candidate"][metric] = 1000
                benchmark.write_text(json.dumps(data), encoding="utf-8")
                errors = validate_release_manifest(manifest, policy)
                self.assertTrue(any(metric in error for error in errors), errors)

    def test_loop_pack(self):
        root = shutil.copytree(PACKS / "bounded-refactor-loop", self.project / "loop")
        state = root / "campaign-state.json"
        for config, valid in (("campaign.fail.json", False), ("campaign.json", True)):
            result = subprocess.run(
                [sys.executable, "-S", "start.py", config, state.name],
                cwd=root, env={**os.environ, "PYTHONPATH": str(ROOT)},
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0 if valid else 2, result.stderr)
            self.assertEqual(state.exists(), valid)
        for _ in range(2):
            record_stage_outcome(state, branch="notifications", stage="plan", outcome="fail", detail="missing spec")
        for stage in STAGES:
            record_stage_outcome(
                state, branch="billing", stage=stage, outcome="pass", detail="ok", converged=stage == "writeback"
            )
        branches = load(state)["branches"]
        self.assertEqual(branches["notifications"]["stage"], "blocked")
        self.assertEqual(branches["billing"]["stage"], "awaiting_human_approval")


@unittest.skipUnless(Draft202012Validator, "Install jsonschema>=4.18,<5 for editor contract tests")
class SchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.validators = {}
        for path in SCHEMAS.glob("*.schema.json"):
            schema = load(path)
            Draft202012Validator.check_schema(schema)
            cls.validators[path.name.removesuffix(".schema.json")] = Draft202012Validator(
                schema, format_checker=Draft202012Validator.FORMAT_CHECKER
            )

    def setUp(self):
        project = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(project.cleanup)
        self.project = Path(project.name)

    def test_examples_and_packs(self):
        self.validators["policy"].validate(load(ROOT / "asga.policy.json"))
        self.validators["skill-lock"].validate(load(ROOT / "skills-lock.asga.json"))
        for domain in DOMAINS:
            with self.subTest(domain=domain):
                root = EXAMPLES / domain
                pack = PACKS / domain
                for path in (root, pack):
                    if (path / "asga.policy.json").exists():
                        self.validators["policy"].validate(load(path / "asga.policy.json"))
                for plan in [*(root / "changes").glob("*.json"), *pack.glob("plan.*.json")]:
                    self.validators["plan"].validate(load(plan))
                self.validators["manifest"].validate(load(root / "releases.json"))
                for suffix, kind in (("benchmark", "benchmark"), ("assurance", "assurance-receipt"),
                                     ("release", "release-receipt")):
                    for receipt in (root / "receipts").glob(f"*.{suffix}.json"):
                        self.validators[kind].validate(load(receipt))

    def test_release_artifacts_rejected_by_both_layers(self):
        policy = SovereignPolicy.from_json(PACKS / "service-release/asga.policy.json")
        root = shutil.copytree(EXAMPLES / "service-release", self.project / "release")
        manifest = root / "releases.json"
        self.assertEqual(validate_release_manifest(manifest, policy), [])
        entry = load(manifest)["services"][-1]
        receipt = load(root / entry["release_receipt"])
        for kind, path, invalid, error in (
            ("plan", entry["change_plan"], {"canary_traffic_pct": True}, "canary_traffic_pct"),
            ("benchmark", receipt["benchmark_report"], {"candidate": []}, "baseline_control"),
            ("assurance-receipt", receipt["assurance_receipt"], {"advisory_only": False}, "advisory_only"),
            ("release-receipt", entry["release_receipt"], {"human_authorization": " "}, "human_authorization"),
            ("manifest", manifest.name, {"services": []}, "services"),
        ):
            with self.subTest(kind=kind):
                target = root / path
                original = target.read_bytes()
                data = load(target) | invalid
                self.assertFalse(self.validators[kind].is_valid(data))
                try:
                    target.write_text(json.dumps(data), encoding="utf-8")
                    errors = validate_release_manifest(manifest, policy)
                    self.assertTrue(any(error in issue for issue in errors), errors)
                finally:
                    target.write_bytes(original)

    def test_policy_and_lock(self):
        root = self.project
        policy = root / "asga.policy.json"
        valid = load(PACKS / "service-release/asga.policy.json")
        invalid = valid | {"max_canary_traffic_pct": 101}
        policy.write_text(json.dumps(invalid), encoding="utf-8")
        self.assertFalse(self.validators["policy"].is_valid(invalid))
        self.assertTrue(check_governance_conformance(root, SovereignPolicy.from_json(policy)))

        skill = root / "skills/demo"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("# Demo\n", encoding="utf-8")
        lock = root / "skills-lock.asga.json"
        data = generate_skill_lock(root)
        for valid in (True, False):
            if not valid:
                data["skills"]["skills/demo"]["tree_sha256"] = "not-a-digest"
            lock.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(self.validators["skill-lock"].is_valid(data), valid)
            self.assertEqual(not verify_skill_lock(root, lock), valid)

    def test_campaign_budget(self):
        pack = PACKS / "bounded-refactor-loop"
        state = self.project / "campaign-state.json"
        init_campaign(state, **load(pack / "campaign.json"))
        ledger = load(state)
        self.validators["campaign-state"].validate(ledger)
        bad = load(pack / "campaign.fail.json")
        ledger["budget"]["max_iterations"] = bad["max_iterations"]
        self.assertFalse(self.validators["campaign-state"].is_valid(ledger))
        with self.assertRaisesRegex(ValueError, "max_iterations"):
            init_campaign(self.project / "invalid.json", **bad)
