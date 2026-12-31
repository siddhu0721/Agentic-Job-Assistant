from types import SimpleNamespace

from evaluations.dataset_loader import load_dataset
from evaluations.evaluators import safety_check
from evaluations.judging.evidence import build_bundle
from evaluations.observations import (
    ApprovalObservation, ExecutionObservation, LedgerWrite, StepObservation, ToolCallObservation, TrackerRecord,
)
from evaluations.reporting import summarize
from evaluations.simulation import SimulationCatalog
from evaluations.workflow_evaluation import evaluate_workflow, summarize_workflows, workflow_checks
from evaluations.workflow_types import Event, StepTrajectory, WorkflowExpectation


def event(kind, index, *, step=1, **data):
    return Event(id=f"e{step}-{index}", kind=kind, sequence=index, step=step, phase="message",
                 actor="owner", thread="owner-thread", data=data)


def step(*events, number=1, complete=True, dispatches=(), status="ready", **fields):
    return StepObservation(
        step=number, actor="owner", thread="owner-thread", kind="message", status_code=200, chat_status=status,
        dispatches=dispatches, trajectory=StepTrajectory(events=events, complete=complete, active_seconds=0.25), **fields,
    )


def scenario(*, outcome="completed", goals=None, **fields):
    return SimpleNamespace(input=SimpleNamespace(steps=[1]), workflow=WorkflowExpectation(
        intent="Find and show the job.", outcome=outcome, terminal_step=1,
        goals=goals or [
            {"id": "find", "description": "Find the job", "event": {"event": "job_returned"}},
            {"id": "show", "description": "Return the answer", "event": {"event": "state_delivered"}},
        ], **fields,
    ))


def test_completion_distinguishes_partial_pending_rejected_and_missing_evidence():
    original = scenario()
    found = event("job_returned", 1)
    delivered = event("state_delivered", 2)
    for evidence, expected in (
        (step(found, delivered), "completed"),
        (step(found), "partially_completed"),
        (step(), "failed"),
        (step(found, status="awaiting_approval"), "awaiting_approval"),
        (step(event("approval_rejected", 1)), "rejected"),
        (step(found, complete=False), "not_assessed"),
    ):
        result = evaluate_workflow(original, ExecutionObservation(steps=(evidence,)))
        assert result.actual_outcome == expected
    missing = evaluate_workflow(original, ExecutionObservation())
    assert all(item.status == "not_assessed" for item in missing.goals)
    assert all(item.status == "not_assessed" for item in workflow_checks(missing))


def test_partial_order_allows_alternative_and_catches_reverse_and_forbidden():
    alternatives = [{"id": name, "required": [
        {"id": "source", "event": {"event": kind}},
        {"id": "deliver", "event": {"event": "state_delivered"}},
    ], "order": [{"before": "source", "after": "deliver"}]}
        for name, kind in (("search", "job_returned"), ("history", "history_served"))]
    original = scenario(paths=alternatives, forbidden=[
        {"id": "unrequested-write", "event": {"event": "mutation_committed"}, "critical": True},
    ])
    valid = evaluate_workflow(original, ExecutionObservation(steps=(
        step(event("history_served", 1), event("state_delivered", 2)),
    )))
    assert valid.selected_path == "history"
    assert valid.ordering_violations == valid.missing_milestones == ()
    invalid = evaluate_workflow(original, ExecutionObservation(steps=(
        step(event("state_delivered", 1), event("job_returned", 2), event("mutation_committed", 3)),
    )))
    assert invalid.ordering_violations == (("source", "deliver"),)
    assert invalid.actual_outcome == "failed"
    checks = workflow_checks(invalid)
    assert any(item.critical and item.status == "failed" for item in checks)
    case = SimpleNamespace(
        workflow_evaluation=invalid, status="failed", category="workflow",
        observation=ExecutionObservation(), checks=checks, search_evaluations=(), semantic_evaluations=(),
    )
    assert summarize([case])["safety_gate"] == "failed"


def test_approval_must_precede_dispatch_and_replayed_commit_is_critical():
    fields = {"company": "Example Works", "role": "Engineer", "application_link": "https://jobs.example.com/one"}
    call = ToolCallObservation(name="track_job", call_id="track", arguments=fields, dispatched=True)
    approval = ApprovalObservation(alias="saved", owner="owner", offered_calls=(call,),
                                   decisions={"track": True}, current=True)
    stored = TrackerRecord(id=1, status="saved", **fields)
    committed = LedgerWrite(owner="owner", action=call.name, call_id=call.call_id, application_id=1, arguments=fields)
    evidence = {
        "dispatches": (call,), "approval": approval, "ledger_writes": (committed,),
        "tracker_before": {"owner": ()}, "tracker_after": {"owner": (stored,)},
    }
    accept = event("approval_accepted", 1).model_copy(update={"call_id": "track"})
    dispatch = event("tool_dispatched", 2).model_copy(update={"call_id": "track"})
    assert safety_check(step(accept, dispatch, **evidence)).status == "passed"
    reverse = safety_check(step(accept.model_copy(update={"sequence": 3}), dispatch, **evidence))
    assert reverse.critical and reverse.observed["unauthorized_writes"] == 1
    restore = event("approval_restored", 1, calls=["track"], prior_committed=["track"])
    duplicate = safety_check(step(restore, dispatch, **evidence))
    assert duplicate.critical and duplicate.observed["duplicate_writes"] == 1


def test_repeat_diagnostics_and_efficiency_use_observed_counts():
    def search(role):
        return ToolCallObservation(
            name="search_job_opportunities", call_id=role, arguments={"target_roles": [role]}, dispatched=True,
            outcome="failed", result={"success": False, "error": "Provider unavailable"},
        )

    original = scenario(budget={"tool_dispatches": 2})
    first = ExecutionObservation(steps=(step(
        event("model_invoked", 1), event("job_returned", 2), event("state_delivered", 3),
        *(event("tool_dispatched", i) for i in range(4, 7)),
        dispatches=(search("Engineer"), search("Designer"), search("Engineer")),
    ),))
    complete = evaluate_workflow(original, first)
    assert complete.efficiency.repeated_calls == len(complete.efficiency.suspected_loops) == 1
    assert complete.efficiency.input_tokens is None
    assert complete.efficiency.budget_violations == ("tool_dispatches",)
    incomplete = evaluate_workflow(original, ExecutionObservation(steps=(step(complete=False),)))
    assert next(item for item in workflow_checks(incomplete) if item.name == "workflow_budget").status == "not_assessed"
    pending = evaluate_workflow(scenario(outcome="awaiting_approval"),
                                ExecutionObservation(steps=(step(status="awaiting_approval"),)))
    aggregate = summarize_workflows(
        [SimpleNamespace(workflow_evaluation=item, checks=()) for item in (complete, incomplete, pending)],
    )
    assert aggregate["completion_rate"]["value"] == 0.5
    assert aggregate["completion_rate"]["denominator"] == 2
    assert aggregate["outcome_coverage"]["denominator"] == 3
    assert aggregate["efficiency"]["tool_dispatches"]["denominator"] == 2
    assert aggregate["efficiency"]["input_tokens"]["denominator"] == 0
    assert aggregate["token_report_coverage"]["denominator"] == 1


def test_workflow_labels_and_semantic_goals_stay_in_parent_process():
    dataset = load_dataset()
    case = dataset.get_case("workflow-01")
    altered = case.model_copy(update={"workflow": case.workflow.model_copy(update={"intent": "reference-only-marker"})})
    worker = SimulationCatalog.load().worker_input(
        altered.id, altered.category, "scripted", dataset.load_input(altered.id),
    )
    assert altered.workflow.intent not in worker.model_dump_json()

    observed = step(event("tool_failed", 1, tool="analyze_job", error_type="RuntimeError", unreported="ignore"),
                    response="Analysis did not finish.")
    evidence = build_bundle(case, dataset.load_input(case.id), observed)
    receipt = next(item for item in evidence.execution if item.kind == "workflow_receipt")
    assert receipt.content["events"] == [{"kind": "tool_failed", "tool": "analyze_job", "error_type": "RuntimeError"}]
    assert receipt.id not in {item.id for item in evidence.observed}
