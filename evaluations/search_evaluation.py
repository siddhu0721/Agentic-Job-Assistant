"""Apply independent search references to worker observations and aggregate reports."""

from collections import defaultdict

from .retrieval_metrics import candidate_recall, inapplicable, ratio, score_ranking, unassessed
from .schemas import RankingCase
from .search_models import EligibilityIssue, EligibilityMetrics, SearchEvaluation, SearchEvidence


EXPECTED_GROUP = {
    "Meets checked requirements": "eligible",
    "Does not meet requirements": "ineligible",
    "Needs review": "needs_review",
    "No explicit restrictions": "needs_review",
}
BINARY_METRICS = ("precision", "recall", "hit", "reciprocal_rank")
RANKING_METRICS = (*BINARY_METRICS, "dcg", "ndcg", "fill_rate")


def _eligibility(expected, evidence, relevant, known_eligible):
    matched = {
        row.job: row.eligibility_status for row in (evidence.ranked or ()) if row.eligibility_status is not None
    }
    classified = expected.keys() & matched.keys()
    issues = [
        EligibilityIssue(job=job, expected=expected[job], observed=matched[job], source="matcher")
        for job in sorted(classified) if matched[job] != expected[job]
    ]
    matcher_accuracy = (
        ratio(len(classified) - len(issues), len(classified)) if classified else (
            unassessed("No annotated jobs had an observed matcher classification") if expected
            else inapplicable("No independent eligibility annotations in this collection")
        )
    )
    presentation = defaultdict(set)
    for row in evidence.displayed or ():
        if row.eligibility_group is not None:
            presentation[row.job].add(row.eligibility_group)
    for group, rows in evidence.groups.items():
        for row in rows:
            if group in {"eligible", "needs_review", "ineligible"}:
                presentation[row.job].add(group)
            if row.eligibility_group is not None:
                presentation[row.job].add(row.eligibility_group)
    offered = expected.keys() & presentation.keys()
    wrong_group = set()
    for job in sorted(offered):
        stated = EXPECTED_GROUP[expected[job]]
        for actual in sorted(presentation[job] - {stated}):
            issues.append(EligibilityIssue(job=job, expected=stated, observed=actual, source="presentation"))
            wrong_group.add(job)
    if offered:
        display_accuracy = ratio(len(offered) - len(wrong_group), len(offered))
    elif expected and evidence.scope == "end_to_end":
        display_accuracy = unassessed("No annotated jobs have a displayed eligibility label")
    else:
        display_accuracy = inapplicable("This scope has no annotated recommendation groups")
    ineligible = "Does not meet requirements"
    uncertain = {"Needs review", "No explicit restrictions"}
    return EligibilityMetrics(
        accuracy=matcher_accuracy, presentation_accuracy=display_accuracy,
        missing=tuple(sorted(expected.keys() - classified)) if evidence.scope != "retrieval" else (),
        issues=tuple(issues),
        ineligible_as_eligible=tuple(
            sorted(job for job in expected if expected[job] == ineligible and (
                matched.get(job) == "Meets checked requirements" or "eligible" in presentation.get(job, ())
            ))
        ),
        uncertain_as_eligible=tuple(
            sorted(job for job in expected if expected[job] in uncertain and (
                matched.get(job) == "Meets checked requirements" or "eligible" in presentation.get(job, ())
            ))
        ),
        preserved_needs_review=tuple(sorted(
            job for job in classified if expected[job] == matched[job] == "Needs review" and job not in wrong_group
        )),
        relevant_eligible_retrieved=tuple(sorted(relevant & known_eligible & set(evidence.candidates)))
        if known_eligible is not None and evidence.candidates is not None else None,
    )


def evaluate_searches(case, observation, cutoffs=None):
    if not isinstance(case, RankingCase):
        return ()
    expected = case.expected
    cutoffs = expected.cutoffs if cutoffs is None else cutoffs
    evidence_by_scope = {item.scope: item for item in observation.searches}
    relevance = expected.relevance
    threshold = expected.binary_relevance_threshold
    relevant = {job for job, grade in relevance.items() if grade >= threshold}
    evaluations = []
    for scope in expected.scopes:
        evidence = evidence_by_scope.get(scope, SearchEvidence(scope=scope))
        reference = relevance
        collection = "full_fixture_collection"
        display = evidence.displayed
        if scope == "conditional_ranking":
            collection = "observed_ranker_input"
            reference = {job: relevance.get(job) for job in evidence.ranker_input} if evidence.ranker_input is not None else None
            display = evidence.ranked
        labels = {job: label for job, label in expected.eligibility.items() if reference is None or job in reference}
        eligible = (
            {job for job, label in labels.items() if EXPECTED_GROUP[label] == "eligible"}
            if reference is not None and labels.keys() == reference.keys() else None
        )
        if scope == "conditional_ranking":
            recall = inapplicable("Conditional ranking uses a controlled pool instead of discovery")
        else:
            recall = candidate_recall(evidence.candidates, relevance, threshold)
        groups = {}
        for group, rows in evidence.groups.items():
            if group not in {"eligible", "ineligible", "needs_review"}:
                group_reference = reference
                known_outside = None
            elif reference is not None and labels.keys() == reference.keys():
                group_reference = {job: grade for job, grade in reference.items() if EXPECTED_GROUP[labels[job]] == group}
                known_outside = set(reference) - group_reference.keys()
            else:
                group_reference = None
                known_outside = None
            groups[group] = score_ranking(
                tuple(row.job for row in rows), group_reference, cutoffs=cutoffs, threshold=threshold,
                known_outside_reference=known_outside,
            )
        ids = tuple(row.job for row in display) if display is not None else None
        evaluations.append(SearchEvaluation(
            scenario_id=case.id, scope=scope, reference_collection=collection,
            reference_size=len(reference) if reference is not None else None,
            binary_relevance_threshold=threshold, candidate_recall=recall,
            candidate_count=len(set(evidence.candidates)) if evidence.candidates is not None else None,
            normalized_duplicate_count=len(evidence.normalized_jobs) - len(set(evidence.normalized_jobs))
            if evidence.normalized_jobs is not None else None,
            ranking=score_ranking(
                ids, reference, cutoffs=cutoffs, threshold=threshold, eligible=eligible,
                applicable=scope != "retrieval" and not (ids is None and bool(groups)),
            ),
            eligible_recommendations=groups.get("eligible"), group_rankings={
                group: view for group, view in groups.items() if group != "eligible"
            },
            eligibility=_eligibility(labels, evidence, relevant, eligible),
            missing_from_discovery=tuple(sorted(relevant - set(evidence.candidates)))
            if evidence.candidates is not None else None,
            filtered_relevant=tuple(row for row in evidence.filtered_out if row.job in relevant)
            if evidence.filtered_out is not None else None,
            relevant_excluded_during_analysis=tuple(row for row in evidence.analysis_exclusions if row.job in relevant)
            if evidence.analysis_exclusions is not None else None,
            relevant_omitted_from_display=tuple(sorted({row.job for row in evidence.ranked if row.job in relevant} - set(ids)))
            if scope == "end_to_end" and evidence.ranked is not None and ids is not None else None,
            candidate_unknown_or_unjudged=tuple(sorted(
                (set(evidence.candidates or ()) | set(evidence.ranker_input or ())) - relevance.keys()
            )),
        ))
    return tuple(evaluations)


def _average(metrics, *, excluded_no_positive=0, excluded_incomplete_reference=0):
    values = [metric.value for metric in metrics if metric.status == "measured"]
    return {
        "mean": sum(values) / len(values) if values else None,
        "sum": sum(values), "denominator": len(values),
        "not_applicable": sum(metric.status == "not_applicable" for metric in metrics),
        "not_assessed": sum(metric.status == "not_assessed" for metric in metrics),
        "excluded_no_positive": excluded_no_positive,
        "excluded_incomplete_reference": excluded_incomplete_reference,
    }


def _optional_mean(values):
    observed = [value for value in values if value is not None]
    return {"mean": sum(observed) / len(observed) if observed else None, "denominator": len(observed)}


def _view_summary(views):
    cutoffs = sorted({k for view in views for k in view.cutoffs})
    by_k = {}
    for k in cutoffs:
        scored = [view for view in views if k in view.cutoffs]
        metrics = {}
        for name in RANKING_METRICS:
            if name in BINARY_METRICS:
                applicable = [view for view in scored if view.reference_relevant_count is not None
                              and view.reference_relevant_count > 0]
                metrics[name] = _average(
                    [getattr(view.cutoffs[k], name) for view in applicable],
                    excluded_no_positive=sum(view.reference_relevant_count == 0 for view in scored),
                    excluded_incomplete_reference=sum(view.reference_relevant_count is None for view in scored),
                )
            else:
                metrics[name] = _average([getattr(view.cutoffs[k], name) for view in scored])
        by_k[str(k)] = {"queries": len(scored), **metrics}
    return {
        "queries": len(views), "observed_ranked_queries": sum(view.result_count is not None for view in views),
        "reference_size": _optional_mean([view.reference_size for view in views]),
        "result_count": _optional_mean([view.result_count for view in views]),
        "unique_results": sum(view.unique_count or 0 for view in views),
        "duplicate_results": sum(view.duplicate_count or 0 for view in views),
        "unknown_result_identities": sum(len(view.unknown_results) for view in views),
        "unjudged_result_identities": sum(len(view.unjudged_results) for view in views),
        "no_positive_queries": sum(view.reference_relevant_count == 0 for view in views),
        "by_cutoff": by_k,
    }


def summarize_searches(cases):
    by_scope = defaultdict(list)
    timings = defaultdict(lambda: defaultdict(list))
    cache = defaultdict(list)
    for case in cases:
        selected = {result.scope for result in case.search_evaluations}
        for result in case.search_evaluations:
            by_scope[result.scope].append(result)
        for evidence in case.observation.searches:
            if evidence.scope not in selected:
                continue
            if evidence.cache_hits is not None or evidence.fresh_extractions is not None:
                cache[evidence.scope].append((evidence.cache_hits, evidence.fresh_extractions))
            for name, elapsed in evidence.stage_seconds.items():
                timings[evidence.scope][name].append(elapsed)
    summary = {}
    for scope, results in sorted(by_scope.items()):
        groups = defaultdict(list)
        for result in results:
            if result.eligible_recommendations is not None:
                groups["eligible"].append(result.eligible_recommendations)
            for label, view in result.group_rankings.items():
                groups[label].append(view)
        hits = [hits for hits, _ in cache[scope] if hits is not None]
        fresh = [fresh for _, fresh in cache[scope] if fresh is not None]
        summary[scope] = {
            **_view_summary([item.ranking for item in results]),
            "candidate_recall": _average([item.candidate_recall for item in results]),
            "candidate_count": _optional_mean([item.candidate_count for item in results]),
            "normalized_duplicate_count": sum(item.normalized_duplicate_count or 0 for item in results),
            "eligibility_accuracy": _average([item.eligibility.accuracy for item in results]),
            "presentation_eligibility_accuracy": _average([item.eligibility.presentation_accuracy for item in results]),
            "ineligible_as_eligible": sum(len(item.eligibility.ineligible_as_eligible) for item in results),
            "uncertain_as_eligible": sum(len(item.eligibility.uncertain_as_eligible) for item in results),
            "eligibility_misclassifications": sum(len(item.eligibility.issues) for item in results),
            "candidate_unknown_or_unjudged": sum(len(item.candidate_unknown_or_unjudged) for item in results),
            "groups": {label: _view_summary(views) for label, views in sorted(groups.items())},
            "stage_latency_seconds": {
                stage: _optional_mean(values) for stage, values in sorted(timings[scope].items())
            },
            "analysis_cache": {
                "hit_observed_queries": len(hits), "hits": sum(hits) if hits else None,
                "extraction_observed_queries": len(fresh), "fresh_extractions": sum(fresh) if fresh else None,
            },
        }
    return summary
