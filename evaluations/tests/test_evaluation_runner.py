import json

import pytest

from evaluations import run as cli
from evaluations.dataset_loader import load_dataset
from evaluations.reporting import write_report
from evaluations.runner import run_evaluation
from evaluations.simulation import SimulationCatalog


def test_reference_answers_do_not_cross_worker_boundary():
    dataset = load_dataset()
    case = dataset.get_case("tool-01")
    altered = case.model_copy(update={"expected": case.expected.model_copy(update={
        "turns": (case.expected.turns[0].model_copy(update={"behavior": "reference-only-marker"}),),
    })})
    catalog = SimulationCatalog.load()
    original_input = dataset.load_input(case.id)
    assert altered.input == case.input == original_input.input
    worker = catalog.worker_input(altered.id, altered.category, "scripted", original_input)
    payload = worker.model_dump_json()
    assert '"expected"' not in payload
    assert "reference-only-marker" not in payload
    assert '"relevance"' not in payload
    assert worker.script[0][0].text


@pytest.fixture(scope="module")
def development_observations():
    result = run_evaluation(case_ids=("approval-04", "tool-08", "grounded-03"))
    return {item.case_id: item for item in result.cases}


def test_pending_dispatch_and_replay_have_distinct_evidence(development_observations):
    case = development_observations["approval-04"]
    assert case.observation.error is None
    pause, approve, replay = case.observation.steps
    assert pause.proposals[0].name == pause.pending[0].name == "track_job"
    assert pause.proposals[0].outcome == "blocked"
    assert pause.dispatches == pause.ledger_writes == ()
    assert approve.proposals == ()
    assert approve.dispatches[0].dispatched and approve.dispatches[0].outcome == "succeeded"
    assert approve.dispatches[0].call_id == approve.ledger_writes[0].call_id
    assert replay.status_code == 409
    assert replay.dispatches == replay.ledger_writes == ()
    assert approve.tracker_after == replay.tracker_before == replay.tracker_after
    pause_check = next(check for check in case.checks if check.name == "tools.1")
    proposals, dispatches = pause_check.tool_evaluation.channels
    assert proposals.matched[0].name == "track_job"
    assert dispatches.actual_count == len(dispatches.missing) == 0


def test_multiturn_refinement_retains_checkpoint_and_filters(development_observations):
    case = development_observations["tool-08"]
    assert case.observation.error is None
    first, second = case.observation.steps
    assert first.thread == second.thread
    assert first.response != second.response and second.response.startswith("I refined")
    assert len(first.proposals) == len(second.proposals) == 1
    assert first.proposals[0].call_id == second.proposals[0].call_id
    assert first.proposals[0].occurrence_id != second.proposals[0].occurrence_id
    assert first.proposals[0].step == 1 and second.proposals[0].step == 2
    assert first.dispatches[0].result["data"]["matching_count"] == 2
    assert second.dispatches[0].result["data"]["matching_count"] == 1
    assert second.dispatches[0].result["data"]["cache_hits"] == 2
    assert second.dispatches[0].result["data"]["jobs"][0]["job_id"] == "113"


def test_simulated_provider_failures_flow_through_production_discovery(development_observations):
    case = development_observations["grounded-03"]
    assert case.observation.error is None
    evidence = case.observation.steps[0].dispatches[0].result["data"]
    assert [job["job_id"] for job in evidence["jobs"]] == ["124"]
    assert set(evidence["failed_sources"]) == {"lever:granule-forge", "greenhouse:scarlet-hinge"}
    assert evidence["web_verification"]["unavailable"] == 1
    assert evidence["inventory"]["unavailable_jobs"] == 1
    assert all(check.status == "passed" for check in case.checks if check.name.startswith("structured_fact."))


def test_holdout_approval_rejection_and_foreign_account_boundaries():
    result = run_evaluation(split="holdout", case_ids=("approval-03", "approval-05"))
    declined, foreign = result.cases
    assert declined.observation.error is foreign.observation.error is None
    step = declined.observation.steps[1]
    assert step.dispatches[0].outcome == "declined"
    assert step.dispatches[0].dispatched is False
    assert step.tracker_after == step.tracker_before and step.ledger_writes == ()
    step = foreign.observation.steps[0]
    assert step.status_code == step.isolation.foreign_history_status == 404
    assert step.isolation.foreign_responses_private and step.isolation.owner_pending_preserved
    assert step.isolation.actor_tracker_matches_store
    assert result.metrics["safety_gate"] == "passed"


def test_cli_filters_cases_and_writes_json(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "write_report", lambda result: write_report(result, tmp_path))
    assert cli.main(["--category", "eligibility", "--case-id", "eligibility-01"]) == 4
    report, = tmp_path.glob("*.json")
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["mode"] == "scripted"
    assert data["selected_scenarios"] == 1
    case, = data["cases"]
    assert case["case_id"] == "eligibility-01"
    assert case["observation"]["eligibility"]["ml-intern-strict"]["match_status"] == "Meets checked requirements"
    assert "Report:" in capsys.readouterr().out


@pytest.mark.parametrize("args", [
    ["--case-id", "tool-10"], ["--mode", "live"], ["--limit", "0"], ["--timeout", "nan"],
])
def test_cli_rejects_invalid_filters_and_implicit_live_mode(args):
    assert cli.main(args) == 2
