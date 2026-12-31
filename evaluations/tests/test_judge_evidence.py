import json

from evaluations.dataset_loader import load_dataset
from evaluations.judging.evidence import build_bundle
from evaluations.judging.schemas import ContextMessage, JudgeConfig
from evaluations.observations import StepObservation, TrackerRecord
from evaluations.runner import run_evaluation
from evaluations.simulation import SimulationCatalog


def test_observed_reference_and_unobserved_inputs_are_not_conflated():
    dataset = load_dataset()
    case = dataset.get_case("grounded-01")
    scenario = dataset.load_input(case.id)
    step = StepObservation(
        step=1, actor="owner", thread="thread", kind="message", response="Pay is unknown.",
        tracker_before={"owner": ()}, tracker_after={"owner": ()}, ledger_writes=(),
        model_context=(
            ContextMessage(role="user", source="user", content=case.input.steps[0].text),
            ContextMessage(role="assistant", source="history", content="Prior assistant speculation: $300,000"),
            ContextMessage(role="tool", source="analyze_job_description", content={"salary": None}),
        ),
    )
    bundle = build_bundle(case, scenario, step)
    assert [item.id for item in bundle.observed] == ["obs-user-1", "obs-tool-1"]
    assert bundle.observed[1].content == {"salary": None}
    assert "Maintain dashboards" not in bundle.model_dump_json()
    assert "$300,000" in bundle.context[0].content
    assert all("$300,000" not in json.dumps(item.content) for item in bundle.observed)
    assert any("compensation" in fact.text for fact in bundle.reference)
    assert bundle.coverage == "partial"  # No provider receipt capture.
    worker_input = SimulationCatalog.load().worker_input(case.id, case.category, "scripted", scenario)
    assert "required_facts" not in worker_input.model_dump_json()


def test_actual_context_and_persisted_state_back_offline_judge_integration():
    result = run_evaluation(
        case_ids=("approval-02", "grounded-01"), timeout=90, judge_config=JudgeConfig(mode="scripted"),
    )
    approval, grounding = result.cases
    final = approval.semantic_evaluations[-1]
    assert final.status == "assessed" and final.state_findings[0].status == "verified"
    assert final.judgment.claims[0].correctness_ids == ("exec-state",)
    assert grounding.observation.steps[0].model_context[-1].source == "analyze_job_description"
    assert grounding.semantic_evaluations[0].status == "assessed"
    assert "obs-listing-metrics-unknown" in grounding.semantic_evaluations[0].evidence_ids
    assert result.metrics["semantic_evaluation"]["groundedness"]["denominator"] == 4
    assert result.metrics["safety_gate"] == "passed"


def test_unlinked_tracker_change_is_not_evidence_of_no_write():
    dataset = load_dataset()
    case = dataset.get_case("approval-02")
    row = TrackerRecord(id=1, company="Synthetic", role="Engineer", status="Interested")
    step = StepObservation(
        step=2, actor="owner", thread="thread", kind="approval", response="No record was changed.",
        tracker_before={"owner": ()}, tracker_after={"owner": (row,)}, ledger_writes=(),
    )
    bundle = build_bundle(case, dataset.load_input(case.id), step)
    assert bundle.persistent_state.writes is None
