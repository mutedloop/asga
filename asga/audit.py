"""Opt-in local decision records. Do not include paths, tool payloads or free text."""

import argparse
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from .diagnostics import RULES
from .policy import SovereignPolicy, sha256_bytes


DECISIONS = ("allow", "deny", "retry", "awaiting_human_approval", "budget_exhausted", "blocked")
HARNESSES = ("cli", "claude", "copilot", "ci", "pre-commit")


def record(command: str, decision: str, policy: SovereignPolicy | None, harness: str = "cli") -> None:
    log = os.getenv("ASGA_AUDIT_LOG")
    if not log:
        return
    if harness == "cli":
        harness = os.getenv("ASGA_HARNESS", harness)
    run_id = os.getenv("ASGA_RUN_ID") or uuid4().hex
    if not re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", run_id):
        raise ValueError("ASGA_RUN_ID must be an opaque identifier (1-80 letters, digits, dot, dash, underscore)")
    if harness not in HARNESSES or decision not in DECISIONS:
        raise ValueError(f"Unsupported audit decision or harness; expected {DECISIONS} and {HARNESSES}")
    event = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "harness": harness,
        "decision": decision,
        "command": command,
        "rule": RULES[command][0],
        "policy_sha256": sha256_bytes(json.dumps(asdict(policy), sort_keys=True).encode()) if policy else None,
    }
    fd = os.open(log, os.O_APPEND | os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(event) + "\n")


def events(path: Path) -> Iterator[dict[str, str]]:
    with path.open(encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            event = json.loads(line)
            if (not isinstance(event, dict) or event.get("decision") not in DECISIONS
                    or event.get("harness") not in HARNESSES
                    or not isinstance(event.get("command"), str) or event["command"] not in RULES
                    or event.get("rule") != RULES[event["command"]][0]
                    or not isinstance(event.get("run_id"), str)
                    or not isinstance(event.get("timestamp"), str)):
                raise ValueError(f"Invalid audit event at line {line_no}")
            yield event


def register(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("audit", help="Read local governance decision history")
    parser.add_argument("action", choices=("list", "show", "summary", "export"))
    parser.add_argument("--log", type=Path, default=os.getenv("ASGA_AUDIT_LOG"))
    parser.add_argument("--run")


def run(args: argparse.Namespace) -> int:
    if not args.log:
        raise ValueError("Supply --log or set ASGA_AUDIT_LOG")
    if args.action == "show" and not args.run:
        raise ValueError("audit show requires --run")
    decisions: Counter[str] = Counter()
    rules: Counter[str] = Counter()
    for event in events(args.log):
        if args.run and event["run_id"] != args.run:
            continue
        decisions[event["decision"]] += 1
        rules[event["rule"]] += 1
        if args.action == "export":
            print(json.dumps(event))
        elif args.action != "summary":
            print(" ".join(event[key] for key in ("timestamp", "run_id", "harness", "command", "decision")))
    if args.run and not decisions:
        raise ValueError("No audit events found for the requested run")
    if args.action == "summary":
        print(json.dumps({"total": decisions.total(), "decisions": decisions, "rules": rules}, indent=2))
    return 0
