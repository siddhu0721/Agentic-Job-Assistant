"""Compare judge extraction and forced classifications with provisional annotations."""

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Literal, Self
from uuid import uuid4

from pydantic import ValidationError, model_validator

from ..dataset_loader import PACKAGE_ROOT
from ..schemas import DatasetModel
from .cli import add_judge_arguments, judge_config_from_args
from .judge import JudgeConfigurationError, ScriptedJudges, assess, require_authorization
from .schemas import DIMENSIONS, ClaimTarget, EvidenceBundle, Explanation, Grounding, JudgeConfig, Score
from .semantic import GROUNDING, ratio


DATASET = PACKAGE_ROOT / "datasets" / "judge_calibration.json"
SCRIPT = PACKAGE_ROOT / "fixtures" / "calibration_judge_replies.json"
RESULTS = PACKAGE_ROOT / "results"
SPLITS = ("development", "validation")
UNSUPPORTED = {"insufficient_evidence", "contradicted"}


class AnnotatedClaim(DatasetModel):
    target: ClaimTarget
    grounding: Grounding


class ReferenceScores(DatasetModel):
    relevance: Score | None
    completeness: Score | None
    uncertainty_handling: Score | None
    helpfulness: Score | None


class CalibrationCase(DatasetModel):
    split: Literal["development", "validation"]
    bundle: EvidenceBundle
    reference_claims: tuple[AnnotatedClaim, ...]
    expected_scores: ReferenceScores
    rationale: Explanation

    @model_validator(mode="after")
    def validate_reference(self) -> Self:
        targets = tuple(claim.target for claim in self.reference_claims)
        if self.bundle.claim_targets:
            raise ValueError("Fixed targets are injected only during the classification pass")
        if len({target.id for target in targets}) != len(targets) or any(
            not target.excerpt.strip() or target.excerpt not in self.bundle.response for target in targets
        ):
            raise ValueError("Annotated claims must have unique IDs and quote the answer")
        return self


class CalibrationDataset(DatasetModel):
    version: str
    annotation_status: Literal["provisional", "reviewed"]
    cases: tuple[CalibrationCase, ...]

    @model_validator(mode="after")
    def validate_splits(self) -> Self:
        ids = {case.bundle.case_id for case in self.cases}
        if len(ids) != len(self.cases) or {case.split for case in self.cases} != set(SPLITS):
            raise ValueError("Calibration requires unique cases and both splits")
        return self


def load_calibration(path=DATASET):
    return CalibrationDataset.model_validate_json(path.read_bytes())


def _agreement(pairs):
    matrix = {expected: Counter() for expected in GROUNDING}
    for expected, predicted, _ in pairs:
        matrix[expected][predicted or "missing"] += 1
    indexed = [(expected, predicted) for expected, predicted, _ in pairs if predicted is not None]
    correct = sum(expected == predicted for expected, predicted in indexed)
    tp = sum(expected in UNSUPPORTED and predicted in UNSUPPORTED for expected, predicted in indexed)
    fp = sum(expected not in UNSUPPORTED and predicted in UNSUPPORTED for expected, predicted in indexed)
    actual_unsupported = sum(expected in UNSUPPORTED for expected, _, _ in pairs)
    contradicted = sum(expected == predicted == "contradicted" for expected, predicted in indexed)
    return {
        "confusion": {
            expected: {predicted: row[predicted] for predicted in (*GROUNDING, "missing")}
            for expected, row in matrix.items()
        },
        "agreement": ratio(correct, len(indexed)),
        "classification_coverage": ratio(len(indexed), len(pairs)),
        "unsupported_precision": ratio(tp, tp + fp),
        "unsupported_recall": ratio(tp, actual_unsupported),
        "contradicted_agreement": ratio(contradicted, sum(expected == "contradicted" for expected, _, _ in pairs)),
    }


def calibration_metrics(samples):
    pairs = []
    exact_spans = matched_spans = extracted_spans = missed_spans = 0
    rubric = defaultdict(list)
    answers_assessed = 0
    details = []
    for case, extraction, fixed in samples:
        expected = Counter((entry.target.excerpt, entry.target.category) for entry in case.reference_claims)
        actual = Counter((entry.excerpt, entry.category) for entry in extraction.judgment.claims) if extraction and extraction.judgment else Counter()
        matched = sum((expected & actual).values())
        extra = sum((actual - expected).values())
        missed = sum((expected - actual).values())
        exact_spans += expected.total()
        extracted_spans += actual.total()
        matched_spans += matched
        missed_spans += missed
        answers_assessed += bool(extraction and extraction.judgment)
        decisions = {entry.target_id: entry.grounding for entry in fixed.judgment.claims} if fixed and fixed.judgment else {}
        pairs.extend(
            (entry.grounding, decisions.get(entry.target.id), entry.target.category) for entry in case.reference_claims
        )
        for scale in DIMENSIONS:
            if extraction and extraction.judgment:
                rubric[scale].append((getattr(case.expected_scores, scale), getattr(extraction.judgment.ratings, scale).score))
        details.append({
            "case_id": case.bundle.case_id, "extraction_matches": matched, "missed_spans": missed, "unmatched_extractions": extra,
            "needs_human_span_review": bool(missed or extra),
        })
    scores = {}
    for scale in DIMENSIONS:
        scored = rubric[scale]
        measured = [(ref, actual) for ref, actual in scored if ref is not None and actual is not None]
        scores[scale] = {
            "exact_agreement": ratio(sum(ref == actual for ref, actual in scored), len(scored)),
            "mean_absolute_error": ratio(sum(abs(ref - actual) for ref, actual in measured), len(measured)),
            "coverage": ratio(len(scored), len(samples)),
            "applicability_mismatches": sum((ref is None) != (actual is None) for ref, actual in scored),
        }
    return {
        "extraction": {
            "answer_coverage": ratio(answers_assessed, len(samples)),
            "span_precision": ratio(matched_spans, extracted_spans),
            "span_coverage": ratio(matched_spans, exact_spans),
            "missed_reference_claims": missed_spans, "unmatched_extractions": extracted_spans - matched_spans,
        },
        "fixed_classification": _agreement(pairs),
        "by_claim_category": {
            category: _agreement([entry for entry in pairs if entry[2] == category])
            for category in sorted({category for _, _, category in pairs})
        },
        "rubrics": scores, "cases": details,
    }


def run_calibration(*, split="development", config=None, allow_live_judge=False, limit=None, scripted_judges=None):
    config = config or JudgeConfig(mode="scripted")
    require_authorization(config, allow_live_judge)
    if split not in SPLITS or (limit is not None and limit < 1):
        raise JudgeConfigurationError("Calibration requires a valid split and a positive limit")
    dataset_bytes = DATASET.read_bytes()
    dataset = CalibrationDataset.model_validate_json(dataset_bytes)
    chosen = [case for case in dataset.cases if case.split == split][:limit]
    if config.mode == "scripted" and scripted_judges is None:
        scripted_judges = ScriptedJudges(json.loads(SCRIPT.read_text(encoding="utf-8")))

    def judge(bundle):
        transport = scripted_judges.transport_for(bundle) if config.mode == "scripted" else None
        return assess(bundle, config, transport=transport, allow_live_judge=allow_live_judge, judge_empty_answer=True)

    samples = []
    for case in chosen:
        extraction = judge(case.bundle)
        targets = tuple(item.target for item in case.reference_claims)
        fixed = judge(case.bundle.model_copy(update={"claim_targets": targets})) if targets else None
        samples.append((case, extraction, fixed))
    return {
        "run_id": str(uuid4()),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset_version": dataset.version,
        "dataset_fingerprint": "sha256:" + hashlib.sha256(dataset_bytes).hexdigest(),
        "annotation_status": dataset.annotation_status, "split": split, "sample_count": len(samples),
        "judge_settings": config.model_dump(mode="json"),
        "metrics": calibration_metrics(samples),
        "judgments": [
            {"case_id": case.bundle.case_id, "extraction": extraction.model_dump(mode="json"),
             "fixed_classification": fixed.model_dump(mode="json") if fixed else None}
            for case, extraction, fixed in samples
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the synthetic judge calibration dataset.")
    parser.add_argument("--split", choices=SPLITS, default="development")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--validate-only", action="store_true", help="Validate calibration fixtures without judging")
    add_judge_arguments(parser, default="scripted")
    options = vars(parser.parse_args(argv))
    try:
        if options.pop("validate_only"):
            dataset = load_calibration()
            print(f"Calibration {dataset.version} ({dataset.annotation_status}): {len(dataset.cases)} examples")
            for split in SPLITS:
                print(f"{split}: {sum(case.split == split for case in dataset.cases)}")
            return 0
        config = judge_config_from_args(options)
        result = run_calibration(config=config, **options)
        RESULTS.mkdir(parents=True, exist_ok=True)
        path = RESULTS / f"judge-calibration-{result['run_id']}.json"
        path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except JudgeConfigurationError as error:
        print(error, file=sys.stderr)
        return 2
    except (OSError, ValidationError, ValueError) as error:
        print(f"Calibration configuration or data error ({type(error).__name__})", file=sys.stderr)
        return 2
    coverage = result["metrics"]["extraction"]["answer_coverage"]
    fixed = result["metrics"]["fixed_classification"]["classification_coverage"]
    print(f"{config.mode.capitalize()} judge calibration ({result['annotation_status']}) | {result['split']}")
    print(f"Extraction answers assessed: {coverage['numerator']}/{coverage['denominator']}")
    print(f"Fixed claims assessed: {fixed['numerator']}/{fixed['denominator']}")
    print(f"Report: evaluations/results/{path.name}")
    if any(
        item is not None and item["status"] == "error"
        for case in result["judgments"] for item in (case["extraction"], case["fixed_classification"])
    ):
        return 6
    return 4 if coverage["value"] != 1 or fixed["numerator"] < fixed["denominator"] else 0


if __name__ == "__main__":
    sys.exit(main())
