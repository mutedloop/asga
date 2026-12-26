"""Offline fixtures: no production calls, real credentials or approval writes."""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

from asga.policy import SovereignPolicy, sha256_bytes, sha256_file
from asga.release_gate import validate_release_manifest


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(f".evidence-{uuid4().hex}").resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        shutil.copytree(Path(__file__).resolve().parents[1] / "examples/service-release", self.root)
        self.manifest = self.root / "releases.json"
        self.data = json.loads(self.manifest.read_bytes())
        self.entry = self.data["services"][1]
        self.entry.update(approval_evidence="approval.json", sigstore_bundle="bundle.json")
        self.manifest.write_text(json.dumps(self.data))
        self.approval = self.root / "approval.json"
        self.bundle = self.root / "bundle.json"
        self.policy_path = self.root / "policy.json"
        self.rules = {
            "repository": "example/repo",
            "workflow": "example/repo/.github/workflows/release.yml@refs/heads/main",
            "environment": "production",
            "approval": {"cutoff": "2.4.0", "reviewer_ids": ["42"], "max_age_seconds": 3600},
        }
        env = patch.dict(os.environ, {
            "GITHUB_REPOSITORY": self.rules["repository"],
            "GITHUB_WORKFLOW_REF": self.rules["workflow"],
            "GITHUB_SHA": "a" * 40, "GITHUB_RUN_ID": "501", "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_ACTOR_ID": "12",
            "ASGA_COSIGN": sys.executable, "ASGA_TRUSTED_ROOT": str(self.policy_path),
            "ASGA_APPROVAL_SHA256": "",
        })
        env.start()
        self.addCleanup(env.stop)

    def gate(self):
        policy = SovereignPolicy.from_dict({"release_evidence": self.rules})
        return validate_release_manifest(self.manifest, policy)

    def emit(self):
        self.policy_path.write_text(json.dumps({"release_evidence": self.rules}))
        return subprocess.check_output([
            sys.executable, "-m", "asga.evidence", "--manifest", str(self.manifest),
            "--policy", str(self.policy_path), "--service", self.entry["service"],
        ])

    def export(self, statement, **updates):
        review = {
            "service": self.entry["service"], "version": "2.4.0",
            "repository": self.rules["repository"], "workflow": self.rules["workflow"],
            "environment": "production", "commit": "a" * 40, "actor_id": "12",
            "triggering_actor_id": "13", "author_id": "14", "run_id": "501", "run_attempt": "1",
            "state": "approved", "reviewer_type": "User", "reviewer_id": "42",
            "approved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "candidate_sha256": sha256_file(self.root / self.entry["deploy_config"]),
            "statement_sha256": sha256_bytes(statement), **updates,
        }
        self.approval.write_text(json.dumps({"reviews": [review]}))
        os.environ["ASGA_APPROVAL_SHA256"] = sha256_file(self.approval)

    def test_protected_export_required_and_bound(self):
        self.assertTrue(self.gate())
        statement = self.emit()
        self.export(statement)
        self.assertEqual(self.gate(), [])
        self.approval.write_bytes(self.approval.read_bytes() + b" ")
        self.assertIn("trusted approval digest", str(self.gate()))
        del os.environ["ASGA_APPROVAL_SHA256"]
        self.assertTrue(self.gate())
        self.export(statement)
        del os.environ["GITHUB_SHA"]
        self.assertIn("GITHUB_SHA", str(self.gate()))

    def test_mismatches_stale_and_separation_of_duties(self):
        statement = self.emit()
        for field, wrong in {
            "candidate_sha256": "0" * 64, "reviewer_id": "61", "reviewer_type": "Bot",
            "environment": "stage", "commit": "b" * 40, "workflow": "untrusted",
            "run_attempt": "2", "repository": "another/repo", "state": "rejected",
            "author_id": "42", "triggering_actor_id": "42", "actor_id": "42",
        }.items():
            with self.subTest(field=field):
                self.export(statement, **{field: wrong})
                self.assertTrue(self.gate())
        for days in (-1, 1):
            when = datetime.now(timezone.utc) + timedelta(days=days)
            self.export(statement, approved_at=when.strftime("%Y-%m-%dT%H:%M:%SZ"))
            self.assertIn("stale or future", str(self.gate()))
        os.environ["GITHUB_ACTOR_ID"] = "42"
        self.export(self.emit(), actor_id="42")
        self.assertIn("independent reviewer", str(self.gate()))

    def test_statement_mapping_and_tamper_detection(self):
        statement = self.emit()
        doc = json.loads(statement)
        self.assertEqual(doc["subject"][0]["digest"]["sha256"],
                         sha256_file(self.root / self.entry["deploy_config"]))
        deps = doc["predicate"]["buildDefinition"]["resolvedDependencies"]
        self.assertEqual({d["name"] for d in deps}, {"policy", "plan", "report", "receipt"})
        self.export(statement)
        for field in ("release_receipt", "change_plan"):
            path = self.root / self.entry[field]
            raw = path.read_bytes()
            path.write_bytes(raw + b" ")
            self.assertIn("statement_sha256", str(self.gate()))
            path.write_bytes(raw)
        self.rules["approval"]["max_age_seconds"] += 1
        self.assertIn("statement_sha256", str(self.gate()))

    def test_offline_cosign_boundary_and_independent_approval(self):
        self.rules["sigstore"] = {
            "cutoff": "2.4.0", "issuer": "https://token.actions.githubusercontent.com",
            "identity": "https://github.com/" + self.rules["workflow"],
        }
        statement = self.emit()
        self.export(statement)
        self.assertTrue(self.gate())
        self.bundle.write_bytes(b"trusted fixture")

        def verifier(args, **kwargs):
            self.assertEqual(args, [
                sys.executable, "verify-blob", "--offline", "--trusted-root", str(self.policy_path),
                "--certificate-identity", self.rules["sigstore"]["identity"],
                "--certificate-oidc-issuer", self.rules["sigstore"]["issuer"],
                "--bundle", str(self.bundle), "-",
            ])
            self.assertTrue(kwargs["check"])
            if kwargs["input"] != statement or self.bundle.read_bytes() != b"trusted fixture":
                raise subprocess.CalledProcessError(1, args)

        with patch("asga.evidence.subprocess.run", side_effect=verifier) as run:
            self.assertEqual(self.gate(), [])
            run.assert_called_once()
            self.bundle.write_bytes(b"untrusted fixture")
            self.assertIn("Sigstore verification failed", str(self.gate()))
            self.bundle.write_bytes(b"trusted fixture")
            self.approval.unlink()
            self.assertTrue(self.gate())
            self.export(statement)
            del os.environ["ASGA_COSIGN"]
            self.assertIn("unavailable", str(self.gate()))

    def test_cutoff_preserves_historical_receipts_and_invalid_rules_fail(self):
        receipt = self.root / self.entry["release_receipt"]
        before = receipt.read_bytes()
        self.rules["approval"]["cutoff"] = "2.5.0"
        self.rules["sigstore"] = {"cutoff": "2.5.1", "issuer": "issuer", "identity": "id"}
        self.assertEqual(self.gate(), [])
        self.assertEqual(before, receipt.read_bytes())
        for key, value in (("cutoff", "2.3.0"), ("cutoff", "bad"), ("reviewer_ids", []),
                           ("max_age_seconds", True)):
            with patch.dict(self.rules["approval"], {key: value}), self.assertRaises(ValueError):
                self.gate()
        for raw in ([], {"release_evidence": None}, {"release_evidence": {}}):
            with self.assertRaises(ValueError):
                SovereignPolicy.from_dict(raw)
