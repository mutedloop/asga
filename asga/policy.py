"""Layer 1: Canonical Sovereign Policy & Cross-Skill Anti-Drift Conformance.

Prompt-based instructions (`SKILL.md`, `AGENTS.md`, `GEMINI.md`, Copilot instructions)
are advisory. ASGA keeps standing constraints in one canonical machine-readable
policy specification and continuously verifies that agent docs/skills neither break
links nor drift away from canonical constants.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SEMVER_RE = re.compile(r"^v?(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)$")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")


def nonempty_str(value: Any) -> str | None:
    """Return stripped string when value is a non-empty str; reject None/bool/numbers."""
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def finite_number(value: Any) -> float | None:
    """Return float when value is a finite int/float (excluding bool); else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    converted = float(value)
    return converted if math.isfinite(converted) else None


def parse_iso_date(raw: Any) -> str | None:
    """Validate an exact YYYY-MM-DD calendar date."""
    text = nonempty_str(raw)
    if text is None or not _DATE_RE.fullmatch(text):
        return None
    try:
        date.fromisoformat(text)
    except ValueError:
        return None
    return text


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def parse_semver(version: str | None) -> tuple[int, int, int] | None:
    if not version:
        return None
    match = _SEMVER_RE.match(version.strip())
    if not match:
        return None
    return (
        int(match.group("major")),
        int(match.group("minor")),
        int(match.group("patch")),
    )


@dataclass(frozen=True)
class ApprovalRule:
    cutoff: str
    reviewer_ids: tuple[str, ...]
    max_age_seconds: int


@dataclass(frozen=True)
class SigstoreRule:
    cutoff: str
    issuer: str
    identity: str


@dataclass(frozen=True)
class ReleaseEvidence:
    repository: str
    workflow: str
    environment: str
    approval: ApprovalRule | None
    sigstore: SigstoreRule | None

    @classmethod
    def parse(cls, raw: Any, release_cutoff: str) -> ReleaseEvidence:
        def check_fields(obj: Any, fields: set[str]) -> None:
            if not isinstance(obj, dict) or set(obj) != fields:
                raise ValueError(f"release_evidence expected fields: {sorted(fields)}")

        def text(obj: dict, key: str) -> str:
            value = nonempty_str(obj[key])
            if not value or value != obj[key]:
                raise ValueError(f"invalid release_evidence {key}")
            return value

        def cutoff(obj: dict) -> str:
            version = text(obj, "cutoff")
            minimum = parse_semver(release_cutoff)
            parsed = parse_semver(version)
            if not minimum or not parsed or parsed < minimum:
                raise ValueError("release_evidence cutoff must be >= prospective_release_cutoff")
            return version

        if not isinstance(raw, dict) or not {"approval", "sigstore"}.intersection(raw):
            raise ValueError("release_evidence requires approval or sigstore")
        optional = raw.keys() & {"approval", "sigstore"}
        check_fields(raw, {"repository", "workflow", "environment"} | optional)
        approval = sigstore = None
        if "approval" in raw:
            rule = raw["approval"]
            check_fields(rule, {"cutoff", "reviewer_ids", "max_age_seconds"})
            ids, age = rule["reviewer_ids"], rule["max_age_seconds"]
            if not isinstance(ids, list) or not ids or not all(
                isinstance(i, str) and re.fullmatch(r"[1-9][0-9]*", i) for i in ids
            ):
                raise ValueError("release_evidence reviewer_ids must be positive decimal strings")
            if type(age) is not int or age <= 0:
                raise ValueError("release_evidence max_age_seconds must be a positive integer")
            approval = ApprovalRule(cutoff(rule), tuple(ids), age)
        if "sigstore" in raw:
            rule = raw["sigstore"]
            check_fields(rule, {"cutoff", "issuer", "identity"})
            sigstore = SigstoreRule(cutoff(rule), text(rule, "issuer"), text(rule, "identity"))
        return cls(text(raw, "repository"), text(raw, "workflow"), text(raw, "environment"),
                   approval, sigstore)


@dataclass(frozen=True)
class SovereignPolicy:
    """Canonical machine-checked governance contract for a repository."""

    policy_version: int = 1
    prospective_plan_cutoff: str = "2026-01-01"
    prospective_release_cutoff: str = "2.4.0"
    allowed_regions: tuple[str, ...] = ("us-east-1", "eu-west-1")
    max_canary_traffic_pct: int = 10
    min_soak_minutes: int = 30
    max_p95_latency_ms: float = 250.0
    max_error_rate: float = 0.01
    assurance_transport: str = "direct_api"
    assurance_required_keys: tuple[str, ...] = (
        "reviewer_id",
        "rubric_version",
        "request_fingerprint",
        "recommendation",
        "confidence",
        "risk_level",
        "advisory_only",
        "transport",
        "report_sha256",
    )
    enforce_rollout_preset: bool = True
    protected_paths: tuple[str, ...] = ()
    skill_lockfile: str | None = None
    plan_rules: tuple[dict[str, Any], ...] = ()
    metric_gates: tuple[dict[str, Any], ...] = ()
    governed_docs: tuple[str, ...] = ()
    required_doc_tokens: dict[str, tuple[str, ...]] = field(default_factory=dict)
    release_evidence: ReleaseEvidence | None = None

    @classmethod
    def from_json(cls, path: Path) -> SovereignPolicy:
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> SovereignPolicy:
        if not isinstance(raw, dict):
            raise ValueError("policy must be a JSON object")
        cutoff = str(raw.get("prospective_release_cutoff", "2.4.0"))
        evidence = None
        if "release_evidence" in raw:
            evidence = ReleaseEvidence.parse(raw["release_evidence"], cutoff)
        tokens = {
            str(doc): tuple(str(tok) for tok in tok_list)
            for doc, tok_list in raw.get("required_doc_tokens", {}).items()
        }
        preset = raw.get("enforce_rollout_preset", True)
        if not isinstance(preset, bool):
            raise ValueError("enforce_rollout_preset must be a boolean")
        lockfile = nonempty_str(raw.get("skill_lockfile"))
        return cls(
            policy_version=int(raw.get("policy_version", 1)),
            prospective_plan_cutoff=str(raw.get("prospective_plan_cutoff", "2026-01-01")),
            prospective_release_cutoff=cutoff,
            allowed_regions=tuple(raw.get("allowed_regions", ("us-east-1", "eu-west-1"))),
            max_canary_traffic_pct=int(raw.get("max_canary_traffic_pct", 10)),
            min_soak_minutes=int(raw.get("min_soak_minutes", 30)),
            max_p95_latency_ms=float(raw.get("max_p95_latency_ms", 250.0)),
            max_error_rate=float(raw.get("max_error_rate", 0.01)),
            assurance_transport=str(raw.get("assurance_transport", "direct_api")),
            assurance_required_keys=tuple(
                raw.get(
                    "assurance_required_keys",
                    cls.assurance_required_keys,
                )
            ),
            enforce_rollout_preset=preset,
            protected_paths=tuple(str(p) for p in raw.get("protected_paths", ())),
            skill_lockfile=lockfile,
            plan_rules=tuple(dict(rule) for rule in raw.get("plan_rules", ())),
            metric_gates=tuple(dict(gate) for gate in raw.get("metric_gates", ())),
            governed_docs=tuple(raw.get("governed_docs", ())),
            required_doc_tokens=tokens,
            release_evidence=evidence,
        )

    def is_prospective_plan_date(self, plan_date: str | None) -> bool:
        parsed = parse_iso_date(plan_date)
        cutoff = parse_iso_date(self.prospective_plan_cutoff)
        if parsed is None or cutoff is None:
            return False
        return parsed >= cutoff

    def is_prospective_release_version(self, version: str | None) -> bool:
        parsed = parse_semver(version)
        cutoff = parse_semver(self.prospective_release_cutoff)
        if parsed is None or cutoff is None:
            return False
        return parsed >= cutoff


def strip_fenced_blocks(markdown_text: str) -> tuple[str, bool]:
    """Return prose outside fenced/inline code spans and whether fences are balanced."""
    cleaned: list[str] = []
    active_fence: str | None = None
    for line in markdown_text.splitlines():
        match = _FENCE_RE.match(line)
        if match:
            marker = match.group(1)
            if active_fence is None:
                active_fence = marker[0] * len(marker)
            elif line.lstrip().startswith(active_fence):
                active_fence = None
            continue
        if active_fence is None:
            cleaned.append(re.sub(r"`[^`]+`", "", line))
    return "\n".join(cleaned), active_fence is None


def check_markdown_integrity(
    doc_path: Path,
    text: str,
    *,
    repo_root: Path | None = None,
) -> list[str]:
    """Check balanced fences and valid relative links in a governed Markdown file."""
    issues: list[str] = []
    prose, balanced = strip_fenced_blocks(text)
    if not balanced:
        issues.append(f"{doc_path}: unbalanced fenced code block")
    bounded_root = repo_root.resolve() if repo_root is not None else None
    for raw_target in _MD_LINK_RE.findall(prose):
        target = raw_target.strip().strip("<>")
        if not target or target.startswith(("#", "http://", "https://", "mailto:")):
            continue
        rel = target.split("#", 1)[0].strip()
        if not rel or "<" in rel or ">" in rel:
            continue
        resolved = (doc_path.parent / rel).resolve()
        if bounded_root is not None and not resolved.is_relative_to(bounded_root):
            issues.append(f"{doc_path}: relative link escapes repository root: {raw_target!r}")
            continue
        if not resolved.exists():
            issues.append(f"{doc_path}: broken relative link target {raw_target!r}")
    return issues


def check_governance_conformance(
    repo_root: Path,
    policy: SovereignPolicy,
    *,
    include_skill_lock: bool = True,
) -> list[str]:
    """Verify governed instructions, skills, links, fences, and canonical tokens."""
    issues: list[str] = []
    root = repo_root.resolve()
    if not policy.allowed_regions:
        issues.append("policy.allowed_regions must not be empty")
    if policy.max_canary_traffic_pct <= 0 or policy.max_canary_traffic_pct > 100:
        issues.append(f"invalid max_canary_traffic_pct: {policy.max_canary_traffic_pct}")
    if parse_iso_date(policy.prospective_plan_cutoff) is None:
        issues.append(
            f"invalid prospective_plan_cutoff ISO date: {policy.prospective_plan_cutoff!r}"
        )
    if parse_semver(policy.prospective_release_cutoff) is None:
        issues.append(
            f"invalid prospective_release_cutoff semver: {policy.prospective_release_cutoff!r}"
        )

    for rel_path in policy.governed_docs:
        doc = (root / rel_path).resolve()
        if not doc.is_relative_to(root):
            issues.append(f"governed document escapes repository root: {rel_path!r}")
            continue
        if not doc.is_file():
            issues.append(f"missing governed document: {rel_path}")
            continue
        text = doc.read_text(encoding="utf-8")
        issues.extend(check_markdown_integrity(doc, text, repo_root=root))

    for rel_path, tokens in policy.required_doc_tokens.items():
        doc = (root / rel_path).resolve()
        if not doc.is_relative_to(root):
            issues.append(f"governed token target escapes repository root: {rel_path!r}")
            continue
        if not doc.is_file():
            issues.append(f"missing governed token target: {rel_path}")
            continue
        text = doc.read_text(encoding="utf-8")
        for token in tokens:
            if token not in text:
                issues.append(f"{rel_path}: missing canonical governance token {token!r}")

    if include_skill_lock and policy.skill_lockfile is not None:
        from .skill_lock import verify_skill_lock

        issues.extend(verify_skill_lock(root, root / policy.skill_lockfile))

    return issues
