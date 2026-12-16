"""Enhancement 6: Bounded Unattended Loop Budget & Circuit-Breaker Controller.

Enforces calibrated autonomy when coding agents execute multi-step background
campaigns (e.g., module-by-module type migrations, dependency upgrades, or test
repairs):
- Hard iteration caps per branch (`max_iterations`).
- Single-retry circuit breaker per deterministic stage (`max_retries_per_stage = 1`)
  so failing commands transition to `blocked` instead of burning tokens in retry storms.
- Pause-aware active wall-clock budget (`max_wall_minutes`).
- Independent healthy branches continue when one branch blocks.
- Terminal success stops at `awaiting_human_approval` — deployment is never a graph node.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any

from .policy import nonempty_str


STAGES = ("plan", "preflight", "execute", "verify", "writeback")
TERMINAL_STATES = ("awaiting_human_approval", "blocked", "budget_exhausted")
_SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_now(now_dt: datetime | None = None) -> str:
    return (now_dt or _utc_now()).isoformat()


@contextmanager
def _locked_state_file(state_path: Path):
    lock_path = state_path.with_suffix(state_path.suffix + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a", encoding="utf-8") as lock_handle:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def active_elapsed_seconds(state: dict[str, Any], *, now_dt: datetime | None = None) -> float:
    current = now_dt or _utc_now()
    created = datetime.fromisoformat(state["created_at"])
    paused_total = float(state.get("paused_seconds_accumulated", 0.0))
    if state.get("paused") and state.get("paused_at"):
        paused_since = datetime.fromisoformat(state["paused_at"])
        paused_total += max(0.0, (current - paused_since).total_seconds())
    return max(0.0, (current - created).total_seconds() - paused_total)


def init_campaign(
    state_path: Path,
    *,
    campaign_name: str,
    branches: list[str],
    max_iterations: int = 10,
    max_retries_per_stage: int = 1,
    max_wall_minutes: int = 60,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Create a new bounded unattended campaign ledger (fails if file already exists)."""
    clean_name = nonempty_str(campaign_name)
    if clean_name is None or not _SLUG_RE.fullmatch(clean_name):
        raise ValueError(f"invalid campaign_name {campaign_name!r}")
    if not branches or len(set(branches)) != len(branches):
        raise ValueError("branches must be a non-empty list of distinct branch names")
    for branch in branches:
        if not _SLUG_RE.fullmatch(branch):
            raise ValueError(f"invalid branch identifier {branch!r}")
    if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in (max_iterations, max_retries_per_stage, max_wall_minutes)):
        raise ValueError("budget limits must be non-negative integers")
    if max_iterations < 1 or max_wall_minutes < 1:
        raise ValueError("max_iterations and max_wall_minutes must be >= 1")

    ts = _iso_now(now_dt)
    state: dict[str, Any] = {
        "schema_version": 1,
        "campaign_name": clean_name,
        "authorization": "bounded_unattended_work_only",
        "deployment_authority": "human_only_outside_loop",
        "created_at": ts,
        "updated_at": ts,
        "paused": False,
        "paused_at": None,
        "paused_seconds_accumulated": 0.0,
        "budget": {
            "max_iterations": max_iterations,
            "max_retries_per_stage": max_retries_per_stage,
            "max_wall_minutes": max_wall_minutes,
        },
        "branches": {
            branch: {
                "stage": "plan",
                "iterations_completed": 0,
                "stage_failures": {},
                "reason": "Initialized; awaiting iteration 1 plan",
            }
            for branch in branches
        },
        "events": [
            {"at": ts, "branch": "*", "action": "init", "detail": f"Initialized {len(branches)} branch(es)"}
        ],
    }
    with _locked_state_file(state_path):
        if state_path.exists():
            raise ValueError(f"campaign state already exists (resume instead of overwriting): {state_path}")
        _atomic_write_json(state_path, state)
    return state


def pause_campaign(state_path: Path, *, reason: str, now_dt: datetime | None = None) -> dict[str, Any]:
    clean_reason = nonempty_str(reason)
    if clean_reason is None:
        raise ValueError("pause reason must be non-empty")
    with _locked_state_file(state_path):
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if not state.get("paused"):
            ts = _iso_now(now_dt)
            state["paused"] = True
            state["paused_at"] = ts
            state["updated_at"] = ts
            state["events"].append({"at": ts, "branch": "*", "action": "pause", "detail": clean_reason})
            _atomic_write_json(state_path, state)
        return state


def resume_campaign(state_path: Path, *, reason: str, now_dt: datetime | None = None) -> dict[str, Any]:
    clean_reason = nonempty_str(reason)
    if clean_reason is None:
        raise ValueError("resume reason must be non-empty")
    current = now_dt or _utc_now()
    with _locked_state_file(state_path):
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if state.get("paused"):
            if state.get("paused_at"):
                paused_since = datetime.fromisoformat(state["paused_at"])
                state["paused_seconds_accumulated"] = float(
                    state.get("paused_seconds_accumulated", 0.0)
                ) + max(0.0, (current - paused_since).total_seconds())
            ts = _iso_now(current)
            state["paused"] = False
            state["paused_at"] = None
            state["updated_at"] = ts
            state["events"].append({"at": ts, "branch": "*", "action": "resume", "detail": clean_reason})
            _atomic_write_json(state_path, state)
        return state


def record_stage_outcome(
    state_path: Path,
    *,
    branch: str,
    stage: str,
    outcome: str,
    detail: str,
    converged: bool = False,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Record a deterministic stage outcome and enforce budget / retry circuit breakers."""
    clean_detail = nonempty_str(detail)
    if clean_detail is None:
        raise ValueError("detail must be a non-empty string")
    if stage not in STAGES:
        raise ValueError(f"unknown stage {stage!r}; expected one of {STAGES}")
    if outcome not in ("pass", "fail"):
        raise ValueError("outcome must be 'pass' or 'fail'")

    current = now_dt or _utc_now()
    ts = _iso_now(current)
    with _locked_state_file(state_path):
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if state.get("paused"):
            raise ValueError("campaign is paused; resume before dispatching or recording work")
        branches = state.get("branches", {})
        if branch not in branches:
            raise ValueError(f"unknown branch {branch!r}")
        item = branches[branch]
        if item["stage"] in TERMINAL_STATES:
            raise ValueError(f"branch {branch!r} is already in terminal state {item['stage']!r}")
        if item["stage"] != stage:
            raise ValueError(
                f"invalid stage transition for {branch!r}: expected {item['stage']!r}, got {stage!r}"
            )

        elapsed_min = active_elapsed_seconds(state, now_dt=current) / 60.0
        max_wall = int(state["budget"]["max_wall_minutes"])
        if elapsed_min > max_wall:
            item["stage"] = "budget_exhausted"
            item["reason"] = f"Wall-clock admission window ({max_wall}m) exhausted"
            state["updated_at"] = ts
            state["events"].append({"at": ts, "branch": branch, "action": "wall_budget_exhausted", "detail": item["reason"]})
            _atomic_write_json(state_path, state)
            return state

        if outcome == "fail":
            failures = dict(item.get("stage_failures", {}))
            count = int(failures.get(stage, 0)) + 1
            failures[stage] = count
            item["stage_failures"] = failures
            max_retries = int(state["budget"]["max_retries_per_stage"])
            if count > max_retries:
                item["stage"] = "blocked"
                item["reason"] = (
                    f"Circuit breaker tripped on stage {stage!r} after {count} failure(s) "
                    f"(max_retries_per_stage={max_retries}): {clean_detail}"
                )
                action = "circuit_breaker_blocked"
            else:
                item["reason"] = f"Stage {stage!r} failed ({count}/{max_retries} retry allowance used): {clean_detail}"
                action = "stage_retry_scheduled"
            state["updated_at"] = ts
            state["events"].append({"at": ts, "branch": branch, "action": action, "detail": clean_detail})
            _atomic_write_json(state_path, state)
            return state

        # Stage passed: reset stage failure counter and advance.
        item.get("stage_failures", {}).pop(stage, None)
        idx = STAGES.index(stage)
        if idx < len(STAGES) - 1:
            item["stage"] = STAGES[idx + 1]
            item["reason"] = clean_detail
        else:
            # Completed full iteration ('writeback' passed).
            item["iterations_completed"] = int(item["iterations_completed"]) + 1
            max_iters = int(state["budget"]["max_iterations"])
            if converged:
                item["stage"] = "awaiting_human_approval"
                item["reason"] = f"Converged after {item['iterations_completed']} iteration(s): {clean_detail}"
            elif item["iterations_completed"] >= max_iters:
                item["stage"] = "budget_exhausted"
                item["reason"] = f"Reached max_iterations={max_iters} without convergence: {clean_detail}"
            else:
                item["stage"] = "plan"
                item["stage_failures"] = {}
                item["reason"] = f"Iteration {item['iterations_completed']} complete; ready for next plan"

        state["updated_at"] = ts
        state["events"].append({"at": ts, "branch": branch, "action": f"{stage}:pass", "detail": clean_detail})
        _atomic_write_json(state_path, state)
        return state


def campaign_summary(state: dict[str, Any], *, now_dt: datetime | None = None) -> dict[str, Any]:
    stages = [b["stage"] for b in state["branches"].values()]
    if state.get("paused"):
        overall = "paused"
    elif any(s not in TERMINAL_STATES for s in stages):
        overall = "running"
    elif "blocked" in stages:
        overall = "finished_with_blockers"
    elif "awaiting_human_approval" in stages:
        overall = "awaiting_human_approval"
    else:
        overall = "budget_exhausted"
    elapsed_s = active_elapsed_seconds(state, now_dt=now_dt)
    rem_s = max(0.0, float(state["budget"]["max_wall_minutes"]) * 60.0 - elapsed_s)
    return {
        "campaign_name": state["campaign_name"],
        "status": overall,
        "paused": bool(state.get("paused")),
        "active_elapsed_seconds": round(elapsed_s, 2),
        "remaining_wall_seconds": round(rem_s, 2),
        "budget": state["budget"],
        "branches": state["branches"],
    }
