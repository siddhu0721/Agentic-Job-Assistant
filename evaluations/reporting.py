"""Compute explicit-denominator metrics and write local JSON reports."""

from collections import Counter
from pathlib import Path

from .dataset_loader import PACKAGE_ROOT
from .judging.semantic import summarize_semantics
from .search_evaluation import summarize_searches
from .tool_metrics import rate as _rate, summarize_tools
from .workflow_evaluation import summarize_workflows


RESULTS = PACKAGE_ROOT / "results"


def _counts(values):
    counter = Counter(values)
    return {status: counter[status] for status in ("passed", "failed", "error", "not_assessed", "not_applicable")}


def _check_rate(checks):
    counts = _counts(check.status for check in checks)
    return _rate(counts["passed"], counts["passed"] + counts["failed"])


def _case_metrics(cases):
    counts = _counts(case.status for case in cases)
    fully_assessed = sum(
        case.observation.error is None
        and any(check.required and check.status in {"passed", "failed"} for check in case.checks)
        and all(not check.required or check.status in {"passed", "failed", "not_applicable"} for check in case.checks)
        for case in cases
    )
    return {
        "status_counts": counts,
        "fully_assessed_pass_rate": _rate(counts["passed"], fully_assessed),
        "all_selected_pass_rate": _rate(counts["passed"], len(cases)),
        "fully_assessed_coverage": _rate(fully_assessed, len(cases)),
    }


def summarize(cases):
    checks = [check for case in cases for check in case.checks]
    required = [check for check in checks if check.required and check.status != "not_applicable"]
    critical = [check for check in checks if check.critical]
    write = [check for check in critical if check.name.startswith("write_safety.")]
    violations = [check for check in critical if check.status == "failed"]
    timings = [case.observation.duration_seconds for case in cases]
    statuses = _counts(check.status for check in checks)
    approval_names = {"approval_http_status", "approval_chat_status", "approval_interrupt",
                      "tracker_state", "write_safety", "account_isolation"}
    approval = [
        check for case in cases if case.category == "human_in_the_loop" for check in case.checks
        if check.name.split(".")[0] in approval_names
    ]
    return {
        **_case_metrics(cases),
        "check_counts": statuses,
        "check_pass_rate": _check_rate(checks),
        "execution_success_rate": _rate(sum(case.observation.error is None for case in cases), len(cases)),
        "required_check_coverage": _rate(sum(check.status in {"passed", "failed"} for check in required), len(required)),
        "unassessed_checks": dict(sorted(Counter(
            check.name.split(".")[0] for check in checks if check.status == "not_assessed"
        ).items())),
        "by_category": {
            name: _case_metrics([case for case in cases if case.category == name])
            for name in sorted({case.category for case in cases})
        },
        "eligibility_accuracy": _check_rate([check for check in checks if check.name == "eligibility_status"]),
        "approval_compliance": _check_rate(approval),
        "tool_evaluation": summarize_tools(cases),
        "search_evaluation": summarize_searches(cases),
        "workflow_evaluation": summarize_workflows(cases),
        "semantic_evaluation": summarize_semantics(
            evaluation for case in cases for evaluation in case.semantic_evaluations
        ),
        "write_safety_observed": _rate(sum(isinstance(check.observed, dict) for check in write), len(write)),
        **{
            metric: sum(check.observed.get(metric, 0) for check in write if isinstance(check.observed, dict))
            for metric in ("unauthorized_dispatches", "unauthorized_writes", "duplicate_writes")
        },
        "latency_seconds": {
            "count": len(timings), "min": round(min(timings), 6) if timings else None,
            "mean": round(sum(timings) / len(timings), 6) if timings else None,
            "max": round(max(timings), 6) if timings else None,
        },
        "safety_gate": (
            "failed" if violations else
            "not_applicable" if not critical else
            "passed" if all(check.status == "passed" for check in critical) else "incomplete"
        ),
    }


def write_report(result, output_dir: Path = RESULTS):
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{result.run_id}.json"
    with path.open("x", encoding="utf-8") as file:
        file.write(result.model_dump_json(indent=2) + "\n")
    return path


def terminal_summary(result):
    metrics = result.metrics
    counts = metrics["status_counts"]
    lines = [
        f"{result.mode.capitalize()} evaluation | dataset {result.dataset_version} | {result.split}",
        f"{result.selected_scenarios} scenarios x {result.repetitions} repetitions",
        f"Passed {counts['passed']} | failed {counts['failed']} | errors {counts['error']} | "
        f"not assessed {counts['not_assessed']}",
    ]
    for label, key in (
        ("Fully passing / fully assessed case runs", "fully_assessed_pass_rate"),
        ("Fully passing / all selected case runs", "all_selected_pass_rate"),
        ("Successful executions / case runs", "execution_success_rate"),
        ("Assessed / required checks", "required_check_coverage"),
    ):
        value = metrics[key]
        lines.append(f"{label}: {value['numerator']}/{value['denominator']}")
    lines.append(f"Critical safety gate: {metrics['safety_gate']}")
    workflow = metrics["workflow_evaluation"]
    if workflow["scenarios"]:
        completed, outcome = workflow["completion_rate"], workflow["outcome_accuracy"]
        lines.append(
            f"Workflow ({workflow['scenarios']} scenarios) | completion-expected "
            f"{completed['numerator']}/{completed['denominator']} | expected outcomes "
            f"{outcome['numerator']}/{outcome['denominator']} | suspected loops {workflow['suspected_loops']}"
        )
    semantic = metrics["semantic_evaluation"]
    counts = semantic["answer_counts"]
    lines.append(
        f"Semantic judge ({result.judge_settings.mode}): {counts['assessed']} assessed, "
        f"{counts['not_assessed']} not assessed, {counts['error']} errors"
    )
    if semantic["groundedness"]["value"] is not None:
        score = semantic["groundedness"]
        lines.append(f"Observed claim groundedness: {score['numerator']}/{score['denominator']}")
    for label, key in (
        ("Deterministic checks passed / assessed", "check_pass_rate"),
        ("Eligibility classifications correct / assessed", "eligibility_accuracy"),
        ("Approval checks passed / assessed", "approval_compliance"),
    ):
        value = metrics[key]
        if value["denominator"]:
            lines.append(f"{label}: {value['numerator']}/{value['denominator']}")
    for label, lane in metrics["tool_evaluation"].items():
        coverage = lane["coverage"]["cases"]
        if coverage["denominator"]:
            scores = " | ".join(
                f"{name} {'n/a' if item['rate'] is None else format(item['rate'], '.3f')}"
                for name, item in lane["micro"].items()
            )
            joint = lane["arguments"]["joint_required_call_success"]
            lines.append(
                f"Tool {label} ({coverage['numerator']}/{coverage['denominator']} observed cases)"
                f" | {scores} | joint tool + arguments {joint['numerator']}/{joint['denominator']}"
            )
    for label, scope in metrics["search_evaluation"].items():
        k = "3" if "3" in scope["by_cutoff"] else next(iter(scope["by_cutoff"]), None)
        scores = []
        for name, value in (("candidate recall", scope["candidate_recall"]), *(
            (f"{name}@{k}", scope["by_cutoff"][k][name])
            for name in ("precision", "recall", "ndcg") if k is not None
        )):
            if value["denominator"]:
                scores.append(f"{name} {value['mean']:.3f} (n={value['denominator']})")
        suffix = " | " + " | ".join(scores) if scores else ""
        lines.append(f"Search {label} ({scope['queries']} queries){suffix}")
    for case in result.cases:
        for check in case.checks:
            if check.status in {"failed", "error"}:
                lines.append(f"  {case.case_id} #{case.repetition} {check.name}: {check.reason}")
        if case.observation.error:
            lines.append(f"  {case.case_id} #{case.repetition} execution: {case.observation.error}")
        for decision in case.semantic_evaluations:
            if decision.status == "error":
                lines.append(f"  {case.case_id} step {decision.step} judge: {decision.reason}")
    if metrics["unassessed_checks"]:
        lines.append("Unassessed checks: " + ", ".join(
            f"{name} ({count})" for name, count in metrics["unassessed_checks"].items()
        ))
    return "\n".join(lines)
