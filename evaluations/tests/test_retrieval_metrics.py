from math import log2

import pytest

from evaluations.dataset_loader import load_dataset
from evaluations.observations import EvaluationCaseResult, ExecutionObservation
from evaluations.retrieval_metrics import candidate_recall, discounted_gain, score_ranking
from evaluations.search_evaluation import evaluate_searches, summarize_searches
from evaluations.search_models import RankedListing, SearchEvidence


def test_perfect_ranking_and_hand_calculated_dcg():
    grades = {"top": 3, "good": 2, "partial": 1, "irrelevant": 0}
    result = score_ranking(tuple(grades), grades, cutoffs=(1, 3))
    at_three = result.cutoffs[3]
    assert at_three.precision.value == pytest.approx(2 / 3)
    assert at_three.recall.value == at_three.hit.value == at_three.reciprocal_rank.value == 1
    ideal = 7 + 3 / log2(3) + 1 / 2
    assert discounted_gain([3, 2, 1]) == pytest.approx(ideal)
    assert at_three.dcg.value == at_three.idcg.value == pytest.approx(ideal)
    assert at_three.ndcg.value == 1


def test_completely_irrelevant_and_inverted_ranking():
    grades = {"wrong": 0, "right": 3}
    bad = score_ranking(("wrong",), grades, cutoffs=(1,))
    at_one = bad.cutoffs[1]
    assert at_one.precision.value == at_one.recall.value == at_one.ndcg.value == 0
    assert at_one.hit.value == at_one.reciprocal_rank.value == 0
    weak = score_ranking(("wrong", "right"), grades, cutoffs=(2,)).cutoffs[2]
    strong = score_ranking(("right", "wrong"), grades, cutoffs=(2,)).cutoffs[2]
    assert weak.precision.value == strong.precision.value == 0.5
    assert weak.reciprocal_rank.value == 0.5
    assert weak.ndcg.value == pytest.approx(1 / log2(3))
    assert strong.ndcg.value == 1
    assert weak.irrelevant == ("wrong",)


def test_candidate_recall_deduplicates_and_keeps_missing_relevant_jobs():
    grades = {"found": 3, "missed": 2, "weak": 1}
    result = candidate_recall(("found", "found", "weak"), grades, threshold=2)
    assert result.numerator == 1 and result.denominator == 2
    assert result.value == 0.5
    assert candidate_recall(("unknown",), grades, threshold=2).status == "not_assessed"
    assert candidate_recall((), {"weak": 1}, threshold=2).status == "not_applicable"


def test_empty_results_on_positive_corpus_are_zero_not_missing():
    metrics = score_ranking((), {"good": 3}, cutoffs=(1, 10))
    assert metrics.result_count == metrics.unique_count == 0
    for cutoff in metrics.cutoffs.values():
        assert cutoff.positions == 0
        assert cutoff.precision.value == cutoff.recall.value == cutoff.fill_rate.value == cutoff.ndcg.value == 0
    missing = score_ranking(None, {"good": 3}, cutoffs=(1,))
    assert missing.result_count is None and missing.cutoffs[1].ndcg.status == "not_assessed"


@pytest.mark.parametrize("grades,ranking", [({}, ()), ({"off": 0}, ("off",))])
def test_no_positives_and_zero_ideal_gain(grades, ranking):
    result = score_ranking(ranking, grades, cutoffs=(1,))
    values = result.cutoffs[1]
    assert result.reference_relevant_count == 0
    assert values.recall.status == values.ndcg.status == "not_applicable"
    assert values.idcg.value == values.dcg.value == 0
    assert values.precision.value == values.hit.value == values.reciprocal_rank.value == 0


def test_no_binary_positives_can_still_have_graded_gain():
    result = score_ranking(("weak",), {"weak": 1}, cutoffs=(1,), threshold=2).cutoffs[1]
    assert result.recall.value is None
    assert result.ndcg.value == 1
    threshold_one = score_ranking(("weak",), {"weak": 1}, cutoffs=(1,), threshold=1).cutoffs[1]
    assert threshold_one.recall.value == 1


@pytest.mark.parametrize("ks", [(), (0,), (-1,), (1.5,), (True,), (1, 1)])
def test_invalid_cutoffs(ks):
    with pytest.raises(ValueError, match="cutoff"):
        score_ranking((), {}, cutoffs=ks)


def test_fixed_k_and_fewer_results_than_cutoff_and_corpus():
    result = score_ranking(("good",), {"good": 2, "off": 0}, cutoffs=(10,))
    metric = result.cutoffs[10]
    assert result.result_count == 1
    assert metric.precision.numerator == 1 and metric.precision.denominator == 10
    assert metric.precision.value == metric.fill_rate.value == 0.1
    assert metric.recall.value == metric.ndcg.value == 1


def test_duplicate_keeps_its_slot_and_never_adds_gain():
    grades = {"strong": 3, "other": 2}
    duplicate = score_ranking(("strong", "strong", "other"), grades, cutoffs=(2, 3))
    ideal = 7 + 3 / log2(3)
    assert duplicate.result_count == 3 and duplicate.unique_count == 2 and duplicate.duplicate_count == 1
    assert duplicate.cutoffs[2].recall.value == duplicate.cutoffs[2].precision.value == 0.5
    assert duplicate.cutoffs[2].dcg.value == 7
    assert duplicate.cutoffs[3].dcg.value == pytest.approx(7 + 3 / 2)
    assert duplicate.cutoffs[3].ndcg.value == pytest.approx((7 + 3 / 2) / ideal)
    assert duplicate.cutoffs[3].ndcg.value < 1


def test_unknown_prefix_and_unjudged_reference_are_kept_distinct():
    unknown = score_ranking(("known", "stranger"), {"known": 3}, cutoffs=(1, 3))
    assert unknown.unknown_results == ("stranger",) and unknown.unjudged_results == ()
    assert unknown.cutoffs[1].ndcg.value == 1
    assert unknown.cutoffs[3].precision.status == unknown.cutoffs[3].ndcg.status == "not_assessed"
    assert unknown.cutoffs[3].idcg.value == 7 and unknown.cutoffs[3].fill_rate.value == pytest.approx(2 / 3)
    unjudged = score_ranking(("known", "unreviewed"), {"known": 3, "unreviewed": None}, cutoffs=(1, 3))
    assert unjudged.unknown_results == () and unjudged.unjudged_results == ("unreviewed",)
    assert unjudged.reference_relevant_count is None
    assert unjudged.cutoffs[1].precision.value == 1
    assert unjudged.cutoffs[1].recall.status == unjudged.cutoffs[1].idcg.status == "not_assessed"
    assert unjudged.cutoffs[3].dcg.status == "not_assessed"


def test_equal_relevance_orders_score_equally():
    grades = {"one": 3, "two": 3, "related": 2}
    a = score_ranking(("one", "two", "related"), grades).cutoffs[3]
    b = score_ranking(("two", "one", "related"), grades).cutoffs[3]
    assert a.ndcg.value == b.ndcg.value == 1


def row(job, status=None, group=None):
    return RankedListing(job=job, eligibility_status=status, eligibility_group=group)


def test_conditional_ranker_gets_its_own_ideal_despite_provider_omissions():
    case = load_dataset().get_case("ranking-05")
    job = row("analytics-fresh")
    observation = ExecutionObservation(searches=(
        SearchEvidence(scope="retrieval", candidates=(job.job,)),
        SearchEvidence(scope="conditional_ranking", ranker_input=(job.job,), ranked=(job,)),
        SearchEvidence(scope="end_to_end", candidates=(job.job,), ranked=(job,), displayed=(job,)),
    ))
    retrieval, conditional, end = evaluate_searches(case, observation, cutoffs=(3,))
    assert retrieval.candidate_recall.value == 0.5
    assert retrieval.ranking.cutoffs[3].ndcg.status == "not_applicable"
    assert conditional.reference_size == 1 and conditional.ranking.cutoffs[3].ndcg.value == 1
    assert conditional.ranking.cutoffs[3].recall.value == 1
    assert end.reference_size == 4 and end.ranking.cutoffs[3].recall.value == 0.5
    assert end.ranking.cutoffs[3].ndcg.value == pytest.approx(7 / (7 + 7 / log2(3)))
    assert end.missing_from_discovery == ("analytics-gap",)


def test_incorrect_eligibility_and_explicitly_separated_groups():
    case = load_dataset().get_case("ranking-08")
    exact = row("ai-grad", "Meets checked requirements", "eligible")
    wrong = row("ai-senior", "Meets checked requirements", "eligible")
    ambiguous = row("ai-research-review", "Needs review", "eligible")
    grouped = SearchEvidence(
        scope="end_to_end", ranked=(exact, wrong, ambiguous), groups={"eligible": (exact, wrong, ambiguous)},
    )
    result = evaluate_searches(case, ExecutionObservation(searches=(grouped,)), cutoffs=(3,))[-1]
    assert result.ranking.cutoffs[3].ndcg.status == "not_applicable"
    assert result.eligibility.accuracy.value == 2 / 3
    assert result.eligibility.ineligible_as_eligible == ("ai-senior",)
    assert result.eligibility.uncertain_as_eligible == ("ai-research-review",)
    assert not result.eligibility.preserved_needs_review
    eligible = result.eligible_recommendations
    assert eligible.reference_size == 1 and eligible.unknown_results == ()
    assert eligible.cutoffs[3].precision.value == pytest.approx(1 / 3)
    ineligible = row("ai-senior", "Does not meet requirements", "ineligible")
    ambiguous = row("ai-research-review", "Needs review", "needs_review")
    separate = grouped.model_copy(update={
        "ranked": (exact, ineligible, ambiguous),
        "groups": {"eligible": (exact,), "ineligible": (ineligible,), "needs_review": (ambiguous,)},
    })
    result = evaluate_searches(case, ExecutionObservation(searches=(separate,)), cutoffs=(1,))[-1]
    assert result.eligibility.accuracy.value == result.eligibility.presentation_accuracy.value == 1
    assert not result.eligibility.ineligible_as_eligible
    assert result.eligibility.preserved_needs_review == ("ai-research-review",)
    assert result.group_rankings["ineligible"].cutoffs[1].ndcg.value == 1


def test_aggregation_excludes_undefined_results_and_keeps_scopes_separate():
    dataset = load_dataset()
    cases = []
    inputs = (
        ("ranking-06", ()),
        ("ranking-03", (row("ai-grad"),)),
        ("ranking-07", (row("geo-grad"), row("backend-remote"))),
        ("ranking-01", (row("unknown"),)),
        ("ranking-02", None),
    )
    for case_id, displayed in inputs:
        case = dataset.get_case(case_id)
        observation = ExecutionObservation(searches=(SearchEvidence(scope="end_to_end", displayed=displayed),))
        cases.append(EvaluationCaseResult(
            case_id=case_id, category="ranking", split="development", repetition=1, dataset_version="1.2.0",
            mode="scripted", status="not_assessed", observation=observation, checks=(),
            search_evaluations=evaluate_searches(case, observation, cutoffs=(1,)),
        ))
    aggregate = summarize_searches(cases)
    end = aggregate["end_to_end"]["by_cutoff"]["1"]
    assert end["precision"]["mean"] == 0.5 and end["precision"]["denominator"] == 2
    assert end["precision"]["excluded_no_positive"] == 1 and end["precision"]["not_assessed"] == 2
    assert end["ndcg"]["mean"] == 0.5 and end["ndcg"]["not_applicable"] == 1
    assert aggregate["end_to_end"]["unknown_result_identities"] == 1
    assert aggregate["conditional_ranking"]["by_cutoff"]["1"]["ndcg"]["denominator"] == 0
    assert aggregate["retrieval"]["by_cutoff"]["1"]["ndcg"]["not_applicable"] == len(inputs)


def test_stage_and_cache_denominators_use_selected_and_observed_scope():
    case = load_dataset().get_case("ranking-07")
    only_retrieval = case.model_copy(update={
        "expected": case.expected.model_copy(update={"scopes": ("retrieval",)}),
    })
    observation = ExecutionObservation(searches=(
        SearchEvidence(scope="retrieval", stage_seconds={"discovery": 2}),
        SearchEvidence(scope="end_to_end", stage_seconds={"end_to_end": 5}, cache_hits=0),
    ))
    cases = [
        EvaluationCaseResult(
            case_id=selected.id, category="ranking", split="development", repetition=i, dataset_version="1.2.0",
            mode="scripted", status="not_assessed", observation=observation, checks=(),
            search_evaluations=evaluate_searches(selected, observation, cutoffs=(1,)),
        )
        for i, selected in enumerate((case, only_retrieval), 1)
    ]
    metrics = summarize_searches(cases)
    assert metrics["retrieval"]["stage_latency_seconds"]["discovery"]["denominator"] == 2
    assert metrics["end_to_end"]["stage_latency_seconds"]["end_to_end"]["denominator"] == 1
    assert metrics["end_to_end"]["analysis_cache"] == {
        "hit_observed_queries": 1, "hits": 0, "extraction_observed_queries": 0, "fresh_extractions": None,
    }
