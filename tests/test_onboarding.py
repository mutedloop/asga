"""Consumer contract tests, also runnable against an installed wheel outside the checkout."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
from uuid import uuid4

from asga.cli import main
from asga.hooks import TEMPLATES


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / f".consumer-{uuid4().hex}"
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root)
        env = patch.dict(os.environ, ASGA_AUDIT_LOG="")
        env.start()
        self.addCleanup(env.stop)

    def cli(self, *args, stdin="", code=0):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err), patch("sys.stdin", StringIO(stdin)):
            result = main([*args, "--repo-root", str(self.root)])
        self.assertEqual(result, code, (args, out.getvalue(), err.getvalue()))
        return out.getvalue(), err.getvalue()

    def test_clean_consumer_profiles(self):
        for profile in ("minimal", "standard", "regulated"):
            with self.subTest(profile=profile):
                self.cli("init", "--profile", profile, "--dry-run")
                self.assertEqual(list(self.root.iterdir()), [])
                self.cli("init", "--profile", profile, "--yes")
                self.cli("check-governance")
                policy = json.loads((self.root / "asga.policy.json").read_text())
                self.assertEqual(bool(policy["protected_paths"]), profile != "minimal")
                self.assertEqual((self.root / "GEMINI.md").exists(), profile == "regulated")
                shutil.rmtree(self.root)
                self.root.mkdir()

    def test_detection_preview_and_preservation(self):
        custom = (".claude/skills/example/SKILL.md", ".github/workflows/build.yml", "CLAUDE.md")
        for name in custom:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("custom")
        preview, _ = self.cli("init")
        self.assertIn("claude", preview)
        self.assertIn("example/SKILL.md", preview)
        self.assertIn("build.yml", preview)
        self.assertFalse((self.root / "asga.policy.json").exists())
        self.cli("init", "--yes")
        policy = self.root / "asga.policy.json"
        self.assertIn("CLAUDE.md", json.loads(policy.read_text())["governed_docs"])
        policy.write_text("{}")
        self.cli("init", "--yes")
        self.assertEqual(policy.read_text(), "{}")
        for name in custom:
            self.assertEqual((self.root / name).read_text(), "custom")

    def test_install_and_diagnose_without_overwriting_custom_settings(self):
        self.cli("init", "--yes")
        self.cli("hooks", "install", "--dry-run")
        settings = self.root / ".claude/settings.json"
        self.assertFalse(settings.exists())
        self.cli("hooks", "install")
        self.cli("hooks", "doctor")
        settings.write_text('{"hooks": {}}')
        self.cli("hooks", "install")
        self.assertEqual(settings.read_text(), '{"hooks": {}}')
        self.cli("hooks", "doctor", "--harness", "claude", code=1)
        self.cli("hooks", "doctor", "--harness", "copilot")

    def test_symlinked_parent_cannot_redirect_installs(self):
        folder = self.root / "other"
        folder.mkdir()
        (self.root / ".github").symlink_to(folder, target_is_directory=True)
        self.cli("hooks", "install", code=2)
        self.assertEqual(list(folder.iterdir()), [])

    def test_fixture_native_decisions_match_pre_commit(self):
        self.cli("init", "--yes")
        self.cli("hooks", "test")
        fixtures = json.loads((TEMPLATES / "hook-fixtures.json").read_text())
        for harness in ("claude", "copilot"):
            for case in fixtures[harness]:
                with self.subTest(harness=harness, case=case):
                    request = case["request"]
                    blocked = case["expected"] != "allow"
                    out, err = self.cli("hooks", "run", "--harness", harness,
                                        stdin=json.dumps(request),
                                        code=2 if blocked and harness == "claude" else 0)
                    if harness == "claude":
                        self.assertEqual(bool(err), blocked)
                        self.assertEqual(out, "")
                        path = request["tool_input"]["file_path"]
                    else:
                        response = json.loads(out)
                        self.assertEqual(response.get("permissionDecision"), "deny" if blocked else None)
                        path = json.loads(request["toolArgs"])["path"]
                    self.cli("hooks", "pre-commit", "notes.md", path, code=int(blocked))

    def test_bad_inputs_and_missing_policy_block_natively(self):
        cmd = ("hooks", "run", "--harness")
        payload = '{"toolName":"edit","toolArgs":{"path":"notes.md"}}'
        out, _ = self.cli(*cmd, "copilot", stdin=payload)
        self.assertEqual(json.loads(out)["permissionDecision"], "deny")
        self.cli("init", "--yes")
        self.cli(*cmd, "claude", stdin='{"tool_name":"Write","tool_input":{}}', code=2)
        out, _ = self.cli(*cmd, "copilot", stdin="not json")
        self.assertEqual(json.loads(out)["permissionDecision"], "deny")
        out, _ = self.cli(*cmd, "copilot", stdin=payload)
        self.assertEqual(json.loads(out), {})
        self.cli(*cmd, "claude", stdin=json.dumps({
            "tool_name": "NotebookEdit", "cwd": str(self.root / "deploy"),
            "tool_input": {"notebook_path": "prod.json"},
        }), code=2)

    def test_audit_uses_guard_decision_and_native_harness(self):
        self.cli("init", "--yes")
        log = self.root / "events.jsonl"
        with patch.dict(os.environ, ASGA_AUDIT_LOG=str(log), ASGA_RUN_ID="hooks"):
            self.cli("hooks", "run", "--harness", "claude",
                     stdin='{"tool_name":"Write","tool_input":{"file_path":"releases.json"}}', code=2)
            self.cli("hooks", "run", "--harness", "copilot",
                     stdin='{"toolName":"create","toolArgs":{"path":"notes.md"}}')
        events = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertEqual([(e["command"], e["decision"], e["harness"]) for e in events],
                         [("guard-path", "deny", "claude"), ("guard-path", "allow", "copilot")])
