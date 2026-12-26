"""Native pre-edit adapters and a filename-based pre-commit guard."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from . import audit
from .guard import guard_file_mutation
from .onboarding import install_files
from .policy import SovereignPolicy, nonempty_str


TEMPLATES = Path(__file__).with_name("_templates")
if not TEMPLATES.is_dir():
    TEMPLATES = Path(__file__).resolve().parents[1] / "templates"

CONFIGS = {
    "copilot": (".github/hooks/asga.json", "copilot-hooks.json"),
    "claude": (".claude/settings.json", "claude-settings.json"),
}


def register(sub) -> None:
    parser = sub.add_parser("hooks", help="Install, diagnose or run protected-path adapters")
    actions = parser.add_subparsers(dest="hook_action", required=True)
    for action in ("install", "doctor", "test", "run", "pre-commit"):
        cmd = actions.add_parser(action)
        cmd.add_argument("--repo-root", type=Path, default=Path.cwd())
        if action == "pre-commit":
            cmd.add_argument("files", type=Path, nargs="+")
        elif action == "run":
            cmd.add_argument("--harness", choices=CONFIGS, required=True)
        else:
            cmd.add_argument("--harness", choices=(*CONFIGS, "all"), default="all")
        if action == "install":
            cmd.add_argument("--dry-run", action="store_true")


def _policy(root: Path) -> SovereignPolicy:
    raw = json.loads((root / "asga.policy.json").read_text(encoding="utf-8"))
    paths = raw.get("protected_paths") if isinstance(raw, dict) else None
    if not isinstance(paths, list) or not paths or not all(map(nonempty_str, paths)):
        raise ValueError("configure a non-empty protected_paths list in asga.policy.json")
    try:
        return SovereignPolicy.from_dict(raw)
    except (TypeError, AttributeError, OverflowError) as exc:
        raise ValueError(f"invalid hook policy: {exc}") from exc


def _target(harness: str, request: dict, root: Path) -> Path | None:
    if not isinstance(request, dict):
        raise ValueError("expected a hook request object")
    if harness == "copilot":
        tool, params = request.get("toolName"), request.get("toolArgs")
        supported = ("edit", "create")
        key = "path"
    else:
        tool, params = request.get("tool_name"), request.get("tool_input")
        supported = ("Edit", "Write", "MultiEdit", "NotebookEdit")
        key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    if not nonempty_str(tool):
        raise ValueError("missing tool name")
    if tool not in supported:
        return None
    if harness == "copilot" and isinstance(params, str):
        params = json.loads(params)
    path = params.get(key) if isinstance(params, dict) else None
    if not nonempty_str(path):
        raise ValueError(f"missing {key} for edit")
    cwd = request.get("cwd", ".")
    if not nonempty_str(cwd):
        raise ValueError("invalid working directory")
    return root / cwd / path


def _decide(harness: str, request: dict, root: Path, policy: SovereignPolicy) -> tuple[str, str]:
    target = _target(harness, request, root)
    if target is None:
        return "allow", "not a supported file edit"
    allowed, message = guard_file_mutation(target, root, policy)
    if allowed:
        return "allow", message
    if not target.resolve().is_relative_to(root):
        return "deny", message
    return "require-human", message


def _native(harness: str, root: Path) -> int:
    policy = None
    try:
        policy = _policy(root)
        decision, reason = _decide(harness, json.load(sys.stdin), root, policy)
    except (OSError, ValueError, RuntimeError) as exc:
        decision, reason = "deny", f"Invalid ASGA policy or hook input: {exc}"
    allowed = decision == "allow"
    try:
        audit.record("guard-path", "allow" if allowed else "deny", policy, harness)
    except (OSError, ValueError) as exc:
        allowed, reason = False, f"ASGA audit failed: {exc}"
    if harness == "copilot":
        # Leave native permission checks in place; never grant blanket permission.
        print(json.dumps({} if allowed else {
            "permissionDecision": "deny", "permissionDecisionReason": reason,
        }))
        return 0
    if not allowed:
        print(reason, file=sys.stderr)
        return 2
    return 0


def _doctor(root: Path, files: dict[str, str]) -> int:
    failed = False
    for name, expected in files.items():
        try:
            actual = json.loads((root / name).read_text(encoding="utf-8"))
            template = json.loads(expected)
            for event, entries in template["hooks"].items():
                installed = actual["hooks"][event]
                if not isinstance(installed, list) or not all(e in installed for e in entries):
                    raise ValueError(f"missing or modified {event} hook")
            if template.get("version") and actual.get("version") != template["version"]:
                raise ValueError("wrong hook version")
            print(f"PASS: {name}")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"FAIL: {name}: {exc}", file=sys.stderr)
            failed = True
    _policy(root)
    return int(failed)


def run(args: argparse.Namespace) -> int:
    root = args.repo_root.expanduser().resolve()
    if args.hook_action == "run":
        return _native(args.harness, root)
    if args.hook_action == "pre-commit":
        policy = _policy(root)
        blocked = False
        for path in args.files:
            allowed, message = guard_file_mutation(path, root, policy)
            audit.record("guard-path", "allow" if allowed else "deny", policy, "pre-commit")
            if not allowed:
                print(message, file=sys.stderr)
                blocked = True
        return int(blocked)

    selected = tuple(CONFIGS) if args.harness == "all" else (args.harness,)
    if args.hook_action == "test":
        fixtures = json.loads((TEMPLATES / "hook-fixtures.json").read_text(encoding="utf-8"))
        policy = SovereignPolicy(protected_paths=tuple(fixtures["protected_paths"]))
        failed = False
        for harness in selected:
            for case in fixtures[harness]:
                decision, _ = _decide(harness, case["request"], root, policy)
                passed = decision == case["expected"]
                print(f"{'PASS' if passed else 'FAIL'}: {harness} {case['expected']} -> {decision}")
                failed |= not passed
        return int(failed)

    files = {}
    for harness in selected:
        name, template = CONFIGS[harness]
        files[name] = (TEMPLATES / template).read_text(encoding="utf-8")
    if args.hook_action == "doctor":
        return _doctor(root, files)
    install_files(root, files, preview=args.dry_run)
    return 0
