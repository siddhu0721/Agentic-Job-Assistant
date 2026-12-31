"""Search evidence from workers and scored views produced in the evaluator."""

from typing import Literal

from pydantic import Field

from .schemas import DatasetModel, SearchScope


class ProviderResult(DatasetModel):
    source: str
    endpoint: Literal["board", "lead_search", "posting"]
    outcome: str
    http_status: int | None = None
    jobs: tuple[str, ...] = ()


class JobExclusion(DatasetModel):
    job: str
    reason: str


class RankedListing(DatasetModel):
    job: str
    eligibility_status: str | None = None
    eligibility_group: str | None = None
    score: float | None = None


class SearchEvidence(DatasetModel):
    scope: SearchScope
    provider_results: tuple[ProviderResult, ...] | None = None
    normalized_jobs: tuple[str, ...] | None = None
    candidates: tuple[str, ...] | None = None
    filtered_out: tuple[JobExclusion, ...] | None = None
    analysis_input: tuple[str, ...] | None = None
    analysis_attempted: tuple[str, ...] | None = None
    analysis_exclusions: tuple[JobExclusion, ...] | None = None
    ranker_input: tuple[str, ...] | None = None
    ranked: tuple[RankedListing, ...] | None = None
    displayed: tuple[RankedListing, ...] | None = None
    groups: dict[str, tuple[RankedListing, ...]] = Field(default_factory=dict)
    provider_failures: tuple[str, ...] = ()
    stage_seconds: dict[str, float] = Field(default_factory=dict)
    cache_hits: int | None = None
    fresh_extractions: int | None = None


class Metric(DatasetModel):
    status: Literal["measured", "not_applicable", "not_assessed"]
    value: float | None = None
    numerator: float | None = None
    denominator: float | None = None
    reason: str | None = None


class CutoffResult(DatasetModel):
    cutoff: int
    positions: int | None = None
    relevant_unique: int | None = None
    eligible_relevant_unique: int | None = None
    precision: Metric
    recall: Metric
    hit: Metric
    reciprocal_rank: Metric
    dcg: Metric
    idcg: Metric
    ndcg: Metric
    fill_rate: Metric
    irrelevant: tuple[str, ...] = ()
    relevant_below_cutoff: tuple[str, ...] = ()


class RankingView(DatasetModel):
    reference_size: int | None
    reference_relevant_count: int | None
    result_count: int | None
    unique_count: int | None
    duplicate_count: int | None
    unknown_results: tuple[str, ...] = ()
    unjudged_results: tuple[str, ...] = ()
    unjudged_reference: tuple[str, ...] = ()
    cutoffs: dict[int, CutoffResult]


class EligibilityIssue(DatasetModel):
    job: str
    expected: str
    observed: str
    source: Literal["matcher", "presentation"]


class EligibilityMetrics(DatasetModel):
    accuracy: Metric
    presentation_accuracy: Metric
    missing: tuple[str, ...] = ()
    issues: tuple[EligibilityIssue, ...] = ()
    ineligible_as_eligible: tuple[str, ...] = ()
    uncertain_as_eligible: tuple[str, ...] = ()
    preserved_needs_review: tuple[str, ...] = ()
    relevant_eligible_retrieved: tuple[str, ...] | None = None


class SearchEvaluation(DatasetModel):
    scenario_id: str
    scope: SearchScope
    reference_collection: Literal["full_fixture_collection", "observed_ranker_input"]
    reference_size: int | None
    binary_relevance_threshold: int
    candidate_recall: Metric
    candidate_count: int | None = None
    normalized_duplicate_count: int | None = None
    ranking: RankingView
    eligible_recommendations: RankingView | None = None
    group_rankings: dict[str, RankingView] = Field(default_factory=dict)
    eligibility: EligibilityMetrics
    missing_from_discovery: tuple[str, ...] | None = None
    filtered_relevant: tuple[JobExclusion, ...] | None = None
    relevant_excluded_during_analysis: tuple[JobExclusion, ...] | None = None
    relevant_omitted_from_display: tuple[str, ...] | None = None
    candidate_unknown_or_unjudged: tuple[str, ...] = ()
