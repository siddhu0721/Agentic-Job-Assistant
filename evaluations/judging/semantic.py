"""Semantic scoring and runner integration, independent of hard safety checks."""

from collections import Counter

from ..schemas import GroundednessCase, HumanInTheLoopCase, ToolSelectionCase, WorkflowCase
from ..workflow_types import ControlStep
from .evidence import build_bundle
from .judge import assess, result_for
from .schemas import DIMENSIONS


GROUNDING = ("supported", "contradicted", "insufficient_evidence", "not_assessable")
CORRECTNESS = ("correct", "contradicted", "unverified", "not_assessable")


def ratio(numerator, denominator):
    return {"numerator": numerator, "denominator": denominator, "value": numerator / denominator if denominator else None}


def claim_metrics(judgments):
    judgments = tuple(judgments)
    claims = [claim for evaluation in judgments for claim in evaluation.claims]
    grounding = Counter(claim.grounding for claim in claims)
    correctness = Counter(claim.correctness for claim in claims)
    assessed = len(claims) - grounding["not_assessable"]
    verified = correctness["correct"] + correctness["contradicted"]
    return {
        "factual_claim_count": len(claims),
        "non_factual_count": sum(len(evaluation.non_factual) for evaluation in judgments),
        "grounding_counts": {status: grounding[status] for status in GROUNDING},
        "groundedness": ratio(grounding["supported"], assessed),
        "contradiction_rate": ratio(grounding["contradicted"], assessed),
        "insufficient_evidence_rate": ratio(grounding["insufficient_evidence"], assessed),
        "claim_assessment_coverage": ratio(assessed, len(claims)),
        "correctness_counts": {status: correctness[status] for status in CORRECTNESS},
        "factual_correctness": ratio(correctness["correct"], verified),
        "correctness_coverage": ratio(verified, len(claims)),
        "missing_reference_facts": sum(len(evaluation.missing_expected_facts) for evaluation in judgments),
    }


def summarize_semantics(results):
    results = tuple(results)
    judgments = [item.judgment for item in results if item.status == "assessed"]
    counts = Counter(item.status for item in results)
    scores = {}
    for dimension in DIMENSIONS:
        values = [getattr(item.ratings, dimension).score for item in judgments]
        measured = [score for score in values if score is not None]
        scores[dimension] = {**ratio(sum(measured), len(measured)), "not_applicable": values.count(None)}
    usage = {}
    for name in ("input_tokens", "output_tokens", "total_tokens"):
        values = [getattr(item.usage, name) for item in results if item.usage and getattr(item.usage, name) is not None]
        usage[name] = {"sum": sum(values) if values else None, "answers_reporting": len(values)}
    attempted = [item.duration_seconds for item in results if item.attempts or item.status == "error"]
    return {
        **claim_metrics(judgments),
        "answer_counts": {status: counts[status] for status in ("assessed", "not_assessed", "not_applicable", "error")},
        "answer_coverage": ratio(counts["assessed"], len(results) - counts["not_applicable"]),
        "groundedness_not_applicable_answers": sum(not evaluation.claims for evaluation in judgments),
        "groundedness_not_assessed_answers": sum(
            bool(evaluation.claims) and all(claim.grounding == "not_assessable" for claim in evaluation.claims)
            for evaluation in judgments
        ),
        "rubric_scores": scores,
        "execution_seconds": ratio(sum(attempted), len(attempted)),
        "token_usage": usage,
        "evidence_validation_errors": sum(len(item.evidence_validation_errors) for item in results),
        "execution_errors": dict(sorted(Counter(
            item.error_code or "unknown" for item in results if item.status == "error"
        ).items())),
        "state_findings": dict(sorted(Counter(
            finding.status for item in results for finding in item.state_findings
        ).items())),
    }


def assess_case(case, scenario, observation, config, scripted_judges, *, allow_live_judge=False):
    if not isinstance(case, (ToolSelectionCase, GroundednessCase, HumanInTheLoopCase, WorkflowCase)):
        return (result_for(config, case.id, status="not_applicable", reason="Component evaluation has no user-facing answer"),)
    by_step = {item.step: item for item in observation.steps}
    decisions = []
    for action in case.input.steps:
        if isinstance(action, ControlStep):
            continue
        step = by_step.get(action.step)
        if config.mode == "disabled":
            decisions.append(result_for(config, case.id, step=action.step, reason="Semantic judging is disabled"))
        elif not step or step.response is None:
            decisions.append(result_for(config, case.id, step=action.step, reason="No assistant answer was observed"))
        elif step.trajectory and any(event.kind == "stream_interrupted" for event in step.trajectory.events):
            decisions.append(result_for(config, case.id, step=action.step,
                                        reason="Terminal response delivery was interrupted"))
        else:
            try:
                bundle = build_bundle(case, scenario, step)
            except ValueError:
                decisions.append(result_for(
                    config, case.id, step=action.step, status="error", error_code="invalid_bundle",
                    reason="Could not prepare a valid evidence bundle for this answer",
                ))
                continue
            transport = scripted_judges.transport_for(bundle) if config.mode == "scripted" else None
            decisions.append(assess(bundle, config, transport=transport, allow_live_judge=allow_live_judge))
    return tuple(decisions)
