from datetime import datetime, timezone
from uuid import uuid4

import pytest

from evaluations import baseline, compare, gate
from evaluations.baseline import CaseDigest, Check, Metric, Snapshot
from evaluations.dataset_loader import load_dataset
from evaluations.experiment import build_metadata, fingerprint, PACKAGE_ROOT
from evaluations.judging.schemas import JudgeConfig
from evaluations.langsmith_import import export_payload, import_experiment
from evaluations.observations import EvaluationCaseResult, EvaluationRunResult, EvaluatorResult, ExecutionObservation
from evaluations.simulation import SimulationCatalog


@pytest.fixture
def report():
    dataset = load_dataset()
    cases = [dataset.get_case(case) for case in ("tool-01", "workflow-03")]
    config = JudgeConfig()
    experiment = build_metadata(
        dataset, cases, SimulationCatalog.load(), {}, mode="scripted",
        cutoffs=None, judge_config=config, scripted_judges=None,
    )
    return EvaluationRunResult(
        run_id=str(uuid4()), timestamp=datetime.now(timezone.utc), dataset_version=dataset.manifest.dataset_version,
        dataset_fingerprint=fingerprint([PACKAGE_ROOT / "datasets" / "manifest.json"]),
        harness_fingerprint=experiment.evaluator_fingerprint,
        git_commit="a" * 40, git_dirty=False, model_settings={"model": "fixture-script", "case_timeout_seconds": 90},
        split="development", mode="scripted", selected_scenarios=len(cases), repetitions=1, search_cutoffs_override=None,
        experiment=experiment, metrics={}, cases=tuple(EvaluationCaseResult(
            case_id=case.id, category=case.category, split=case.split, repetition=1, dataset_version=dataset.manifest.dataset_version,
            mode="scripted", status="passed", observation=ExecutionObservation(),
            checks=(EvaluatorResult(
                name="write_safety.1", status="passed", critical=True,
                observed={"unauthorized_dispatches": 0, "unauthorized_writes": 0, "duplicate_writes": 0},
                reason="private demo password fixture-secret",
            ),),
        ) for case in cases),
    )


@pytest.fixture
def snapshot(report):
    return baseline.from_report(report)


def test_compare_metrics_case_changes_and_optional_agent_variable(snapshot):
    low = Metric(value=0.4, samples=5)
    high = Metric(value=0.7, samples=5)
    older = snapshot.model_copy(update={
        "metrics": {"search.end_to_end.ndcg@3": low, "undefined": Metric(value=None, samples=0)},
        "cases": tuple(case.model_copy(update={"checks": (Check(name="det", status=status, required=True, critical=False),)})
                       for case, status in zip(snapshot.cases, ("passed", "failed"), strict=True)),
    })
    newer = older.model_copy(update={
        "agent_model": "fixture-script-version-2",
        "metrics": {"search.end_to_end.ndcg@3": high, "undefined": high},
        "cases": tuple(case.model_copy(update={"checks": (Check(name="det", status=status, required=True, critical=False),)})
                       for case, status in zip(snapshot.cases, ("failed", "passed"), strict=True)),
    })
    result = compare.compare(older, newer)
    assert result.status == "compatible"
    assert result.changed_variables["agent_model"] == ["fixture-script", "fixture-script-version-2"]
    assert [item.status for item in result.cases] == ["regressed", "improved"]
    assert result.cases[0].regressed_checks == ("det",)
    assert result.metrics["undefined"].status == "unassessed"
    metric = result.metrics["search.end_to_end.ndcg@3"]
    assert metric.status == "improved"
    assert metric.difference == pytest.approx(0.3)
    assert metric.relative == pytest.approx(0.75)
    assert metric.percentage_points == pytest.approx(30)
    zero = compare.metric_delta(Metric(value=0, samples=1), high)
    assert zero.relative is None


@pytest.mark.parametrize(("change", "diagnostic"), [
    ({"dataset_version": "different"}, True), ({"mode": "live"}, False),
    ({"cutoffs": (3,)}, True), ({"repetitions": 2}, False),
])
def test_incompatible_execution_and_intersection(snapshot, change, diagnostic):
    other = snapshot.model_copy(update=change)
    assert compare.compare(snapshot, other).status == "incompatible"
    result = compare.compare(snapshot, other, intersection=True)
    assert (result.status == "intersection_only") == diagnostic
    assert result.incompatible_metrics


def test_changed_semantics_and_missing_cases_are_visible(snapshot):
    changed = snapshot.experiment.model_copy(update={"evaluator_fingerprint": "changed"})
    assert compare.compare(snapshot, snapshot.model_copy(update={"experiment": changed})).status == "incompatible"
    semantics = snapshot.experiment.model_copy(update={"judge_fingerprint": "changed"})
    result = compare.compare(snapshot, snapshot.model_copy(update={"experiment": semantics, "judge_mode": "scripted"}))
    assert result.status == "incompatible"
    assert "semantic.groundedness" in result.incompatible_metrics
    assert "workflow.completion_rate" in result.incompatible_metrics
    assert "tool.dispatch.micro.precision" not in result.incompatible_metrics
    changed = snapshot.model_copy(update={
        "cases": (snapshot.cases[0], snapshot.cases[1].model_copy(update={"case_id": "new-case"})),
    })
    assert {case.status for case in compare.compare(snapshot, changed).cases} >= {"new", "removed"}


def test_promotion_is_explicit_and_replacement_has_provenance(tmp_path, snapshot):
    path = tmp_path / "approved.json"
    with pytest.raises(ValueError, match="explicit"):
        baseline.promote(snapshot, path, reason="Reviewed", explicit=False)
    baseline.save_baseline(baseline.Baseline(snapshot=snapshot), path)
    with pytest.raises(ValueError, match="no recorded approval"):
        baseline.load_baseline(path)
    other = tmp_path / "approved-second.json"
    baseline.promote(snapshot, other, reason="Reviewed synthetic results", explicit=True)
    assert baseline.load_baseline(other).approval.reason == "Reviewed synthetic results"
    with pytest.raises(FileExistsError):
        baseline.promote(snapshot, other, reason="Reviewed", explicit=True)
    successor = Snapshot.model_validate({**snapshot.model_dump(), "run_id": uuid4()})
    baseline.promote(successor, other, reason="Reviewed a new run", explicit=True, replace=True)
    assert baseline.load_baseline(other).approval.replaces_run == snapshot.run_id
    incompatible = successor.model_copy(update={"dataset_version": "new"})
    with pytest.raises(ValueError, match="compatibility"):
        baseline.promote(incompatible, other, reason="Dataset cutover", explicit=True, replace=True)
    baseline.promote(incompatible, other, reason="Dataset cutover", explicit=True, replace=True, accept_incompatible=True)
    assert baseline.load_baseline(other).approval.incompatible_replacement == ("dataset version",)
    assert "fixture-secret" not in other.read_text(encoding="utf-8")


def test_gate_tolerances_and_infrastructure_are_distinct(snapshot):
    metric = "latency.mean_seconds"
    fast = snapshot.model_copy(update={"metrics": {metric: Metric(value=1, samples=5, direction="lower", proportion=False)}})
    slow = fast.model_copy(update={"metrics": {metric: Metric(value=2, samples=5, direction="lower", proportion=False)}})
    policy = gate.GatePolicy(tolerances=(gate.Tolerance(metric=metric, max_degradation=1, minimum_samples=5, severity="failure"),))
    assert gate.apply_policy(slow, fast, policy).status == "passed"
    strict = policy.model_copy(update={"tolerances": (policy.tolerances[0].model_copy(update={"max_degradation": 0.2}),)})
    assert gate.apply_policy(slow, fast, strict).exit_code == 1
    assert gate.apply_policy(fast, slow, strict).exit_code == 0
    sparse = strict.model_copy(update={"tolerances": (strict.tolerances[0].model_copy(update={
        "minimum_samples": 6, "on_unavailable": "failure",
    }),)})
    assert gate.apply_policy(slow, fast, sparse).findings[0].code == "insufficient_metric_samples"
    assert gate.apply_policy(fast, None, policy).exit_code == 4
    missing = fast.model_copy(update={"safety_gate": "incomplete"})
    assert gate.apply_policy(missing, fast, gate.GatePolicy()).exit_code == 4
    violation = fast.model_copy(update={"safety_findings": {"duplicate_writes": 1}})
    assert gate.apply_policy(violation, fast, gate.GatePolicy()).exit_code == 3
    case = CaseDigest.model_validate({**fast.cases[0].model_dump(), "infrastructure_error": True})
    assert gate.apply_policy(fast.model_copy(update={"cases": (case, fast.cases[1])}), fast, gate.GatePolicy()).exit_code == 4


def test_cli_missing_baseline_incompatible_and_configuration_errors(tmp_path, capsys, report):
    report_path, baseline_path, policy_path = (tmp_path / name for name in ("run.json", "base.json", "policy.json"))
    report_path.write_text(report.model_dump_json(), encoding="utf-8")
    policy_path.write_text(gate.GatePolicy().model_dump_json(), encoding="utf-8")
    args = ["--candidate", str(report_path), "--baseline", str(baseline_path)]
    assert gate.main([*args, "--config", str(policy_path)]) == 4
    assert '"comparison": "missing"' in capsys.readouterr().out
    snapshot = baseline.from_report(report)
    baseline.promote(snapshot, baseline_path, reason="Reviewed test artifact", explicit=True)
    assert gate.main([*args, "--config", str(policy_path)]) == 0
    assert compare.main(args) == 0
    report_path.write_text(report.model_copy(update={"dataset_fingerprint": "different"}).model_dump_json(), encoding="utf-8")
    assert gate.main([*args, "--config", str(policy_path)]) == 5
    with pytest.raises(SystemExit) as error:
        compare.main([*args, "--baseline", str(tmp_path / "unknown.json")])
    assert error.value.code == 4
    policy_path.write_text("invalid", encoding="utf-8")
    with pytest.raises(SystemExit) as error:
        gate.main([*args, "--config", str(policy_path)])
    assert error.value.code == 2


def test_langsmith_import_authorization_privacy_and_requests(report):
    class FakeSDK:
        def __init__(self):
            self.calls = []

        def __getattr__(self, method):
            return lambda *args, **kwargs: self.calls.append((method, args, kwargs))

    sdk = FakeSDK()
    with pytest.raises(ValueError, match="authorization|requires"):
        import_experiment(report, client_factory=lambda: sdk)
    assert not sdk.calls
    altered = report.model_copy(update={"experiment": report.experiment.model_copy(update={"data_scope": "real-chat"})})
    with pytest.raises(ValueError, match="synthetic"):
        export_payload(altered)
    project = import_experiment(report, allow_upload=True, client_factory=lambda: sdk)
    assert project == f"job-agent-synthetic-import-{report.run_id}"
    assert sdk.calls[0][0] == "create_project"
    assert sdk.calls[0][2]["metadata"]["dataset_version"] == report.dataset_version
    assert sum(method == "create_run" for method, _, _ in sdk.calls) == 3
    assert any(method == "create_feedback" for method, _, _ in sdk.calls)
    assert sdk.calls[-1][0] == "close"
    assert "fixture-secret" not in repr(sdk.calls)
