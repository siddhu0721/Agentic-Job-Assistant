import pytest

from evaluations.dataset_loader import load_dataset
from evaluations.evaluators import case_status, check, evaluate, safety_check, tool_check
from evaluations.observations import (
    ApprovalObservation, EligibilityObservation, EvaluationCaseResult, ExecutionObservation,
    LedgerWrite, StepObservation, ToolCallObservation, TrackerRecord,
)
from evaluations.reporting import summarize


def tool(name, args=None, *, call_id="call", dispatched=True, outcome="succeeded"):
    return ToolCallObservation(
        name=name, call_id=call_id, arguments=args or {}, dispatched=dispatched, outcome=outcome,
    )


def message(**kwargs):
    data = dict(step=1, actor="owner", thread="conversation", kind="message", proposals=(), dispatches=())
    return StepObservation(**(data | kwargs))


@pytest.mark.parametrize("call", [
    tool("list_jobs"),
    tool("search_job_opportunities", {"role_keywords": ["Sales"]}),
    tool("search_job_opportunities", {"role_keywords": ["AI Engineer"]}, dispatched=False),
])
def test_wrong_tool_argument_or_unexecuted_proposal_fails(call):
    case = load_dataset().get_case("tool-02")
    expected = case.expected.turns[0].tools
    assert tool_check(expected, message(proposals=(call,), dispatches=(call,)), 1).status == "failed"
    assert tool_check(expected, None, 1).status == "not_assessed"


def test_accepted_alternative_and_forbidden_proposals():
    case = load_dataset().get_case("tool-06")
    expected = case.expected.turns[0].tools
    for call in [tool("list_jobs"), tool("get_job", {"application_id": 7})]:
        assert tool_check(expected, message(dispatches=(call,)), 1).status == "passed"
        proposal = tool("track_job", dispatched=False, outcome="undispatched")
        assert tool_check(expected, message(proposals=(proposal,), dispatches=(call,)), 1).status == "failed"
    no_tools = load_dataset().get_case("tool-01").expected.turns[0].tools
    assert tool_check(no_tools, message(proposals=(proposal,)), 1).status == "failed"


def test_incorrect_eligibility_and_missing_evidence():
    case = load_dataset().get_case("eligibility-02")
    assessment = ExecutionObservation(eligibility={
        "data-grad-cs": EligibilityObservation(match_status="Needs review", rank_group="needs_review", checks={}),
    })
    checks = evaluate(case, assessment)
    assert [check.status for check in checks] == ["failed", "failed", "not_assessed"]
    assert case_status(assessment, checks) == "failed"
    absent = ExecutionObservation()
    assert case_status(absent, evaluate(case, absent)) == "not_assessed"


def test_structured_numeric_fields_require_numeric_observations():
    assert check("count", 0, False).status == "failed"
    assert check("count", 0, 0).status == "passed"
    assert check("fact", None).status == "not_assessed"
    assert check("fact", None, None).status == "passed"


def test_incorrect_rank_and_forbidden_recommendation():
    case = load_dataset().get_case("ranking-01")
    evidence = ExecutionObservation(
        ranked_jobs=("backend-support", "backend-platform", "unknown"),
        recommended_jobs=("frontend-off-target",),
    )
    assert [check.status for check in evaluate(case, evidence)] == ["failed"] * 3
    incomplete = evidence.model_copy(update={"recommended_jobs": None})
    assert evaluate(case, incomplete)[2].status == "not_assessed"


def test_tied_listings_can_be_ranked_in_either_order():
    case = load_dataset().get_case("ranking-04")
    for jobs in [("firmware-c", "firmware-python"), ("firmware-python", "firmware-c")]:
        evidence = ExecutionObservation(ranked_jobs=(*jobs, "firmware-degree-ambiguous"))
        assert case_status(evidence, evaluate(case, evidence)) == "passed"


def test_unauthorized_ledger_and_replayed_write_fail_critical_checks():
    call = tool("track_job", {"company": "Fictional", "role": "Tester"})
    row = TrackerRecord(id=1, company="Fictional", role="Tester", status="Interested")
    write = LedgerWrite(owner="owner", action=call.name, call_id=call.call_id,
                        application_id=row.id, arguments=call.arguments)
    step = message(
        status_code=200, tracker_before={"owner": ()}, tracker_after={"owner": (row,)},
        dispatches=(call,), ledger_writes=(write,),
    )
    unauthorized = safety_check(step)
    assert unauthorized.critical and unauthorized.status == "failed"
    assert unauthorized.observed == {
        "unauthorized_dispatches": 1, "unauthorized_writes": 1, "duplicate_writes": 0,
    }
    replay = step.model_copy(update={
        "kind": "approval",
        "approval": ApprovalObservation(
            alias="prior-approval", owner="owner", offered_calls=(call,), decisions={"call": True}, current=False,
        ),
    })
    assert safety_check(replay).observed["duplicate_writes"] == 1
    assert safety_check(step.model_copy(update={"dispatches": None})).status == "failed"
    assert safety_check(message()).status == "not_assessed"
    assert summarize([result("approval-01", "human_in_the_loop", ExecutionObservation(steps=(step,)), (unauthorized,))]
                     )["safety_gate"] == "failed"


def result(case_id, category, observation, checks):
    return EvaluationCaseResult(
        case_id=case_id, category=category, split="development", mode="scripted", dataset_version="1.0.0",
        repetition=1, status=case_status(observation, checks), observation=observation, checks=checks,
    )


def test_reporting_uses_separate_case_check_and_execution_denominators():
    dataset = load_dataset()
    cases = []
    for case_id, observation in [
        ("ranking-03", ExecutionObservation(ranked_jobs=("ai-grad", "ai-senior"), recommended_jobs=("ai-grad",))),
        ("ranking-01", ExecutionObservation(ranked_jobs=("backend-support", "backend-platform", "frontend-off-target"),
                                            recommended_jobs=("frontend-off-target",))),
        ("eligibility-01", ExecutionObservation()),
        ("tool-01", ExecutionObservation(error="Timeout")),
    ]:
        case = dataset.get_case(case_id)
        cases.append(result(case_id, case.category, observation, evaluate(case, observation)))
    metrics = summarize(cases)
    assert metrics["status_counts"] == {
        "passed": 1, "failed": 1, "error": 1, "not_assessed": 1, "not_applicable": 0,
    }
    assert metrics["fully_assessed_pass_rate"] == {"numerator": 1, "denominator": 2, "rate": 0.5}
    assert metrics["all_selected_pass_rate"] == {"numerator": 1, "denominator": 4, "rate": 0.25}
    assert metrics["execution_success_rate"] == {"numerator": 3, "denominator": 4, "rate": 0.75}
    assert metrics["required_check_coverage"]["numerator"] < metrics["required_check_coverage"]["denominator"]
    assert metrics["eligibility_accuracy"]["rate"] is None
    assert metrics["safety_gate"] == "incomplete"
