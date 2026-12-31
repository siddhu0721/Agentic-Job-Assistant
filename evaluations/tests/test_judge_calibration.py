import json

from evaluations.judging.calibration import SCRIPT, main, load_calibration, run_calibration
from evaluations.judging.judge import ScriptedJudges
from evaluations.judging.schemas import JudgeConfig


def test_calibration_dataset_is_provisional_and_validation_is_separate(capsys):
    dataset = load_calibration()
    assert dataset.annotation_status == "provisional"
    assert len(dataset.cases) == 20
    assert sum(item.split == "validation" for item in dataset.cases) == 6
    assert main(["--validate-only"]) == 0
    assert "validation: 6" in capsys.readouterr().out


def test_fixed_targets_do_not_contain_reference_labels_or_human_scores():
    replies = json.loads(SCRIPT.read_text(encoding="utf-8"))
    seen = []

    class InspectingJudge(ScriptedJudges):
        def transport_for(self, bundle):
            invoke = super().transport_for(bundle)

            def inspect(messages):
                payload = json.loads(messages[1][1])["evaluation_data"]
                seen.append(payload)
                assert "expected_scores" not in payload and "reference_claims" not in payload
                assert all(set(target) == {"id", "excerpt", "statement", "category"} for target in payload["claim_targets"])
                return invoke(messages)

            return inspect

    result = run_calibration(limit=1, scripted_judges=InspectingJudge(replies))
    assert len(seen) == 2 and len(seen[1]["claim_targets"]) == 2
    assert result["metrics"]["fixed_classification"]["agreement"]["value"] == 1


def test_calibration_keeps_missed_claims_and_classifier_errors_visible():
    result = run_calibration(config=JudgeConfig(mode="scripted"))
    metrics = result["metrics"]
    assert result["sample_count"] == 14 and result["annotation_status"] == "provisional"
    assert metrics["extraction"]["answer_coverage"]["value"] == 1
    assert metrics["extraction"]["missed_reference_claims"] == 1
    assert metrics["extraction"]["span_precision"]["value"] == 1
    assert metrics["fixed_classification"]["classification_coverage"]["value"] == 1
    assert metrics["fixed_classification"]["confusion"]["insufficient_evidence"]["contradicted"] == 1
    deadline = metrics["by_claim_category"]["deadline"]
    assert deadline["agreement"]["value"] == 0.5
    assert deadline["unsupported_precision"]["value"] == 1
    assert deadline["unsupported_recall"]["value"] == 1
    helpfulness = metrics["rubrics"]["helpfulness"]
    assert helpfulness["exact_agreement"]["numerator"] == 12
    assert helpfulness["mean_absolute_error"]["value"] == 2 / 14


def test_unassessed_validation_coverage_and_no_implicit_live_judge():
    validation = run_calibration(split="validation", config=JudgeConfig())
    assert validation["metrics"]["fixed_classification"]["classification_coverage"]["value"] == 0
    assert validation["metrics"]["fixed_classification"]["agreement"]["value"] is None
    assert main(["--judge", "live"]) == 2
