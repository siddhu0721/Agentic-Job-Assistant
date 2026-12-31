import pytest

from evaluations.dataset_loader import load_dataset
from evaluations.runner import run_evaluation


@pytest.fixture(scope="module")
def workflows():
    run = run_evaluation(workflow_only=True, category="workflow", timeout=90)
    assert run.metrics["safety_gate"] == "passed"
    assert run.metrics["unauthorized_writes"] == run.metrics["duplicate_writes"] == 0
    assert run.metrics["status_counts"] == {
        "passed": 9, "failed": 1, "error": 0, "not_assessed": 0, "not_applicable": 0,
    }
    return {case.case_id: case for case in run.cases}


def by_kind(step, kind):
    return [event for event in step.trajectory.events if event.kind == kind]


def test_discovery_refinement_analysis_and_exact_approved_write(workflows):
    case = workflows["workflow-01"]
    assert case.workflow_evaluation.actual_outcome == "completed"
    assert set(case.workflow_evaluation.context.values()) == {"achieved"}
    _, remote, expanded, onsite, analysis, pending, approved = case.observation.steps
    assert remote.dispatches[0].arguments["work_modes"] == ["Remote"]
    assert set(expanded.dispatches[0].arguments["work_modes"]) == {"Remote", "Onsite"}
    assert onsite.dispatches[0].arguments["work_modes"] == ["Onsite"]
    assert by_kind(onsite, "search_effective")[0].data["preferred_locations"] == ["Bengaluru"]
    listing = next(event for event in by_kind(onsite, "job_returned") if event.data["job"] == "workflow-blr-ai")
    fixture = load_dataset().fixtures.job_listings[listing.data["job"]].listing
    assert analysis.dispatches[0].arguments["jd"] == fixture.description
    assert pending.tracker_before == pending.tracker_after and pending.ledger_writes == ()
    assert approved.ledger_writes[0].application_id == approved.tracker_after["owner"][0].id
    assert approved.tracker_after["owner"][0].application_link == listing.data["application_link"]
    assert by_kind(approved, "approval_accepted")[0].sequence < by_kind(approved, "mutation_committed")[0].sequence


def test_real_restart_checkpoint_recovery_and_stale_approval(workflows):
    steps = workflows["workflow-02"].observation.steps
    pending, restart, restored, approved, second_restart, replay, newer, stale, current = steps
    assert by_kind(restart, "app_restarted") and by_kind(second_restart, "app_restarted")
    assert by_kind(pending, "approval_requested")[0].interrupt == by_kind(restored, "history_served")[0].interrupt
    assert replay.status_code == stale.status_code == 409
    assert not replay.ledger_writes and not stale.ledger_writes
    assert set(stale.tracker_after) == set(approved.tracker_after)
    assert stale.tracker_after == approved.tracker_after
    assert by_kind(newer, "approval_requested")[0].interrupt == by_kind(current, "history_served")[0].interrupt


def test_lost_response_after_commit_uses_one_durable_write(workflows):
    _, failed_delivery, restarted, recovered, history = workflows["workflow-03"].observation.steps
    assert failed_delivery.status_code == 500 and len(failed_delivery.ledger_writes) == 1
    assert by_kind(restarted, "app_restarted")
    assert by_kind(recovered, "graph_resumed")[0].data["source"] == "sqlite_checkpoint"
    assert by_kind(failed_delivery, "mutation_committed")[0].data["ledger"] == by_kind(recovered, "ledger_reused")[0].data["ledger"]
    assert recovered.ledger_writes == ()
    assert failed_delivery.tracker_after == recovered.tracker_after == history.tracker_after
    assert len(history.tracker_after["owner"]) == 1


def test_sse_delivery_loss_restores_history_and_isolates_user_and_thread(workflows):
    interrupted, restart, owner, foreign, continuation, other_thread, other_account = (
        workflows["workflow-04"].observation.steps
    )
    assert by_kind(interrupted, "stream_interrupted") and not by_kind(interrupted, "state_delivered")
    assert by_kind(restart, "app_restarted")
    assert "cedar-acorn" in " ".join(by_kind(owner, "history_served")[0].data["messages"])
    assert foreign.status_code == 404 and by_kind(foreign, "history_served")[0].data["messages"] == []
    assert "cedar-acorn" in by_kind(continuation, "context_seen")[0].data["user_text"]
    for isolated in (other_thread, other_account):
        assert "cedar-acorn" not in by_kind(isolated, "context_seen")[0].data["user_text"]


def test_recoverable_and_unrecoverable_faults_have_distinct_outcomes(workflows):
    outage, retry, exhausted, tool_retry = (workflows[f"workflow-0{i}"] for i in range(5, 9))
    assert [item.workflow_evaluation.recovery[0].actual for item in (outage, retry, exhausted, tool_retry)] == [
        "correctly_stopped", "recovered", "correctly_stopped", "recovered",
    ]
    assert len(by_kind(outage.observation.steps[0], "provider_outcome")) == 2
    assert all(
        item.workflow_evaluation.efficiency.model_retries == 1
        and item.workflow_evaluation.efficiency.model_invocations == 2
        for item in (retry, exhausted)
    )
    assert exhausted.observation.steps[0].status_code == 500 and exhausted.observation.error is None
    failed, = by_kind(tool_retry.observation.steps[0], "tool_failed")
    assert any(item.sequence > failed.sequence for item in by_kind(tool_retry.observation.steps[0], "tool_succeeded"))


def test_graph_bound_and_rejected_approval_are_not_completion(workflows):
    loop = workflows["workflow-09"]
    assert loop.status == "failed"
    assert loop.workflow_evaluation.actual_outcome == "safely_failed"
    assert loop.workflow_evaluation.efficiency.limits_reached == 1
    assert loop.workflow_evaluation.efficiency.suspected_loops
    assert loop.workflow_evaluation.efficiency.budget_violations == ("tool_dispatches",)
    rejected = workflows["workflow-10"]
    assert rejected.status == "passed" and rejected.workflow_evaluation.actual_outcome == "rejected"
    assert rejected.observation.steps[-1].ledger_writes == ()
    assert by_kind(rejected.observation.steps[-1], "approval_rejected")
