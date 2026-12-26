"""End-to-end unit and tamper-detection tests for all 4 ASGA governance layers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from asga.budget import campaign_summary, init_campaign, pause_campaign, record_stage_outcome, resume_campaign
from asga.cli import main as cli_main
from asga.guard import guard_file_mutation
from asga.minter import mint_release_receipt
from asga.policy import SovereignPolicy, check_governance_conformance, sha256_file
from asga.preflight import validate_change_preflight
from asga.receipts import check_writeback, verify_assurance_receipt
from asga.release_gate import validate_release_manifest, verify_benchmark_report
from asga.skill_lock import generate_skill_lock, verify_skill_lock
from asga.status import collect_governance_status, render_status_markdown


class AsgaGovernanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.policy = SovereignPolicy.from_json(REPO_ROOT / "asga.policy.json")
        cls.example_dir = REPO_ROOT / "examples" / "service-release"

    def test_layer1_self_hosted_repository_conformance_passes(self) -> None:
        self.assertEqual([], check_governance_conformance(REPO_ROOT, self.policy))

    def test_layer1_detects_broken_links_unbalanced_fences_and_token_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            doc = root / "AGENTS.md"
            doc.write_text(
                "# Pointer\n\nSee [missing](./nope.md).\n\n```bash\necho unclosed\n",
                encoding="utf-8",
            )
            policy = SovereignPolicy(
                governed_docs=("AGENTS.md",),
                required_doc_tokens={"AGENTS.md": ("asga.policy.json",)},
            )
            issues = check_governance_conformance(root, policy)
            self.assertTrue(any("unbalanced fenced code block" in item for item in issues), issues)
            self.assertTrue(any("broken relative link" in item for item in issues), issues)
            self.assertTrue(any("asga.policy.json" in item for item in issues), issues)

    def test_layer2_preflight_grandfathers_history_and_enforces_prospective_rules(self) -> None:
        legacy = json.loads(
            (self.example_dir / "changes/plan-2025-11-15-legacy.json").read_text(encoding="utf-8")
        )
        legacy_report = validate_change_preflight(legacy, self.policy)
        self.assertFalse(legacy_report["prospective_policy"])
        self.assertEqual(legacy_report["canary_traffic_pct"], 25)

        # Same 25% canary dated on or after 2026-01-01 fails closed.
        prospective_wide = dict(legacy, created_date="2026-03-10")
        with self.assertRaisesRegex(ValueError, "caps initial canary_traffic_pct at 10%"):
            validate_change_preflight(prospective_wide, self.policy)

        # Explicit human override authorizes emergency canary / soak exception auditable in Git.
        authorized = dict(
            prospective_wide,
            canary_override_authorization="Approved by VP Eng: isolated tenant migration",
            soak_override_authorization="Approved by VP Eng: hotfix",
        )
        self.assertTrue(validate_change_preflight(authorized, self.policy)["prospective_policy"])

        # Disallowed region fails regardless of date.
        bad_region = dict(legacy, regions=["ap-south-99"])
        with self.assertRaisesRegex(ValueError, "outside allowed_regions"):
            validate_change_preflight(bad_region, self.policy)

    def test_layer3_receipt_verification_and_dual_waiver(self) -> None:
        plan = json.loads(
            (self.example_dir / "changes/plan-2026-03-10-checkout-v240.json").read_text(encoding="utf-8")
        )
        report_path = self.example_dir / "receipts/checkout-v240.benchmark.json"
        receipt_path = self.example_dir / "receipts/checkout-v240.assurance.json"
        changelog_path = self.example_dir / "CHANGELOG.md"
        note_path = self.example_dir / "RUN_NOTES.md"

        self.assertIsNone(
            verify_assurance_receipt(receipt_path, self.policy, expected_report_path=report_path)
        )
        checks, errors = check_writeback(
            plan=plan,
            plan_id=plan["plan_id"],
            changelog_path=changelog_path,
            run_note_path=note_path,
            receipt_path=receipt_path,
            report_path=report_path,
            policy=self.policy,
        )
        self.assertEqual([], errors)
        self.assertTrue(all(checks.values()))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp).resolve()
            bad_receipt = tmp_dir / "bad.assurance.json"
            payload = json.loads(receipt_path.read_text(encoding="utf-8"))

            # External models cannot claim acceptance authority (advisory_only must be True).
            bad_receipt.write_text(json.dumps(payload | {"advisory_only": False}), encoding="utf-8")
            self.assertIn("advisory_only=true", verify_assurance_receipt(bad_receipt, self.policy) or "")

            # Tampered report hash fails.
            bad_receipt.write_text(json.dumps(payload | {"report_sha256": "0" * 64}), encoding="utf-8")
            self.assertIn(
                "does not match",
                verify_assurance_receipt(bad_receipt, self.policy, expected_report_path=report_path) or "",
            )

            # Dual-recorded ASSURANCE_WAIVER passes when review API is waived in writing; single-sided fails.
            waived_note = tmp_dir / "RUN_NOTES.md"
            waived_note.write_text(
                note_path.read_text(encoding="utf-8")
                + "\n- ASSURANCE_WAIVER: Review endpoint maintenance; approved by On-Call Lead.\n",
                encoding="utf-8",
            )
            _, single_side_errors = check_writeback(
                plan=plan,
                plan_id=plan["plan_id"],
                changelog_path=changelog_path,
                run_note_path=waived_note,
                receipt_path=None,
                report_path=report_path,
                policy=self.policy,
            )
            self.assertTrue(single_side_errors)

            _, dual_waiver_errors = check_writeback(
                plan=plan | {"assurance_waiver": "Approved by On-Call Lead"},
                plan_id=plan["plan_id"],
                changelog_path=changelog_path,
                run_note_path=waived_note,
                receipt_path=None,
                report_path=report_path,
                policy=self.policy,
            )
            self.assertEqual([], dual_waiver_errors)

    def test_layer4_release_manifest_verifies_lineage_and_detects_tampering(self) -> None:
        manifest_path = self.example_dir / "releases.json"
        self.assertEqual([], validate_release_manifest(manifest_path, self.policy))

        with tempfile.TemporaryDirectory() as tmp:
            sandbox = Path(tmp).resolve() / "service-release"
            shutil.copytree(self.example_dir, sandbox)

            # 1. Modifying deploy/checkout-api.json after human sign-off breaks SHA-256 lineage.
            cfg = sandbox / "deploy/checkout-api.json"
            cfg.write_text(cfg.read_text(encoding="utf-8").replace('"replicas": 6', '"replicas": 12'), encoding="utf-8")
            tamper_issues = validate_release_manifest(sandbox / "releases.json", self.policy)
            self.assertTrue(any("deploy_config SHA-256 mismatch" in i for i in tamper_issues), tamper_issues)

            # Restore deploy config, then remove release_receipt from prospective v2.4.0 entry.
            shutil.copy2(self.example_dir / "deploy/checkout-api.json", cfg)
            manifest_data = json.loads((sandbox / "releases.json").read_text(encoding="utf-8"))
            manifest_data["services"][1].pop("release_receipt")
            (sandbox / "releases.json").write_text(json.dumps(manifest_data), encoding="utf-8")
            missing_rcpt = validate_release_manifest(sandbox / "releases.json", self.policy)
            self.assertTrue(any("requires a 'release_receipt'" in i for i in missing_rcpt), missing_rcpt)

    def test_cli_entrypoints_and_skill_bootstrap_script(self) -> None:
        with mock.patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(0, cli_main(["check-governance", "--repo-root", str(REPO_ROOT), "--json"]))
            self.assertEqual(
                0,
                cli_main([
                    "check-release",
                    "--manifest", str(self.example_dir / "releases.json"),
                    "--policy", str(REPO_ROOT / "asga.policy.json"),
                    "--json",
                ]),
            )

        # Verify bundled skill bootstrapper scaffolds a valid ASGA project non-destructively.
        script_path = REPO_ROOT / "skills/asga/scripts/bootstrap_asga.py"
        spec = importlib.util.spec_from_file_location("_bootstrap_asga", script_path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        prev = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            spec.loader.exec_module(module)
        finally:
            sys.dont_write_bytecode = prev

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp).resolve()
            with mock.patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(0, module.main(["--target", str(target), "--dry-run"]))
            self.assertFalse((target / "asga.policy.json").exists())

            # Default (--harnesses all) scaffolds AGENTS, CLAUDE, GEMINI, Copilot, and Cursor pointers.
            with mock.patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(0, module.main(["--target", str(target)]))
            for expected_rel in (
                "AGENTS.md",
                "CLAUDE.md",
                "GEMINI.md",
                ".github/copilot-instructions.md",
                ".cursor/rules/asga.mdc",
            ):
                self.assertTrue((target / expected_rel).is_file(), expected_rel)
            boot_policy = SovereignPolicy.from_json(target / "asga.policy.json")
            self.assertEqual([], check_governance_conformance(target, boot_policy))

        # Selective harness subset (--harnesses claude,copilot) scaffolds only requested pointers.
        with tempfile.TemporaryDirectory() as tmp_sub:
            sub_target = Path(tmp_sub).resolve()
            with mock.patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(
                    0,
                    module.main(["--target", str(sub_target), "--harnesses", "claude,copilot"]),
                )
            self.assertTrue((sub_target / "AGENTS.md").is_file())
            self.assertTrue((sub_target / "CLAUDE.md").is_file())
            self.assertTrue((sub_target / ".github/copilot-instructions.md").is_file())
            self.assertFalse((sub_target / "GEMINI.md").exists())
            self.assertFalse((sub_target / ".cursor/rules/asga.mdc").exists())
            sub_policy = SovereignPolicy.from_json(sub_target / "asga.policy.json")
            self.assertEqual([], check_governance_conformance(sub_target, sub_policy))

    def test_claude_plugin_marketplace_manifest_points_to_valid_skill(self) -> None:
        manifest_path = REPO_ROOT / ".claude-plugin/marketplace.json"
        self.assertTrue(manifest_path.is_file())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual("asga-skills", manifest["name"])
        plugins = manifest["plugins"]
        self.assertEqual(1, len(plugins))
        for skill_rel in plugins[0]["skills"]:
            skill_md = (REPO_ROOT / skill_rel / "SKILL.md").resolve()
            self.assertTrue(skill_md.is_file(), f"missing SKILL.md at {skill_md}")

    def test_adversarial_type_coercion_nan_semver_and_path_traversal_fail_closed(self) -> None:
        base_plan = json.loads(
            (self.example_dir / "changes/plan-2026-03-10-checkout-v240.json").read_text(encoding="utf-8")
        )
        # 1. Omitted or invalid created_date cannot silently trigger legacy grandfathering.
        for bad_date in (None, "", "2026-02-30", "latest"):
            mutated = dict(base_plan)
            if bad_date is None:
                mutated.pop("created_date")
            else:
                mutated["created_date"] = bad_date
            with self.assertRaisesRegex(ValueError, "created_date"):
                validate_change_preflight(mutated, self.policy)

        # 2. NaN, Infinity, and booleans cannot bypass numeric SLO gates.
        for bad_num in (float("nan"), float("inf"), True, False, None, "100"):
            mutated = dict(base_plan, slo_gates={"max_p95_latency_ms": bad_num, "max_error_rate": 0.001})
            with self.assertRaisesRegex(ValueError, "max_p95_latency_ms"):
                validate_change_preflight(mutated, self.policy)
            mutated_err = dict(base_plan, slo_gates={"max_p95_latency_ms": 100.0, "max_error_rate": bad_num})
            with self.assertRaisesRegex(ValueError, "max_error_rate"):
                validate_change_preflight(mutated_err, self.policy)

        # 3. JSON null / non-string human_authorization, non-SemVer versions, and ../ path escapes fail closed.
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = Path(tmp).resolve() / "service-release"
            shutil.copytree(self.example_dir, sandbox)

            # Path traversal outside governed repo root fails check_governance_conformance.
            escape_policy = SovereignPolicy(governed_docs=("../outside.md",))
            gov_issues = check_governance_conformance(sandbox, escape_policy)
            self.assertTrue(any("escapes repository root" in i for i in gov_issues), gov_issues)

            # Non-SemVer version ("latest") fails closed instead of grandfathering.
            manifest_path = sandbox / "releases.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["services"][0]["version"] = "latest"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            semver_issues = validate_release_manifest(manifest_path, self.policy)
            self.assertTrue(any("must be valid MAJOR.MINOR.PATCH SemVer" in i for i in semver_issues), semver_issues)

            # Null human_authorization in JSON ("human_authorization": null) fails closed.
            shutil.copy2(self.example_dir / "releases.json", manifest_path)
            rcpt_path = sandbox / "receipts/checkout-v240.release.json"
            rcpt = json.loads(rcpt_path.read_text(encoding="utf-8"))
            rcpt["human_authorization"] = None
            rcpt_path.write_text(json.dumps(rcpt), encoding="utf-8")
            null_auth_issues = validate_release_manifest(manifest_path, self.policy)
            self.assertTrue(any("human_authorization" in i for i in null_auth_issues), null_auth_issues)

        # 4. ASSURANCE_WAIVER in an older RUN_NOTES section cannot waive a later plan_id.
        with tempfile.TemporaryDirectory() as tmp_wb:
            wb_dir = Path(tmp_wb).resolve()
            note = wb_dir / "RUN_NOTES.md"
            note.write_text(
                "## OLD-PLAN-1\n- ASSURANCE_WAIVER: approved for old run only.\n\n"
                "## CHK-2026-03-10-V240\n- Normal run with no waiver here.\n",
                encoding="utf-8",
            )
            _, cross_section_errors = check_writeback(
                plan=base_plan | {"assurance_waiver": "Attempted reuse"},
                plan_id="CHK-2026-03-10-V240",
                changelog_path=self.example_dir / "CHANGELOG.md",
                run_note_path=note,
                receipt_path=None,
                report_path=None,
                policy=self.policy,
            )
            self.assertTrue(cross_section_errors)

    def test_enhancement1_guard_path_and_claude_pretooluse_hook(self) -> None:
        # Unprotected paths pass immediately.
        ok, _ = guard_file_mutation(Path("README.md"), REPO_ROOT, self.policy)
        self.assertTrue(ok)

        # Protected paths fail without manifest/receipt, and exit 2 in --claude-hook mode.
        protected_rel = "examples/service-release/deploy/checkout-api.json"
        ok_blocked, msg = guard_file_mutation(Path(protected_rel), REPO_ROOT, self.policy)
        self.assertFalse(ok_blocked)
        self.assertIn("BLOCKED", msg)

        hook_payload = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": protected_rel}})
        with mock.patch("sys.stdin", io.StringIO(hook_payload)), mock.patch("sys.stderr", io.StringIO()):
            rc = cli_main([
                "guard-path",
                "--claude-hook",
                "--repo-root", str(REPO_ROOT),
                "--policy", str(REPO_ROOT / "asga.policy.json"),
            ])
        self.assertEqual(2, rc)

        # Supplying a path-scoped authorization receipt allows only the matching protected file.
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = Path(tmp).resolve()
            (sandbox / "deploy").mkdir()
            (sandbox / "deploy/checkout-api.json").write_text("{}", encoding="utf-8")
            (sandbox / "deploy/other.json").write_text("{}", encoding="utf-8")
            grant = sandbox / "edit-grant.json"
            grant.write_text(
                json.dumps({
                    "approved": True,
                    "human_authorization": "Approved by Release Lead for v2.4.0 bump",
                    "allowed_paths": ["deploy/checkout-api.json"],
                }),
                encoding="utf-8",
            )
            scoped_policy = SovereignPolicy(protected_paths=("deploy/*.json",))
            ok_scoped, _ = guard_file_mutation(
                Path("deploy/checkout-api.json"),
                sandbox,
                scoped_policy,
                authorization_receipt=grant,
            )
            self.assertTrue(ok_scoped)
            ok_wrong_target, _ = guard_file_mutation(
                Path("deploy/other.json"),
                sandbox,
                scoped_policy,
                authorization_receipt=grant,
            )
            self.assertFalse(ok_wrong_target)

        # Post-edit check via valid release manifest passes when SHA-256 lineage holds.
        ok_manifest, _ = guard_file_mutation(
            Path(protected_rel),
            REPO_ROOT,
            self.policy,
            manifest_path=self.example_dir / "releases.json",
        )
        self.assertTrue(ok_manifest)

    def test_enhancement2_declarative_db_migration_rules_and_regression_gates(self) -> None:
        db_dir = REPO_ROOT / "examples/db-migration"
        db_policy = SovereignPolicy.from_json(db_dir / "asga.policy.json")
        db_plan = json.loads((db_dir / "changes/plan-2026-04-02-users-idx.json").read_text(encoding="utf-8"))

        report = validate_change_preflight(db_plan, db_policy)
        self.assertEqual("declarative_custom", report["execution_mode"])
        self.assertEqual([], validate_release_manifest(db_dir / "releases.json", db_policy))
        with mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(
                0,
                cli_main([
                    "preflight",
                    "--plan", str(db_dir / "changes/plan-2026-04-02-users-idx.json"),
                    "--policy", str(db_dir / "asga.policy.json"),
                ]),
            )

        # Exceeding lock_timeout_ms <= 2000 fails unless lock_override_authorization is set.
        slow_lock = copy_plan = json.loads(json.dumps(db_plan))
        slow_lock["migration"]["lock_timeout_ms"] = 4500
        with self.assertRaisesRegex(ValueError, "exceeds maximum 2000"):
            validate_change_preflight(slow_lock, db_policy)
        copy_plan["lock_override_authorization"] = "Approved by DBA Lead during maintenance window"
        self.assertTrue(validate_change_preflight(copy_plan, db_policy)["prospective_policy"])

        # Exceeding 5% query_p95_ms regression vs baseline_control fails metric_gates.
        with tempfile.TemporaryDirectory() as tmp:
            bad_bench = Path(tmp) / "regressed.json"
            bench_data = json.loads((db_dir / "receipts/users-db-v120.benchmark.json").read_text(encoding="utf-8"))
            bench_data["candidate"]["query_p95_ms"] = 21.0  # +14.1% vs 18.4ms baseline
            bad_bench.write_text(json.dumps(bench_data), encoding="utf-8")
            issues = verify_benchmark_report(bad_bench, db_policy)
            self.assertTrue(any("regressed by" in i for i in issues), issues)

    def test_enhancement3_mint_release_receipt_and_status_scorecard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = Path(tmp).resolve() / "service-release"
            shutil.copytree(self.example_dir, sandbox)
            minted_out = sandbox / "receipts/minted.release.json"

            # Minting succeeds when all upstream gates pass.
            receipt = mint_release_receipt(
                service="checkout-api",
                version="2.4.0",
                plan_path=sandbox / "changes/plan-2026-03-10-checkout-v240.json",
                deploy_config_path=sandbox / "deploy/checkout-api.json",
                benchmark_report_path=sandbox / "receipts/checkout-v240.benchmark.json",
                changelog_path=sandbox / "CHANGELOG.md",
                run_note_path=sandbox / "RUN_NOTES.md",
                assurance_receipt_path=sandbox / "receipts/checkout-v240.assurance.json",
                authorized_by="Approved by Release Lead",
                out_path=minted_out,
                base_dir=sandbox,
                policy=self.policy,
            )
            self.assertEqual(receipt["deploy_config_sha256"], sha256_file(sandbox / "deploy/checkout-api.json"))

            # Minting fails closed when benchmark SLO fails.
            bench = sandbox / "receipts/checkout-v240.benchmark.json"
            bad = json.loads(bench.read_text(encoding="utf-8"))
            bad["candidate"]["error_rate"] = 0.25
            bench.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "cannot mint receipt"):
                mint_release_receipt(
                    service="checkout-api",
                    version="2.4.0",
                    plan_path=sandbox / "changes/plan-2026-03-10-checkout-v240.json",
                    deploy_config_path=sandbox / "deploy/checkout-api.json",
                    benchmark_report_path=bench,
                    changelog_path=sandbox / "CHANGELOG.md",
                    run_note_path=sandbox / "RUN_NOTES.md",
                    assurance_receipt_path=sandbox / "receipts/checkout-v240.assurance.json",
                    authorized_by="Approved by Release Lead",
                    out_path=sandbox / "receipts/should-not-exist.json",
                    base_dir=sandbox,
                    policy=self.policy,
                )

        status = collect_governance_status(
            repo_root=REPO_ROOT,
            policy=self.policy,
            manifest_path=self.example_dir / "releases.json",
        )
        self.assertTrue(status["ok"])
        md = render_status_markdown(status)
        self.assertIn("## ASGA Governance Scorecard — `PASS`", md)

    def test_partial_scorecard_only_fails_in_strict_mode(self) -> None:
        for args, expected in [(["status"], 0), (["status", "--strict"], 1), (["doctor"], 1)]:
            with self.subTest(args=args), mock.patch("sys.stdout", new_callable=io.StringIO) as output:
                self.assertEqual(expected, cli_main([*args, "--repo-root", str(REPO_ROOT), "--json"]))
                report = json.loads(output.getvalue())
                self.assertEqual(expected == 0, report["ok"])
                self.assertTrue(report["configured_checks_ok"])
                self.assertEqual(["release_lineage"], list(report["coverage"]["missing"]))
                self.assertIn("--manifest", render_status_markdown(report))

    def test_doctor_distinguishes_missing_inputs_from_failed_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("sys.stdout", new_callable=io.StringIO) as output:
                self.assertEqual(1, cli_main(["doctor", "--repo-root", tmp, "--json"]))
                self.assertEqual(
                    {"documents", "skill_lock", "release_lineage"},
                    set(json.loads(output.getvalue())["coverage"]["missing"]),
                )
            for manifest, expected in [(self.example_dir / "releases.json", 0), (Path(tmp) / "missing.json", 1)]:
                with self.subTest(manifest=manifest), mock.patch("sys.stdout", new_callable=io.StringIO) as output:
                    args = ["doctor", "--repo-root", str(REPO_ROOT), "--manifest", str(manifest), "--json"]
                    self.assertEqual(expected, cli_main(args))
                    report = json.loads(output.getvalue())
                    self.assertTrue(report["coverage"]["complete"])
                    self.assertEqual(expected == 0, report["configured_checks_ok"])

    def test_enhancement4_composite_github_action_manifest(self) -> None:
        action_text = (REPO_ROOT / "action.yml").read_text(encoding="utf-8")
        for token in ('using: "composite"', "GITHUB_STEP_SUMMARY", "release-manifest", "skill-lock"):
            self.assertIn(token, action_text)

    def test_enhancement5_skill_supply_chain_tree_lock_detects_script_injection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            shutil.copytree(REPO_ROOT / "skills", root / "skills")
            lock_data = generate_skill_lock(root, ("skills",))
            lock_path = root / "skills-lock.asga.json"
            lock_path.write_text(json.dumps(lock_data, indent=2), encoding="utf-8")
            self.assertEqual([], verify_skill_lock(root, lock_path))

            # Injecting an unpinned script or editing SKILL.md immediately trips supply-chain lock.
            (root / "skills/asga/scripts/injected.sh").write_text("#!/bin/sh\necho bad\n", encoding="utf-8")
            issues = verify_skill_lock(root, lock_path)
            self.assertTrue(any("drift" in i for i in issues), issues)
            self.assertTrue(any("file_count changed" in i for i in issues), issues)

    def test_enhancement6_bounded_loop_budget_circuit_breaker_and_pause_accounting(self) -> None:
        # 1. Verify bundled simulation script runs cleanly.
        sim_path = REPO_ROOT / "examples/bounded-refactor-loop/simulate_campaign.py"
        spec = importlib.util.spec_from_file_location("_sim_campaign", sim_path)
        assert spec is not None and spec.loader is not None
        sim_mod = importlib.util.module_from_spec(spec)
        prev = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            spec.loader.exec_module(sim_mod)
            with mock.patch("sys.stdout", io.StringIO()):
                self.assertEqual(0, sim_mod.main())
        finally:
            sys.dont_write_bytecode = prev

        # 2. Verify pause time does not consume active wall-clock budget, while active overrun stops work.
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "loop.json"
            t0 = datetime(2026, 5, 1, 9, 0, tzinfo=timezone.utc)
            init_campaign(
                state_path,
                campaign_name="strict-types",
                branches=["pkg-a"],
                max_iterations=2,
                max_retries_per_stage=1,
                max_wall_minutes=30,
                now_dt=t0,
            )
            # Pause at +5m, resume 3 hours later -> only 5m active elapsed!
            pause_campaign(state_path, reason="Lunch review", now_dt=t0 + timedelta(minutes=5))
            resume_campaign(state_path, reason="Back", now_dt=t0 + timedelta(minutes=185))
            state = record_stage_outcome(
                state_path,
                branch="pkg-a",
                stage="plan",
                outcome="pass",
                detail="Planned at +10m active",
                now_dt=t0 + timedelta(minutes=190),
            )
            self.assertEqual("preflight", state["branches"]["pkg-a"]["stage"])

            # At +40m active (> 30m limit), next stage transitions to budget_exhausted.
            state = record_stage_outcome(
                state_path,
                branch="pkg-a",
                stage="preflight",
                outcome="pass",
                detail="Late step",
                now_dt=t0 + timedelta(minutes=220),
            )
            summary = campaign_summary(state, now_dt=t0 + timedelta(minutes=220))
            self.assertEqual("budget_exhausted", summary["branches"]["pkg-a"]["stage"])
            self.assertEqual("budget_exhausted", summary["status"])


if __name__ == "__main__":
    unittest.main()
