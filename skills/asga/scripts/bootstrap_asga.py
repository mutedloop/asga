#!/usr/bin/env python3
"""Bootstrap starter ASGA policy and conformance test files in a target repository."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


STARTER_POLICY = {
    "policy_version": 1,
    "prospective_plan_cutoff": "2026-01-01",
    "prospective_release_cutoff": "1.0.0",
    "allowed_regions": ["us-east-1", "eu-west-1"],
    "max_canary_traffic_pct": 10,
    "min_soak_minutes": 30,
    "max_p95_latency_ms": 250.0,
    "max_error_rate": 0.01,
    "assurance_transport": "direct_api",
    "governed_docs": [
        "AGENTS.md",
    ],
    "required_doc_tokens": {
        "AGENTS.md": [
            "asga.policy.json",
            "us-east-1",
        ],
    },
}

STARTER_AGENTS_MD = """# Agent Governance Instructions (ASGA)

> One canonical source of truth. Everything else is a pointer.

- Canonical machine-checked policy lives in [asga.policy.json](asga.policy.json).
- Default allowed deployment regions: `us-east-1`, `eu-west-1`.
- Never edit production release manifests without passing preflight, baseline-controlled
  verification, durable receipt writeback, and explicit human approval.
"""

HARNESS_POINTER_TEMPLATES: dict[str, tuple[str, str]] = {
    "claude": (
        "CLAUDE.md",
        """# Claude Code Context — ASGA Pointer

@AGENTS.md

- Canonical governance rules: [AGENTS.md](AGENTS.md) and [asga.policy.json](asga.policy.json).
""",
    ),
    "gemini": (
        "GEMINI.md",
        """# Gemini Workspace Context — ASGA Pointer

@./AGENTS.md

- Canonical governance rules: [AGENTS.md](AGENTS.md) and [asga.policy.json](asga.policy.json).
""",
    ),
    "copilot": (
        ".github/copilot-instructions.md",
        """# Copilot Instructions — ASGA Pointer

- Canonical governance rules: [AGENTS.md](../AGENTS.md) and [asga.policy.json](../asga.policy.json).
""",
    ),
    "cursor": (
        ".cursor/rules/asga.mdc",
        """---
description: Agentic Sovereign Governance Architecture (ASGA) workspace pointer
alwaysApply: true
---

# Cursor ASGA Pointer

- Canonical governance rules: [AGENTS.md](../../AGENTS.md) and [asga.policy.json](../../asga.policy.json).
""",
    ),
}

SUPPORTED_HARNESSES = ("codex", "claude", "copilot", "gemini", "cursor")


def _parse_harnesses(raw: str) -> list[str]:
    tokens = [part.strip().lower() for part in raw.split(",") if part.strip()]
    if not tokens or "all" in tokens:
        return list(SUPPORTED_HARNESSES)
    unknown = sorted(set(tokens) - set(SUPPORTED_HARNESSES))
    if unknown:
        raise ValueError(
            f"unknown harness(es) {unknown}; choose 'all' or comma-separated from {SUPPORTED_HARNESSES}"
        )
    return tokens


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, required=True, help="Target repository root")
    parser.add_argument(
        "--harnesses",
        default="all",
        help="Target agent harnesses: 'all' (default) or comma-separated from codex,claude,copilot,gemini,cursor",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview files without writing")
    args = parser.parse_args(argv)

    try:
        selected = _parse_harnesses(args.harnesses)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    root = args.target.expanduser().resolve()
    if not root.is_dir():
        print(f"ERROR: target directory does not exist: {root}", file=sys.stderr)
        return 1

    governed_docs = ["AGENTS.md"]
    required_tokens: dict[str, list[str]] = {
        "AGENTS.md": ["asga.policy.json", "us-east-1"],
    }
    pointer_files: list[tuple[Path, str]] = [
        (root / "AGENTS.md", STARTER_AGENTS_MD),
    ]
    for harness in selected:
        if harness == "codex":
            continue
        rel_path, body = HARNESS_POINTER_TEMPLATES[harness]
        governed_docs.append(rel_path)
        required_tokens[rel_path] = ["AGENTS.md", "asga.policy.json"]
        pointer_files.append((root / rel_path, body))

    policy_payload = dict(
        STARTER_POLICY,
        governed_docs=governed_docs,
        required_doc_tokens=required_tokens,
    )
    planned: list[tuple[Path, str]] = [
        (root / "asga.policy.json", json.dumps(policy_payload, indent=2) + "\n"),
        *pointer_files,
    ]

    for path, content in planned:
        rel = path.relative_to(root)
        if path.exists():
            print(f"SKIP (exists): {rel}")
            continue
        if args.dry_run:
            print(f"WOULD CREATE:  {rel} ({len(content)} bytes)")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            print(f"CREATED:       {rel}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
