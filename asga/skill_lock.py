"""Enhancement 5: Deterministic SKILL.md Supply-Chain Tree Hash Pinning.

Third-party or shared Agent Skills (`SKILL.md` + `scripts/` + `references/`)
execute with developer and CI permissions. Pinning each skill directory's full
file-tree SHA-256 detects silent upstream mutations, unexpected script additions,
or prompt-injection edits during `check-governance`.
"""

from __future__ import annotations

from collections.abc import Sequence
import hashlib
import json
from pathlib import Path
from typing import Any

from .policy import sha256_file


_IGNORED_NAMES = {".DS_Store", "__pycache__"}
_IGNORED_SUFFIXES = {".pyc", ".pyo"}


def _iter_skill_files(skill_dir: Path) -> list[Path]:
    root = skill_dir.resolve()
    files: list[Path] = []
    for candidate in sorted(root.rglob("*")):
        if any(part in _IGNORED_NAMES for part in candidate.parts):
            continue
        if candidate.is_symlink():
            target = candidate.resolve()
            if not target.is_relative_to(root):
                raise ValueError(f"symlink inside skill escapes skill directory: {candidate}")
        if candidate.is_dir():
            continue
        if candidate.suffix in _IGNORED_SUFFIXES:
            continue
        files.append(candidate)
    return files


def compute_skill_tree_sha256(skill_dir: Path) -> tuple[str, int]:
    """Compute a deterministic SHA-256 digest over all files and relative paths in a skill."""
    root = skill_dir.resolve()
    skill_md = root / "SKILL.md"
    if not skill_md.is_file():
        raise ValueError(f"skill directory missing required SKILL.md: {skill_dir}")

    files = _iter_skill_files(root)
    hasher = hashlib.sha256()
    for file_path in files:
        rel_posix = file_path.relative_to(root).as_posix()
        file_digest = sha256_file(file_path)
        hasher.update(f"{rel_posix}\0{file_digest}\n".encode("utf-8"))
    return hasher.hexdigest(), len(files)


def discover_skill_dirs(repo_root: Path, search_roots: Sequence[str]) -> list[Path]:
    root = repo_root.resolve()
    discovered: list[Path] = []
    for rel_dir in search_roots:
        base = (root / rel_dir).resolve()
        if not base.is_relative_to(root) or not base.is_dir():
            continue
        for skill_md in sorted(base.glob("*/SKILL.md")):
            discovered.append(skill_md.parent)
    return discovered


def generate_skill_lock(
    repo_root: Path,
    search_roots: Sequence[str] = ("skills", ".agents/skills", ".github/skills", ".claude/skills"),
) -> dict[str, Any]:
    """Build a deterministic lock manifest for all discovered skill packages."""
    root = repo_root.resolve()
    skills_payload: dict[str, dict[str, Any]] = {}
    for skill_dir in discover_skill_dirs(root, search_roots):
        rel = skill_dir.relative_to(root).as_posix()
        digest, file_count = compute_skill_tree_sha256(skill_dir)
        skills_payload[rel] = {
            "name": skill_dir.name,
            "tree_sha256": digest,
            "file_count": file_count,
        }
    return {
        "lock_version": 1,
        "skills": dict(sorted(skills_payload.items())),
    }


def verify_skill_lock(repo_root: Path, lockfile_path: Path) -> list[str]:
    """Verify every pinned skill directory against its locked SHA-256 tree digest."""
    root = repo_root.resolve()
    resolved_lock = lockfile_path.resolve()
    if not resolved_lock.is_relative_to(root):
        return [f"skill_lockfile escapes repository root: {lockfile_path}"]
    if not resolved_lock.is_file():
        return [f"skill_lockfile not found: {lockfile_path}"]

    try:
        payload = json.loads(resolved_lock.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"invalid skill_lockfile JSON ({resolved_lock.name}): {exc}"]

    if not isinstance(payload, dict) or payload.get("lock_version") != 1:
        return [f"{resolved_lock.name}: lock_version must be 1"]
    skills = payload.get("skills")
    if not isinstance(skills, dict) or not skills:
        return [f"{resolved_lock.name}: 'skills' must be a non-empty mapping"]

    issues: list[str] = []
    for rel_dir, entry in sorted(skills.items()):
        if not isinstance(entry, dict):
            issues.append(f"{rel_dir}: skill lock entry must be an object")
            continue
        skill_dir = (root / rel_dir).resolve()
        if not skill_dir.is_relative_to(root):
            issues.append(f"{rel_dir}: skill path escapes repository root")
            continue
        if not skill_dir.is_dir():
            issues.append(f"{rel_dir}: pinned skill directory missing")
            continue
        try:
            actual_sha, actual_count = compute_skill_tree_sha256(skill_dir)
        except ValueError as exc:
            issues.append(f"{rel_dir}: {exc}")
            continue
        expected_sha = entry.get("tree_sha256")
        expected_count = entry.get("file_count")
        if actual_sha != expected_sha:
            issues.append(
                f"{rel_dir}: skill tree SHA-256 drift (locked={str(expected_sha)[:12]}..., "
                f"actual={actual_sha[:12]}...)"
            )
        if isinstance(expected_count, int) and actual_count != expected_count:
            issues.append(
                f"{rel_dir}: skill file_count changed (locked={expected_count}, actual={actual_count})"
            )
    return issues
