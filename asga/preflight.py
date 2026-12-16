"""Layer 2: Fail-Closed Preflight Gate with Prospective Cutoffs & Explicit Overrides.

Validates change/experiment plans *before* expensive compute, staging rollouts,
or production actions occur. Historical plans created before the prospective
cutoff remain reproducible without rewriting history.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .policy import SovereignPolicy, finite_number, nonempty_str, parse_iso_date


def lookup_dot_path(mapping: Mapping[str, Any], dot_path: str) -> tuple[bool, Any]:
    """Resolve a dot-separated field path inside nested mappings."""
    current: Any = mapping
    for part in dot_path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return False, None
        current = current[part]
    return True, current


def _exact_match(actual: Any, expected: Any) -> bool:
    if isinstance(actual, bool) != isinstance(expected, bool):
        return False
    return actual == expected


def _evaluate_declarative_plan_rules(
    plan: Mapping[str, Any],
    service: str,
    policy: SovereignPolicy,
    *,
    prospective: bool,
) -> None:
    for rule in policy.plan_rules:
        field_path = nonempty_str(rule.get("field"))
        if field_path is None:
            raise ValueError("invalid policy.plan_rules entry: missing 'field'")
        scope = nonempty_str(rule.get("scope")) or "always"
        if scope not in ("always", "prospective"):
            raise ValueError(f"invalid scope {scope!r} on plan_rule {field_path!r}")
        if scope == "prospective" and not prospective:
            continue

        override_key = nonempty_str(rule.get("override_field"))
        if override_key is not None:
            found_override, override_val = lookup_dot_path(plan, override_key)
            if found_override and nonempty_str(override_val) is not None:
                continue

        found, value = lookup_dot_path(plan, field_path)
        required = rule.get("required", True)
        if not found:
            if required:
                raise ValueError(f"{service}: required field {field_path!r} is missing")
            continue

        expected_type = nonempty_str(rule.get("type"))
        if expected_type is not None:
            if expected_type == "bool" and not isinstance(value, bool):
                raise ValueError(f"{service}: {field_path} must be a boolean")
            if expected_type == "int" and (isinstance(value, bool) or not isinstance(value, int)):
                raise ValueError(f"{service}: {field_path} must be an integer")
            if expected_type == "number" and finite_number(value) is None:
                raise ValueError(f"{service}: {field_path} must be a finite number")
            if expected_type == "str" and nonempty_str(value) is None:
                raise ValueError(f"{service}: {field_path} must be a non-empty string")
            if expected_type == "list" and (not isinstance(value, list) or not value):
                raise ValueError(f"{service}: {field_path} must be a non-empty list")

        if "equals" in rule and not _exact_match(value, rule["equals"]):
            raise ValueError(
                f"{service}: {field_path}={value!r} must equal {rule['equals']!r}"
            )

        if "enum" in rule:
            allowed_vals = rule["enum"]
            if not isinstance(allowed_vals, list) or not any(_exact_match(value, item) for item in allowed_vals):
                raise ValueError(
                    f"{service}: {field_path}={value!r} must be one of {allowed_vals!r}"
                )

        if "min" in rule or "max" in rule:
            num = finite_number(value)
            if num is None:
                raise ValueError(f"{service}: {field_path}={value!r} must be a finite number")
            min_bound = finite_number(rule.get("min")) if "min" in rule else None
            max_bound = finite_number(rule.get("max")) if "max" in rule else None
            if min_bound is not None and num < min_bound:
                raise ValueError(
                    f"{service}: {field_path}={num} is below minimum {min_bound}"
                )
            if max_bound is not None and num > max_bound:
                raise ValueError(
                    f"{service}: {field_path}={num} exceeds maximum {max_bound}"
                )


def validate_change_preflight(
    plan: Mapping[str, Any],
    policy: SovereignPolicy,
    *,
    historical_replay: bool = False,
    allow_legacy_canary: bool = False,
) -> dict[str, Any]:
    """Validate a change/rollout plan against canonical SovereignPolicy."""
    if not isinstance(plan, Mapping):
        raise ValueError("plan must be a JSON object / mapping")

    service = nonempty_str(plan.get("service"))
    if service is None:
        raise ValueError("plan.service must be a non-empty string")

    plan_date = parse_iso_date(plan.get("created_date"))
    if plan_date is None and not historical_replay:
        raise ValueError(
            f"{service}: plan.created_date must be a valid YYYY-MM-DD ISO date "
            "(or pass --historical-replay for undated legacy fixtures)"
        )
    prospective = (not historical_replay) and policy.is_prospective_plan_date(plan_date)

    report: dict[str, Any] = {
        "service": service,
        "plan_date": plan_date,
        "prospective_policy": prospective,
        "execution_mode": "declarative_custom",
    }

    if policy.enforce_rollout_preset:
        regions = plan.get("regions")
        if not isinstance(regions, list) or not regions or any(nonempty_str(r) is None for r in regions):
            raise ValueError("plan.regions must be a non-empty list of region strings")
        normalized_regions = [str(r).strip() for r in regions]
        disallowed_regions = sorted(set(normalized_regions) - set(policy.allowed_regions))
        if disallowed_regions:
            raise ValueError(
                f"{service}: regions {disallowed_regions} are outside allowed_regions "
                f"{list(policy.allowed_regions)}"
            )

        rollback_strategy = nonempty_str(plan.get("rollback_strategy"))
        if rollback_strategy not in ("automated_instant", "blue_green_drain"):
            if not historical_replay:
                raise ValueError(
                    f"{service}: rollback_strategy must be 'automated_instant' or "
                    f"'blue_green_drain' (got {plan.get('rollback_strategy')!r})"
                )

        canary_pct = plan.get("canary_traffic_pct")
        if not isinstance(canary_pct, int) or isinstance(canary_pct, bool) or not (1 <= canary_pct <= 100):
            raise ValueError(f"{service}: canary_traffic_pct must be an integer in 1..100")

        canary_override = nonempty_str(plan.get("canary_override_authorization"))
        if (
            prospective
            and not allow_legacy_canary
            and canary_override is None
            and canary_pct > policy.max_canary_traffic_pct
        ):
            raise ValueError(
                f"{service}: prospective policy caps initial canary_traffic_pct at "
                f"{policy.max_canary_traffic_pct}% (got {canary_pct}%; pass --legacy-canary "
                "or set canary_override_authorization with explicit human approval)"
            )

        soak_minutes = plan.get("soak_minutes")
        if not isinstance(soak_minutes, int) or isinstance(soak_minutes, bool) or soak_minutes < 0:
            raise ValueError(f"{service}: soak_minutes must be a non-negative integer")
        soak_override = nonempty_str(plan.get("soak_override_authorization"))
        if prospective and soak_override is None and soak_minutes < policy.min_soak_minutes:
            raise ValueError(
                f"{service}: prospective policy requires soak_minutes >= {policy.min_soak_minutes} "
                f"(got {soak_minutes}; set soak_override_authorization for emergency hotfixes)"
            )

        slo_gates = plan.get("slo_gates")
        if not isinstance(slo_gates, Mapping):
            raise ValueError(f"{service}: slo_gates mapping is required")
        p95_ms = finite_number(slo_gates.get("max_p95_latency_ms"))
        err_rate = finite_number(slo_gates.get("max_error_rate"))
        if p95_ms is None or not (0.0 < p95_ms <= policy.max_p95_latency_ms):
            raise ValueError(
                f"{service}: slo_gates.max_p95_latency_ms must be a finite number in "
                f"(0, {policy.max_p95_latency_ms}] (got {slo_gates.get('max_p95_latency_ms')!r})"
            )
        if err_rate is None or not (0.0 <= err_rate <= policy.max_error_rate):
            raise ValueError(
                f"{service}: slo_gates.max_error_rate must be a finite number in "
                f"[0, {policy.max_error_rate}] (got {slo_gates.get('max_error_rate')!r})"
            )

        report.update(
            regions=normalized_regions,
            canary_traffic_pct=canary_pct,
            soak_minutes=soak_minutes,
            execution_mode="staged_multi_region" if len(normalized_regions) > 1 else "single_region",
        )

    if not historical_replay:
        _evaluate_declarative_plan_rules(plan, service, policy, prospective=prospective)

    return report
