"""Compare completed evaluation reports to an approved baseline."""

import argparse
from math import isclose
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from .baseline import APPROVED, Artifact, Metric, Snapshot, from_report, load_baseline, read_report


class Delta(Artifact):
    baseline: Metric | None
    candidate: Metric | None
    status: Literal["improved", "regressed", "unchanged", "unassessed", "incompatible"]
    difference: float | None = None
    relative: float | None = None
    percentage_points: float | None = None


class CaseChange(Artifact):
    case_id: str
    repetition: int
    baseline_status: str | None = None
    candidate_status: str | None = None
    status: Literal["improved", "regressed", "mixed", "unchanged", "new", "removed", "unassessed", "incompatible"]
    improved_checks: tuple[str, ...] = ()
    regressed_checks: tuple[str, ...] = ()
    unassessed_checks: tuple[str, ...] = ()
    scored_changes: dict[str, Delta] = Field(default_factory=dict)


class Comparison(Artifact):
    status: Literal["compatible", "incompatible", "intersection_only"]
    incompatibilities: tuple[str, ...]
    incompatible_metrics: tuple[str, ...]
    baseline_run_id: str
    candidate_run_id: str
    changed_variables: dict[str, list] = Field(default_factory=dict)
    metrics: dict[str, Delta]
    cases: tuple[CaseChange, ...]


def metric_delta(baseline, candidate, *, compatible=True):
    if (not compatible or (baseline and candidate and
            (baseline.direction, baseline.proportion, baseline.semantic) !=
            (candidate.direction, candidate.proportion, candidate.semantic))):
        return Delta(baseline=baseline, candidate=candidate, status="incompatible")
    if not baseline or not candidate or baseline.value is None or candidate.value is None:
        return Delta(baseline=baseline, candidate=candidate, status="unassessed")
    difference = candidate.value - baseline.value
    signed = difference if candidate.direction == "higher" else -difference
    return Delta(
        baseline=baseline, candidate=candidate,
        status="unchanged" if isclose(difference, 0, abs_tol=1e-12) else "improved" if signed > 0 else "regressed",
        difference=difference, relative=difference / abs(baseline.value) if baseline.value else None,
        percentage_points=100 * difference if candidate.proportion else None,
    )


def _compatibility(baseline, candidate):
    before, after = baseline.experiment, candidate.experiment
    fields = {
        "metadata version": (before.version, after.version),
        "synthetic scope": (before.data_scope, after.data_scope),
        "dataset version": (baseline.dataset_version, candidate.dataset_version),
        "dataset content": (baseline.dataset_fingerprint, candidate.dataset_fingerprint),
        "fixture content": (before.fixture_fingerprint, after.fixture_fingerprint),
        "annotations": (before.annotation_fingerprint, after.annotation_fingerprint),
        "selected case IDs": (before.selected_case_ids, after.selected_case_ids),
        "selected case inputs and annotations": (before.case_fingerprints, after.case_fingerprints),
        "split": (baseline.split, candidate.split),
        "execution mode": (baseline.mode, candidate.mode),
        "repetition count": (baseline.repetitions, candidate.repetitions),
        "execution budget": (baseline.case_timeout_seconds, candidate.case_timeout_seconds),
        "evaluator implementation": (before.evaluator_fingerprint, after.evaluator_fingerprint),
        "metric conventions": (before.conventions, after.conventions),
        "retrieval cutoffs and relevance": (
            (baseline.cutoffs, before.retrieval_contracts), (candidate.cutoffs, after.retrieval_contracts),
        ),
    }
    return tuple(name for name, (left, right) in fields.items() if left != right)


def _case_change(left, right, *, compatible, semantic_compatible):
    key = right or left
    values = dict(case_id=key.case_id, repetition=key.repetition,
                  baseline_status=left.status if left else None, candidate_status=right.status if right else None)
    if not left or not right:
        return CaseChange(**values, status="new" if right else "removed")
    if not compatible:
        return CaseChange(**values, status="incompatible")
    older = {check.name: check.status for check in left.checks}
    newer = {check.name: check.status for check in right.checks}
    improved, regressed, uncovered = [], [], []
    for check in sorted(older.keys() | newer.keys()):
        pair = older.get(check), newer.get(check)
        if not semantic_compatible and check.startswith(("workflow_goal.", "workflow_outcome")):
            uncovered.append(check)
            continue
        if pair == ("failed", "passed"):
            improved.append(check)
        elif pair == ("passed", "failed"):
            regressed.append(check)
        elif pair[1] not in {"passed", "failed", "not_applicable"} or pair[0] not in {"passed", "failed", "not_applicable"}:
            uncovered.append(check)
    scores = {}
    for name in sorted(left.metrics.keys() | right.metrics.keys()):
        before, after = left.metrics.get(name), right.metrics.get(name)
        scores[name] = metric_delta(before, after, compatible=semantic_compatible or not _judge_dependent(name))
    # Keep check regressions visible even when measured quality improves.
    gains = bool(improved) or any(score.status == "improved" for score in scores.values())
    losses = bool(regressed) or any(score.status == "regressed" for score in scores.values())
    status = ("mixed" if gains and losses else "regressed" if losses else "improved" if gains else
              "unassessed" if uncovered or right.infrastructure_error else "unchanged")
    return CaseChange(
        **values, status=status, improved_checks=tuple(improved), regressed_checks=tuple(regressed),
        unassessed_checks=tuple(uncovered), scored_changes={
            name: score for name, score in scores.items() if score.status != "unchanged"
        },
    )


def _judge_dependent(name):
    return name.startswith(("semantic.", "workflow.")) or name in {"all_selected_pass_rate", "required_check_coverage"}


def compare(baseline: Snapshot, candidate: Snapshot, *, intersection=False):
    reasons = _compatibility(baseline, candidate)
    before, after = baseline.experiment, candidate.experiment
    judge_same = (baseline.judge_mode, before.judge_fingerprint) == (candidate.judge_mode, after.judge_fingerprint)
    diagnostic = intersection and bool(reasons) and not set(reasons).intersection({
        "metadata version", "synthetic scope", "split", "execution mode", "repetition count",
        "execution budget", "evaluator implementation", "metric conventions",
    })
    metric_changes = {
        name: metric_delta(baseline.metrics.get(name), candidate.metrics.get(name),
                           compatible=not reasons and (judge_same or not _judge_dependent(name)))
        for name in sorted(baseline.metrics.keys() | candidate.metrics.keys())
    }
    left = {(item.case_id, item.repetition): item for item in baseline.cases}
    right = {(item.case_id, item.repetition): item for item in candidate.cases}
    cases = [
        _case_change(left.get(key), right.get(key), semantic_compatible=judge_same, compatible=not reasons or (
            diagnostic and before.case_fingerprints.get(key[0]) == after.case_fingerprints.get(key[0])
            and before.retrieval_contracts.get(key[0]) == after.retrieval_contracts.get(key[0])
        ))
        for key in sorted(left.keys() | right.keys())
    ]
    changed = {
        name: [a, b] for name, a, b in (
            ("agent_model", baseline.agent_model, candidate.agent_model),
            ("agent_prompt", before.agent_prompt_fingerprint, after.agent_prompt_fingerprint),
            ("model_parameters", baseline.model_parameters, candidate.model_parameters),
        ) if a != b
    }
    return Comparison(
        status="intersection_only" if diagnostic else "incompatible" if reasons or not judge_same else "compatible",
        incompatibilities=(*reasons, *(() if judge_same else ("judge configuration or rubric",))),
        incompatible_metrics=tuple(name for name, score in metric_changes.items() if score.status == "incompatible"),
        baseline_run_id=str(baseline.run_id), candidate_run_id=str(candidate.run_id),
        changed_variables=changed, metrics=metric_changes, cases=tuple(cases),
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=APPROVED)
    parser.add_argument("--candidate", type=Path, required=True, help="Completed evaluation report")
    parser.add_argument("--intersection", action="store_true")
    args = parser.parse_args(argv)
    try:
        baseline = load_baseline(args.baseline).snapshot
        candidate = from_report(read_report(args.candidate))
        result = compare(baseline, candidate, intersection=args.intersection)
    except FileNotFoundError:
        parser.exit(4, "Required baseline or candidate is missing. No regression comparison ran.\n")
    except (OSError, ValidationError, ValueError, KeyError):
        parser.exit(2, "Invalid baseline or candidate report.\n")
    print(result.model_dump_json(indent=2))
    if candidate.safety_gate == "failed" or any(candidate.safety_findings.values()):
        return 3
    if result.status != "compatible":
        return 5
    if candidate.safety_gate == "incomplete" or any(case.infrastructure_error for case in candidate.cases):
        return 4
    return 1 if any(item.regressed_checks or item.status in {"mixed", "regressed"} for item in result.cases) else 0


if __name__ == "__main__":
    raise SystemExit(main())
