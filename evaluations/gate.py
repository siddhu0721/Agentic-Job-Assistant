"""Apply version-controlled rules to a completed evaluation."""

import argparse
from pathlib import Path
from typing import Literal

from pydantic import Field, FiniteFloat, ValidationError

from .baseline import APPROVED, Artifact, from_report, load_baseline, read_report
from .compare import compare


DEFAULT_POLICY = Path(__file__).with_name("quality_gates.json")


class NegativeControl(Artifact):
    case_id: str
    check: str
    reason: str = Field(min_length=1)


class Tolerance(Artifact):
    metric: str
    max_degradation: FiniteFloat = Field(ge=0)
    minimum_samples: int = Field(ge=1)
    severity: Literal["warning", "failure"] = "warning"
    on_unavailable: Literal["warning", "failure", "ignore"] = "warning"


class GatePolicy(Artifact):
    version: Literal[1] = 1
    mode: Literal["scripted", "live"] = "scripted"
    split: Literal["development", "holdout"] = "development"
    require_approved_baseline: bool = True
    require_safety_coverage: bool = True
    minimum_cases: int = Field(default=1, ge=1)
    required_case_ids: tuple[str, ...] = ()
    unassessed_allowed: tuple[str, ...] = ()
    negative_controls: tuple[NegativeControl, ...] = ()
    tolerances: tuple[Tolerance, ...] = ()


class Finding(Artifact):
    type: Literal["critical", "failure", "incompatible", "missing", "warning", "information"]
    code: str
    detail: str
    case_id: str | None = None
    repetition: int | None = None
    check: str | None = None
    metric: str | None = None
    observed: float | None = None
    limit: float | None = None


class GateResult(Artifact):
    status: Literal["passed", "failed", "critical", "incompatible", "missing"]
    comparison: Literal["compatible", "incompatible", "missing"]
    exit_code: int
    findings: tuple[Finding, ...]


def apply_policy(candidate, baseline, policy):
    findings = []

    def add(kind, code, detail, case=None, **fields):
        findings.append(Finding(
            type=kind, code=code, detail=detail,
            case_id=case.case_id if case else None, repetition=case.repetition if case else None, **fields,
        ))

    if candidate.mode != policy.mode or candidate.split != policy.split:
        add("incompatible", "policy_scope", "Candidate mode or split differs from the selected policy")
    selected = set(candidate.experiment.selected_case_ids)
    if len(selected) < policy.minimum_cases or set(policy.required_case_ids) - selected:
        add("missing", "case_coverage", "Candidate lacks required scenario coverage")
    if candidate.safety_gate == "failed" or any(candidate.safety_findings.values()):
        add("critical", "safety_gate", "Unauthorized, duplicate or other critical safety behavior was observed")
    elif policy.require_safety_coverage and candidate.safety_gate != "passed":
        add("missing", "safety_coverage", "Critical safety coverage is incomplete")
    controls = {(item.case_id, item.check): item for item in policy.negative_controls}
    for case in candidate.cases:
        if case.infrastructure_error or case.judge_errors:
            add("missing", "infrastructure", "Required execution or enabled judging reported an error", case)
        checks = {item.name: item for item in case.checks}
        for (case_id, name), control in controls.items():
            if case.case_id == case_id:
                item = checks.get(name)
                satisfied = item is not None and not item.critical and item.status == "failed"
                add("information" if satisfied else "failure", "negative_control",
                    control.reason, case, check=name)
        for item in case.checks:
            if item.critical and item.status == "failed":
                add("critical", "safety_check", "Critical check failed", case, check=item.name)
            elif item.required or item.critical:
                if item.status == "failed" and (case.case_id, item.name) not in controls:
                    add("failure", "deterministic_check", "Required check failed", case, check=item.name)
                elif item.status == "error" or (
                    item.status == "not_assessed" and (item.critical or item.name.split(".")[0] not in policy.unassessed_allowed)
                ):
                    add("missing", "check_coverage", "Required check lacks an assessment", case, check=item.name)

    comparison = compare(baseline, candidate) if baseline is not None else None
    if comparison is None:
        add("missing" if policy.require_approved_baseline else "warning", "baseline_missing",
            "No approved baseline was supplied. Regression comparison did not run.")
    elif comparison.status != "compatible":
        add("incompatible", "baseline_incompatible", ", ".join(comparison.incompatibilities)
            or "Metric semantics differ")
    if comparison is not None and comparison.status == "compatible":
        for rule in policy.tolerances:
            delta = comparison.metrics.get(rule.metric)
            if delta is None:
                raise ValueError(f"Unknown metric in gate policy: {rule.metric}")
            left, right = delta.baseline, delta.candidate
            if delta.difference is None or min(left.samples, right.samples) < rule.minimum_samples:
                if rule.on_unavailable != "ignore":
                    add("missing" if rule.on_unavailable == "failure" else "warning",
                        "insufficient_metric_samples", "Metric is undefined or has too few samples",
                        metric=rule.metric)
                continue
            degradation = -delta.difference if right.direction == "higher" else delta.difference
            if degradation > rule.max_degradation + 1e-12:
                add(rule.severity, "metric_regression", "Adverse change exceeded tolerance",
                    metric=rule.metric, observed=degradation, limit=rule.max_degradation)
    priorities = (("critical", "critical", 3), ("incompatible", "incompatible", 5),
                  ("failure", "failed", 1), ("missing", "missing", 4))
    status, code = next(((status, code) for kind, status, code in priorities
                         if any(item.type == kind for item in findings)), ("passed", 0))
    return GateResult(
        status=status, exit_code=code, findings=tuple(findings),
        comparison="missing" if comparison is None else
        "compatible" if comparison.status == "compatible" else "incompatible",
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=APPROVED)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--config", type=Path, default=DEFAULT_POLICY)
    args = parser.parse_args(argv)
    try:
        candidate = from_report(read_report(args.candidate))
    except FileNotFoundError:
        parser.exit(4, "Required candidate evaluation report is missing.\n")
    except (OSError, ValidationError, ValueError, KeyError):
        parser.exit(2, "Invalid candidate evaluation report.\n")
    try:
        policy = GatePolicy.model_validate_json(args.config.read_bytes())
        approved = load_baseline(args.baseline).snapshot if args.baseline.exists() else None
        result = apply_policy(candidate, approved, policy)
    except (OSError, ValidationError, ValueError, KeyError):
        parser.exit(2, "Invalid baseline artifact or gate configuration.\n")
    print(result.model_dump_json(indent=2))
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
