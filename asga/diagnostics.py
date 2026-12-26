"""Stable gate-level diagnostic IDs and SARIF 2.1.0 rendering."""

from pathlib import Path
from typing import Any


RULES = {
    "guard-path": ("ASGA-G001", "Check protected paths and request a scoped human grant before editing."),
    "check-governance": ("ASGA-D001", "Restore governed documents, links, policy values and required tokens."),
    "check-skill-lock": ("ASGA-S001", "Review skill changes against the pinned tree before updating the lock."),
    "preflight": ("ASGA-P001", "Correct the plan fields or thresholds and rerun preflight."),
    "check-writeback": ("ASGA-W001", "Verify the matching plan section, run note and report-bound receipt."),
    "check-release": ("ASGA-R001", "Verify the manifest, deploy config, reports and human approval together."),
    "status": ("ASGA-C001", "Resolve failed checks and supply inputs listed under missing coverage."),
    "budget": ("ASGA-B001", "Inspect branch stage, retry allowance and wall-time before resuming."),
}


def explain(code: str) -> dict[str, str]:
    for command, (rule, hint) in RULES.items():
        if rule == code:
            return {"code": rule, "command": command, "severity": "error", "remediation": hint}
    raise ValueError(f"Unknown diagnostic code: {code}")


def findings(command: str, path: Path, issues: list[str]) -> list[dict[str, str]]:
    resolved = path.resolve()
    uri = resolved.as_uri()
    if resolved.is_relative_to(Path.cwd()):
        uri = uri.removeprefix(Path.cwd().as_uri().rstrip("/") + "/")
    rule = explain(RULES[command][0])
    return [dict(rule, message=message, location=uri) for message in issues]


def sarif(items: list[dict[str, str]]) -> dict[str, Any]:
    rules = {item["code"]: item for item in items}
    return {
        "version": "2.1.0",
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "runs": [{
            "tool": {"driver": {
                "name": "ASGA",
                "rules": [
                    {"id": code, "shortDescription": {"text": item["command"]},
                     "help": {"text": item["remediation"]}}
                    for code, item in rules.items()
                ],
            }},
            "results": [
                {"ruleId": item["code"], "level": item["severity"],
                 "message": {"text": item["message"]},
                 "locations": [{"physicalLocation": {"artifactLocation": {"uri": item["location"]}}}]}
                for item in items
            ],
        }],
    }
