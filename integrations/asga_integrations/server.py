"""Read-only stdio MCP adapter; the operator chooses every file at startup."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from asga.budget import campaign_summary
from asga.diagnostics import explain
from asga.policy import SovereignPolicy, check_governance_conformance
from asga.preflight import validate_change_preflight
from asga.release_gate import validate_release_manifest


def create_server(root: Path, plan: Path | None, manifest: Path | None, state: Path | None) -> FastMCP:
    root = root.resolve(strict=True)
    server = FastMCP("ASGA")

    def local(path: Path) -> Path:
        target = (root / path).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            raise ValueError("Expected a regular file in the configured repository")
        return target

    def policy() -> SovereignPolicy:
        return SovereignPolicy.from_json(local(Path("asga.policy.json")))

    @server.tool()
    def asga_get_policy() -> dict[str, Any]:
        """Read the effective repository policy."""
        return asdict(policy())

    @server.tool()
    def asga_check_governance() -> dict[str, Any]:
        """Check policy, documents and configured skill lock."""
        issues = check_governance_conformance(root, policy())
        return {"ok": not issues, "issues": issues}

    @server.tool()
    def asga_explain_violation(code: str) -> dict[str, str]:
        """Look up a gate diagnostic identifier."""
        return explain(code)

    if plan is not None:
        @server.tool()
        def asga_preflight() -> dict[str, Any]:
            """Check the configured plan without overrides."""
            try:
                report = validate_change_preflight(json.loads(local(plan).read_text(encoding="utf-8")), policy())
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True, "report": report}

    if manifest is not None:
        @server.tool()
        def asga_check_release() -> dict[str, Any]:
            """Validate configured release evidence, never authorize a release."""
            active = policy()
            if active.release_evidence and active.release_evidence.sigstore:
                raise ValueError("Sigstore policies require the offline CLI verifier, not MCP")
            issues = validate_release_manifest(local(manifest), active)
            return {"ok": not issues, "issues": issues}

    if state is not None:
        @server.tool()
        def asga_get_budget() -> dict[str, Any]:
            """Inspect campaign totals without returning branch notes."""
            summary = campaign_summary(json.loads(local(state).read_text(encoding="utf-8")))
            return {key: summary[key] for key in ("status", "active_elapsed_seconds", "remaining_wall_seconds")}

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    for name in ("plan", "manifest", "state"):
        parser.add_argument(f"--{name}", type=Path)
    args = parser.parse_args()
    create_server(args.root, args.plan, args.manifest, args.state).run(transport="stdio")
