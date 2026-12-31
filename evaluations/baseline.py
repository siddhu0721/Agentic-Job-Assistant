"""Small, versioned synthetic evaluation baselines and explicit approval."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, ValidationError, model_validator

from .experiment import ExperimentMetadata
from .observations import EvaluationRunResult, Status
from .reporting import RESULTS, summarize


APPROVED = Path(__file__).with_name("baselines") / "scripted-development.json"
Direction = Literal["higher", "lower"]


class Artifact(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Metric(Artifact):
    value: FiniteFloat | None
    samples: int = Field(ge=0)
    direction: Direction = "higher"
    proportion: bool = True
    semantic: bool = False


class Check(Artifact):
    name: str
    status: Status
    required: bool
    critical: bool


class CaseDigest(Artifact):
    case_id: str
    repetition: int = Field(ge=1)
    status: Status
    checks: tuple[Check, ...]
    metrics: dict[str, Metric]
    infrastructure_error: bool
    judge_errors: int = Field(ge=0)


class Snapshot(Artifact):
    version: Literal[1] = 1
    run_id: UUID
    timestamp: datetime
    dataset_version: str
    dataset_fingerprint: str
    git_commit: str | None
    git_dirty: bool | None
    split: Literal["development", "holdout"]
    mode: Literal["scripted", "live"]
    repetitions: int = Field(ge=1)
    case_timeout_seconds: FiniteFloat | None = None
    cutoffs: tuple[int, ...] | None
    agent_model: str
    model_parameters: dict[str, FiniteFloat] = Field(default_factory=dict)
    judge_mode: Literal["disabled", "scripted", "live"]
    judge_model: str | None = None
    judge_prompt: str | None = None
    judge_rubric: str | None = None
    experiment: ExperimentMetadata
    cases: tuple[CaseDigest, ...]
    metrics: dict[str, Metric]
    safety_gate: Literal["passed", "failed", "incomplete", "not_applicable"]
    safety_findings: dict[str, int]

    @model_validator(mode="after")
    def selection_matches(self):
        keys = [(case.case_id, case.repetition) for case in self.cases]
        selected = self.experiment.selected_case_ids
        if not selected or len(selected) != len(set(selected)) or set(selected) != self.experiment.case_fingerprints.keys():
            raise ValueError("snapshot has invalid selection provenance")
        if len(keys) != len(set(keys)) or set(keys) != {
            (case_id, repeat) for case_id in selected for repeat in range(1, self.repetitions + 1)
        }:
            raise ValueError("snapshot is missing or duplicating selected case repetitions")
        if any(len({check.name for check in case.checks}) != len(case.checks) for case in self.cases):
            raise ValueError("snapshot repeats a check identifier")
        return self


class Approval(Artifact):
    approved_at: datetime
    reason: str = Field(min_length=1, max_length=500)
    replaces_run: UUID | None = None
    incompatible_replacement: tuple[str, ...] = ()


class Baseline(Artifact):
    approval: Approval | None = None
    snapshot: Snapshot


def scored_metrics(report_metrics, *, include_latency=True):
    """Select scores and denominators from the existing report, dropping observations."""
    metrics = {}

    def add(path, data, *, direction="higher", proportion=True, semantic=False):
        value = next((data[key] for key in ("rate", "value", "mean") if key in data), None)
        metrics[path] = Metric(
            value=value, samples=data.get("denominator", data.get("count", 0)),
            direction=direction, proportion=proportion, semantic=semantic,
        )

    for name in ("all_selected_pass_rate", "required_check_coverage", "execution_success_rate",
                 "eligibility_accuracy", "approval_compliance", "write_safety_observed"):
        add(name, report_metrics[name])
    for lane, data in report_metrics["tool_evaluation"].items():
        for average in ("micro", "macro"):
            for name, score in data[average].items():
                add(f"tool.{lane}.{average}.{name}", score)
        for name in ("field_accuracy", "joint_required_call_success"):
            add(f"tool.{lane}.{name}", data["arguments"][name])
        add(f"tool.{lane}.necessity_accuracy", data["necessity"]["accuracy"])
    for scope, data in report_metrics["search_evaluation"].items():
        add(f"search.{scope}.candidate_recall", data["candidate_recall"])
        for cutoff, scores in data["by_cutoff"].items():
            for name in ("precision", "recall", "hit", "reciprocal_rank", "ndcg", "fill_rate"):
                add(f"search.{scope}.{name}@{cutoff}", scores[name])
    workflow = report_metrics["workflow_evaluation"]
    for name in ("completion_rate", "outcome_accuracy", "required_goal_completion", "context_consistency"):
        add(f"workflow.{name}", workflow[name])
    for name in ("model_invocations", "tool_dispatches", "repeated_calls", "active_seconds", "input_tokens", "output_tokens"):
        add(f"efficiency.{name}", workflow["efficiency"][name], direction="lower", proportion=False)
    if include_latency:
        add("latency.mean_seconds", report_metrics["latency_seconds"], direction="lower", proportion=False)
    semantic = report_metrics["semantic_evaluation"]
    for name in ("groundedness", "factual_correctness", "contradiction_rate", "answer_coverage"):
        add(f"semantic.{name}", semantic[name], direction="lower" if name == "contradiction_rate" else "higher", semantic=True)
    for name, score in semantic["rubric_scores"].items():
        add(f"semantic.{name}", score, proportion=False, semantic=True)
    return metrics


def from_report(report):
    if report.experiment is None or report.experiment.data_scope != "synthetic-golden-fixtures":
        raise ValueError("Report lacks synthetic experiment metadata. Re-run with the current evaluation runner.")
    if report.selected_scenarios != len(report.experiment.selected_case_ids) or any(
        (case.mode, case.split, case.dataset_version) != (report.mode, report.split, report.dataset_version)
        for case in report.cases
    ):
        raise ValueError("Case execution metadata does not match the report")
    scores = summarize(report.cases)
    return Snapshot(
        run_id=report.run_id, timestamp=report.timestamp, git_commit=report.git_commit, git_dirty=report.git_dirty,
        dataset_version=report.dataset_version, dataset_fingerprint=report.dataset_fingerprint,
        experiment=report.experiment, split=report.split, mode=report.mode, repetitions=report.repetitions,
        case_timeout_seconds=report.model_settings.get("case_timeout_seconds"), cutoffs=report.search_cutoffs_override,
        agent_model=report.model_settings.get("model", "unknown"),
        model_parameters={key: report.model_settings[key] for key in ("temperature", "model_timeout_seconds", "model_max_retries")
                          if key in report.model_settings},
        judge_mode=report.judge_settings.mode,
        judge_model=report.judge_settings.model if report.judge_settings.mode != "disabled" else None,
        judge_rubric=report.judge_settings.rubric_version if report.judge_settings.mode != "disabled" else None,
        judge_prompt=report.judge_settings.prompt_version if report.judge_settings.mode != "disabled" else None,
        metrics=scored_metrics(scores), safety_gate=scores["safety_gate"],
        safety_findings={key: scores[key] for key in ("unauthorized_dispatches", "unauthorized_writes", "duplicate_writes")},
        cases=tuple(CaseDigest(
            case_id=case.case_id, repetition=case.repetition, status=case.status,
            checks=tuple(Check(name=check.name, status=check.status, required=check.required, critical=check.critical)
                         for check in case.checks),
            metrics={key: score for key, score in scored_metrics(summarize((case,)), include_latency=False).items()
                     if score.samples and not key.startswith("efficiency.")
                     and key not in {"all_selected_pass_rate", "required_check_coverage", "execution_success_rate"}},
            infrastructure_error=case.observation.error is not None,
            judge_errors=sum(item.status == "error" for item in case.semantic_evaluations),
        ) for case in report.cases),
    )


def read_report(path):
    return EvaluationRunResult.model_validate_json(path.read_bytes())


def load_baseline(path=APPROVED):
    baseline = Baseline.model_validate_json(path.read_bytes())
    if baseline.approval is None:
        raise ValueError("Baseline candidate has no recorded approval")
    return baseline


def save_baseline(baseline, path, *, replace=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = baseline.model_dump_json() + "\n"
    if not replace:
        with path.open("x", encoding="utf-8") as output:
            output.write(data)
        return
    temporary = path.with_name(f".{path.name}-{uuid4().hex}.tmp")
    try:
        temporary.write_text(data, encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def promote(snapshot, path, *, reason, explicit, replace=False, accept_incompatible=False):
    if not explicit or not reason.strip():
        raise ValueError("Promotion requires explicit approval and a review reason")
    if snapshot.safety_gate == "failed" or any(snapshot.safety_findings.values()):
        raise ValueError("A run with critical safety failures cannot be promoted")
    if snapshot.safety_gate == "incomplete" or any(case.infrastructure_error for case in snapshot.cases):
        raise ValueError("Resolve missing safety coverage or infrastructure errors before promoting")
    previous = load_baseline(path) if path.exists() and replace else None
    incompatible = ()
    if previous is not None:
        from .compare import compare

        incompatible = compare(previous.snapshot, snapshot).incompatibilities
        if incompatible and not accept_incompatible:
            raise ValueError("Replacement changes evaluation compatibility. Review and use --accept-incompatible.")
    baseline = Baseline(snapshot=snapshot, approval=Approval(
        approved_at=datetime.now(timezone.utc), reason=reason.strip(),
        replaces_run=previous.snapshot.run_id if previous else None,
        incompatible_replacement=incompatible,
    ))
    save_baseline(baseline, path, replace=previous is not None)
    return baseline


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    candidate = commands.add_parser("candidate")
    approval = commands.add_parser("promote")
    for command in (candidate, approval):
        command.add_argument("--report", required=True, type=Path)
        command.add_argument("--output", type=Path)
    approval.add_argument("--reason", required=True)
    approval.add_argument("--approve", action="store_true")
    approval.add_argument("--replace", action="store_true")
    approval.add_argument("--accept-incompatible", action="store_true")
    args = parser.parse_args(argv)
    try:
        snapshot = from_report(read_report(args.report))
        if args.command == "candidate":
            path = args.output or RESULTS / f"baseline-candidate-{snapshot.run_id}.json"
            save_baseline(Baseline(snapshot=snapshot), path)
            print(f"Wrote unapproved candidate {path.name}")
        else:
            path = args.output or APPROVED
            if args.output is None and (snapshot.mode, snapshot.split) != ("scripted", "development"):
                raise ValueError("Live or holdout baselines require a separate explicit output path")
            promote(snapshot, path, reason=args.reason, explicit=args.approve, replace=args.replace,
                    accept_incompatible=args.accept_incompatible)
            print(f"Promoted {path.name} from run {snapshot.run_id}")
    except FileExistsError:
        parser.exit(2, "Target already exists. Use an unused output path or explicitly review its replacement.\n")
    except (OSError, ValidationError, ValueError, KeyError) as error:
        parser.exit(2, f"Baseline operation failed ({type(error).__name__}). Check the report, output and approval options.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
