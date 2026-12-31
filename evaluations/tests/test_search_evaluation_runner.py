import pytest

from evaluations.dataset_loader import load_dataset
from evaluations.runner import ConfigurationError, run_evaluation
from evaluations.simulation import SimulationCatalog


def test_ranking_worker_receives_search_inputs_without_reference_answers():
    dataset = load_dataset()
    case = dataset.get_case("ranking-05")
    worker = SimulationCatalog.load().worker_input(case.id, case.category, "scripted", dataset.load_input(case.id))
    packet = worker.model_dump(mode="json")
    assert packet["input"]["search"]["ranking_candidates"] == ["analytics-fresh"]
    assert set(packet["jobs"]) == set(case.expected.relevance)
    assert "expected" not in packet and "relevance" not in packet["input"]
    assert "eligibility" not in packet["input"]["search"]
    assert "cutoffs" not in packet["input"]["search"]


@pytest.mark.parametrize("cutoffs", [(0,), (3, 3)])
def test_runner_rejects_invalid_cutoff_overrides(cutoffs):
    with pytest.raises(ConfigurationError, match="cutoff"):
        run_evaluation(category="ranking", cutoffs=cutoffs)


@pytest.fixture(scope="module")
def role_search_run():
    return run_evaluation(case_ids=("ranking-01", "ranking-02"), timeout=90)


@pytest.mark.parametrize(("case_id", "unrelated", "matching"), [
    ("ranking-01", "frontend-off-target", ("backend-platform", "backend-support")),
    ("ranking-02", "sales-geodata", ("geo-grad", "geo-associate")),
])
def test_end_to_end_role_search_filters_unrelated_jobs_before_ranking(role_search_run, case_id, unrelated, matching):
    case = next(case for case in role_search_run.cases if case.case_id == case_id)
    retrieval, conditional, end = case.observation.searches
    assert unrelated in retrieval.candidates and unrelated in conditional.ranker_input
    assert unrelated in end.candidates
    rejected, = end.filtered_out
    assert rejected.job == unrelated and rejected.reason == "Role does not match search criteria"
    assert set(end.ranker_input) == set(matching)
    assert case.observation.recommended_jobs == matching
    assert next(check for check in case.checks if check.name == "ranking_exclusions").status == "passed"
    assert case.status == "passed"


@pytest.fixture(scope="module")
def scoped_run():
    return run_evaluation(case_ids=("ranking-05", "ranking-06", "ranking-07", "ranking-08"), cutoffs=(1, 3))


def test_production_provider_stages_distinguish_duplicates_and_omissions(scoped_run):
    case = scoped_run.cases[0]
    assert case.case_id == "ranking-05" and case.observation.error is None
    retrieval, conditional, end = case.observation.searches
    assert retrieval.normalized_jobs == ("analytics-fresh", "analytics-fresh")
    assert retrieval.candidates == end.candidates == ("analytics-fresh",)
    assert conditional.ranker_input == end.analysis_input == end.analysis_attempted == ("analytics-fresh",)
    assert conditional.cache_hits == end.cache_hits == 0 and conditional.fresh_extractions == end.fresh_extractions == 1
    assert end.provider_failures == ("lever:granule-forge", "greenhouse:scarlet-hinge")
    assert any(event.endpoint == "posting" and event.http_status == 410 and event.jobs == ("analytics-expired",)
               for event in end.provider_results)
    assert set(end.stage_seconds) >= {"discovery", "filtering", "analysis", "ranking", "end_to_end"}
    retrieval_metrics, conditional_metrics, end_metrics = case.search_evaluations
    assert retrieval_metrics.candidate_recall.value == 0.5
    assert retrieval_metrics.missing_from_discovery == ("analytics-gap",)
    assert conditional_metrics.ranking.cutoffs[3].ndcg.value == 1
    assert end_metrics.ranking.cutoffs[3].ndcg.value < 1
    assert end_metrics.ranking.duplicate_count == 0
    assert retrieval_metrics.normalized_duplicate_count == 1


def test_production_empty_response_is_observed_and_excluded_from_positive_aggregates(scoped_run):
    case = scoped_run.cases[1]
    assert case.case_id == "ranking-06"
    assert case.observation.recommended_jobs == ()
    assert any(check.name == "empty_recommendations" and check.status == "passed" for check in case.checks)
    results = scoped_run.metrics["search_evaluation"]
    assert scoped_run.search_cutoffs_override == (1, 3)
    assert results["retrieval"]["candidate_recall"]["denominator"] == 3
    assert results["end_to_end"]["by_cutoff"]["3"]["precision"]["excluded_no_positive"] == 1
    assert results["end_to_end"]["by_cutoff"]["3"]["ndcg"]["not_applicable"] == 1
    assert set(results["end_to_end"]["by_cutoff"]) == {"1", "3"}


def test_ranker_inversion_and_legitimate_title_filter_have_different_evidence(scoped_run):
    inversion, eligibility = scoped_run.cases[2:]
    assert inversion.observation.ranked_jobs == ("geo-grad", "backend-remote")
    retrieval, conditional, end = inversion.search_evaluations
    assert retrieval.candidate_recall.value == 1
    assert conditional.ranking.cutoffs[1].relevant_below_cutoff == ("backend-remote",)
    assert end.ranking.cutoffs[1].irrelevant == ("geo-grad",)
    assert end.ranking.cutoffs[1].ndcg.value == 0
    assert inversion.status == "passed"  # Measured quality is not an invented gate.
    assert eligibility.observation.recommended_jobs == ("ai-grad",)
    end = eligibility.search_evaluations[-1]
    assert end.filtered_relevant[0].job == "open-skill-only"
    assert set(end.relevant_omitted_from_display) == {"ai-senior", "ai-research-review"}
    assert end.eligibility.preserved_needs_review == ("ai-research-review",)
    assert end.eligible_recommendations.cutoffs[1].recall.value == 1
    assert end.ranking.cutoffs[1].recall.value == 0.25
