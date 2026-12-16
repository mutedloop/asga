#!/usr/bin/env python3
"""Simulate a 3-branch unattended strict-nulls refactoring campaign with circuit breakers."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from asga.budget import STAGES, campaign_summary, init_campaign, record_stage_outcome


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        state_file = Path(tmp) / "campaign-state.json"
        init_campaign(
            state_file,
            campaign_name="ts-strict-nulls-2026-q2",
            branches=["billing-service", "notifications-worker", "legacy-xml-parser"],
            max_iterations=3,
            max_retries_per_stage=1,
            max_wall_minutes=45,
        )

        # 1. billing-service converges cleanly on iteration 1.
        for stage in STAGES:
            record_stage_outcome(
                state_file,
                branch="billing-service",
                stage=stage,
                outcome="pass",
                detail=f"{stage} succeeded with 0 type errors",
                converged=(stage == "writeback"),
            )

        # 2. notifications-worker fails 'verify' once (uses 1/1 retry), then succeeds.
        for stage in ("plan", "preflight", "execute"):
            record_stage_outcome(
                state_file, branch="notifications-worker", stage=stage, outcome="pass", detail="ok"
            )
        record_stage_outcome(
            state_file,
            branch="notifications-worker",
            stage="verify",
            outcome="fail",
            detail="1 nullable callback signature mismatch",
        )
        for stage in ("verify", "writeback"):
            record_stage_outcome(
                state_file,
                branch="notifications-worker",
                stage=stage,
                outcome="pass",
                detail="Nullable callback fixed and verified",
                converged=(stage == "writeback"),
            )

        # 3. legacy-xml-parser fails 'verify' twice -> circuit breaker isolates it as 'blocked'.
        for stage in ("plan", "preflight", "execute"):
            record_stage_outcome(
                state_file, branch="legacy-xml-parser", stage=stage, outcome="pass", detail="ok"
            )
        record_stage_outcome(
            state_file, branch="legacy-xml-parser", stage="verify", outcome="fail", detail="DOM type cycle"
        )
        state = record_stage_outcome(
            state_file, branch="legacy-xml-parser", stage="verify", outcome="fail", detail="DOM type cycle persists"
        )

        summary = campaign_summary(state)
        print(json.dumps(summary, indent=2))
        assert summary["status"] == "finished_with_blockers"
        assert summary["branches"]["billing-service"]["stage"] == "awaiting_human_approval"
        assert summary["branches"]["notifications-worker"]["stage"] == "awaiting_human_approval"
        assert summary["branches"]["legacy-xml-parser"]["stage"] == "blocked"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
