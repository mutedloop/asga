"""Offline, prospective release evidence. Never issue an approval or sign a blob."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

from .policy import (
    ApprovalRule, ReleaseEvidence, SigstoreRule, SovereignPolicy, nonempty_str,
    parse_semver, sha256_bytes, sha256_file,
)


def _local(root: Path, rel: Any) -> Path:
    if not nonempty_str(rel) or Path(rel).is_absolute():
        raise ValueError("missing or invalid relative evidence path")
    path = (root / rel).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"missing evidence file or path outside manifest directory: {rel}")
    return path


def _context(rule: ReleaseEvidence, environment: Any) -> dict[str, str]:
    if environment != rule.environment:
        raise ValueError("manifest environment does not match policy")
    for key, expected in (("GITHUB_REPOSITORY", rule.repository),
                          ("GITHUB_WORKFLOW_REF", rule.workflow)):
        if os.environ.get(key) != expected:
            raise ValueError(f"missing or mismatched {key}")
    context = {"repository": rule.repository, "workflow": rule.workflow,
               "environment": rule.environment}
    for field, key in (("commit", "GITHUB_SHA"), ("run_id", "GITHUB_RUN_ID"),
                       ("run_attempt", "GITHUB_RUN_ATTEMPT"), ("actor_id", "GITHUB_ACTOR_ID")):
        value = os.environ.get(key, "")
        pattern = r"[a-f0-9]{40}" if field == "commit" else r"[1-9][0-9]*"
        if not re.fullmatch(pattern, value):
            raise ValueError(f"missing or invalid {key}")
        context[field] = value
    return context


def _statement(context: dict[str, str], candidate: str, policy: SovereignPolicy,
               plan: Path, report: Path, receipt: Path) -> bytes:
    dependencies = {
        "plan": sha256_file(plan),
        "policy": sha256_bytes(json.dumps(asdict(policy), sort_keys=True).encode()),
        "report": sha256_file(report),
        "receipt": sha256_file(receipt),
    }
    statement = {
        "_type": "https://in-toto.io/Statement/v1",
        "subject": [{"name": context["service"], "digest": {"sha256": candidate}}],
        "predicateType": "https://slsa.dev/provenance/v1",
        "predicate": {
            "buildDefinition": {
                "buildType": "https://github.com/mutedloop/asga/release-evidence/v1",
                "externalParameters": context,
                "resolvedDependencies": [
                    {"name": name, "digest": {"sha256": digest}}
                    for name, digest in dependencies.items()
                ],
            },
            "runDetails": {
                "builder": {"id": f"https://github.com/{context['workflow']}"},
                "metadata": {"invocationId": (
                    f"https://github.com/{context['repository']}/actions/runs/"
                    f"{context['run_id']}/attempts/{context['run_attempt']}"
                )},
            },
        },
    }
    return json.dumps(statement, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _verify_approval(path: Path, rule: ApprovalRule, context: dict[str, str],
                     candidate: str, statement: bytes) -> None:
    # The expected digest comes from an independent protected collector, not the checkout.
    raw = path.read_bytes()
    if sha256_bytes(raw) != os.environ.get("ASGA_APPROVAL_SHA256"):
        raise ValueError("missing or mismatched trusted approval digest")
    export = json.loads(raw)
    reviews = export.get("reviews") if isinstance(export, dict) else None
    if not isinstance(reviews, list) or not all(isinstance(r, dict) for r in reviews):
        raise ValueError("invalid approval export")
    matches = [r for r in reviews if r.get("service") == context["service"]]
    if len(matches) != 1:
        raise ValueError("expected one independent approval per service")
    review = matches[0]
    expected = {**context, "candidate_sha256": candidate, "statement_sha256": sha256_bytes(statement),
                "state": "approved", "reviewer_type": "User"}
    for key, value in expected.items():
        if review.get(key) != value:
            raise ValueError(f"approval mismatch: {key}")
    reviewer = review.get("reviewer_id")
    if reviewer not in rule.reviewer_ids:
        raise ValueError("reviewer is not authorized")
    for key in ("actor_id", "triggering_actor_id", "author_id"):
        actor = nonempty_str(review.get(key))
        if not actor or not re.fullmatch(r"[1-9][0-9]*", actor) or actor == reviewer:
            raise ValueError(f"approval requires independent reviewer distinct from {key}")
    timestamp = nonempty_str(review.get("approved_at")) or ""
    approved = datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - approved).total_seconds()
    if not 0 <= age <= rule.max_age_seconds:
        raise ValueError("stale or future approval")


def _verify_sigstore(bundle: Path, rule: SigstoreRule, statement: bytes) -> None:
    executable = Path(os.environ.get("ASGA_COSIGN", ""))
    root = Path(os.environ.get("ASGA_TRUSTED_ROOT", ""))
    if not all(p.is_absolute() and p.is_file() for p in (executable, root)):
        raise ValueError("required absolute ASGA_COSIGN or ASGA_TRUSTED_ROOT unavailable")
    subprocess.run(
        [str(executable), "verify-blob", "--offline", "--trusted-root", str(root),
         "--certificate-identity", rule.identity, "--certificate-oidc-issuer", rule.issuer,
         "--bundle", str(bundle), "-"],
        input=statement, check=True, timeout=30, env={},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def check_evidence(root: Path, entry: dict[str, Any], environment: Any, policy: SovereignPolicy,
                   candidate: str, plan: Path, report: Path, receipt: Path) -> list[str]:
    rules = policy.release_evidence
    if not rules:
        return []
    version = parse_semver(entry["version"])
    approval = rules.approval
    sigstore = rules.sigstore
    if version is None:
        return ["invalid release version"]
    if approval:
        cutoff = parse_semver(approval.cutoff)
        if cutoff is None:
            return ["invalid approval cutoff"]
        if version < cutoff:
            approval = None
    if sigstore:
        cutoff = parse_semver(sigstore.cutoff)
        if cutoff is None:
            return ["invalid sigstore cutoff"]
        if version < cutoff:
            sigstore = None
    if not (approval or sigstore):
        return []
    try:
        context = _context(rules, environment)
        service = nonempty_str(entry.get("service"))
        if not service:
            raise ValueError("release evidence requires a service")
        context.update(service=service, version=entry["version"])
        statement = _statement(context, candidate, policy, plan, report, receipt)
        if approval:
            _verify_approval(_local(root, entry.get("approval_evidence")), approval,
                             context, candidate, statement)
        if sigstore:
            _verify_sigstore(_local(root, entry.get("sigstore_bundle")), sigstore, statement)
    except subprocess.SubprocessError:
        return ["offline Sigstore verification failed"]
    except (ValueError, OSError, RuntimeError) as exc:
        return [f"release evidence failed: {exc}"]
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description="Emit unsigned release statement bytes only")
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--service", required=True)
    args = parser.parse_args()
    try:
        policy = SovereignPolicy.from_json(args.policy)
        if not policy.release_evidence:
            raise ValueError("policy requires release_evidence configuration")
        root = args.manifest.resolve().parent
        manifest = json.loads(args.manifest.read_bytes())
        entry, = [e for e in manifest["services"] if e["service"] == args.service]
        context = _context(policy.release_evidence, manifest["environment"])
        context.update(service=args.service, version=entry["version"])
        receipt = _local(root, entry["release_receipt"])
        report = _local(root, json.loads(receipt.read_bytes())["benchmark_report"])
        sys.stdout.buffer.write(_statement(
            context, sha256_file(_local(root, entry["deploy_config"])), policy,
            _local(root, entry["change_plan"]), report, receipt,
        ))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
