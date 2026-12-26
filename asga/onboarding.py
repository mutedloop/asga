"""Preview and install the standalone skill's starter files without replacing user files."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

try:
    from ._starter import bootstrap_asga as starter
except ModuleNotFoundError:  # Source checkout, before setuptools maps the skill into asga.
    from skills.asga.scripts import bootstrap_asga as starter


def register(sub) -> None:
    parser = sub.add_parser("init", help="Preview starter governance files; use --yes to create")
    parser.add_argument("--repo-root", "--target", type=Path, default=Path.cwd())
    parser.add_argument("--profile", choices=("minimal", "standard", "regulated"), default="standard")
    parser.add_argument("--harnesses", help="Override detection: all or comma-separated harness names")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Preview only (default)")
    mode.add_argument("--yes", action="store_true", help="Create missing files")


def install_files(root: Path, files: dict[str, str], *, preview: bool) -> None:
    if not root.is_dir():
        raise ValueError(f"not a repository directory: {root}")
    for name in files:
        path = root
        for part in Path(name).parts[:-1]:
            path /= part
            if path.is_symlink() or (path.exists() and not path.is_dir()):
                raise ValueError(f"expected a directory without symlinks: {path}")
        path = root / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError(f"expected a regular path without symlinks: {name}")
    for name, body in files.items():
        path = root / name
        if path.exists():
            print(f"SKIP (exists): {name}")
        elif preview:
            print(f"WOULD CREATE: {name}")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as stream:
                stream.write(body)
            print(f"CREATED: {name}")


def _detect(root: Path) -> list[str]:
    markers = {
        "codex": ("AGENTS.md", ".codex"),
        "claude": ("CLAUDE.md", ".claude"),
        "copilot": (".github/copilot-instructions.md", ".github/copilot", ".github/hooks",
                    ".github/skills", ".github/agents", ".github/instructions", ".github/prompts"),
        "gemini": ("GEMINI.md", ".gemini"),
        "cursor": (".cursor", ".cursorrules"),
    }
    detected = [name for name, paths in markers.items() if any((root / p).exists() for p in paths)]
    print("Harness markers:", ", ".join(detected) or "none")
    folders = ("skills", ".agents/skills", ".github/skills", ".claude/skills",
               ".gemini/skills", ".cursor/skills", ".codex/skills")
    skills = [path.relative_to(root).as_posix() for folder in folders
              for path in (root / folder).glob("*/SKILL.md")]
    workflows = [path.name for path in (root / ".github/workflows").glob("*")
                 if path.suffix in (".yml", ".yaml")]
    print("Skills:", ", ".join(sorted(skills)) or "none")
    print("Workflows:", ", ".join(sorted(workflows)) or "none")
    return detected


def run(args: argparse.Namespace) -> int:
    root = args.repo_root.expanduser().resolve()
    detected = _detect(root)
    selected = {"minimal": (), "standard": detected, "regulated": starter.SUPPORTED_HARNESSES}[args.profile]
    if args.harnesses is not None:
        selected = starter._parse_harnesses(args.harnesses)

    docs = {"AGENTS.md": starter.STARTER_AGENTS_MD}
    tokens = dict(starter.STARTER_POLICY["required_doc_tokens"])
    for name in selected:
        if name != "codex":
            path, body = starter.HARNESS_POINTER_TEMPLATES[name]
            docs[path] = body
            tokens[path] = ["AGENTS.md", "asga.policy.json"]
    policy = dict(starter.STARTER_POLICY, governed_docs=list(docs), required_doc_tokens=tokens)
    protected = [] if args.profile == "minimal" else ["releases.json", "deploy/*.json"]
    if args.profile == "regulated":
        protected.extend(["asga.policy.json", ".github/workflows/*"])
    policy["protected_paths"] = protected
    print(f"Profile: {args.profile}; starter protected_paths: {protected}")
    install_files(root, {"asga.policy.json": json.dumps(policy, indent=2) + "\n", **docs},
                  preview=not args.yes)
    if not args.yes:
        print("Preview only; repeat with --yes to create missing files.")
    print("Review policy and merge any missing pointers manually. Next in target: asga check-governance")
    return 0
