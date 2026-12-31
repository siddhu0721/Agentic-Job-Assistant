"""Pure retrieval and ranking metrics for a closed, independently judged corpus."""

from collections.abc import Mapping, Sequence
from math import log2

from .schemas import DEFAULT_CUTOFFS
from .search_models import CutoffResult, Metric, RankingView


def validate_cutoffs(cutoffs: Sequence[int]) -> tuple[int, ...]:
    values = tuple(cutoffs)
    if not values or any(type(k) is not int or k < 1 for k in values):
        raise ValueError("ranking cutoffs must be positive integers")
    if len(set(values)) != len(values):
        raise ValueError("ranking cutoffs must be unique")
    return tuple(sorted(values))


def unassessed(reason):
    return Metric(status="not_assessed", reason=reason)


def inapplicable(reason, *, denominator=None):
    return Metric(status="not_applicable", reason=reason, denominator=denominator)


def ratio(numerator, denominator, *, undefined="The denominator is zero"):
    if not denominator:
        return inapplicable(undefined, denominator=0)
    return Metric(status="measured", value=numerator / denominator, numerator=numerator, denominator=denominator)


def measured(value):
    return Metric(status="measured", value=value)


def discounted_gain(grades):
    """Exponential gain with base-2 discount and one-based positions."""
    return sum((2 ** grade - 1) / log2(position + 1) for position, grade in enumerate(grades, 1))


def candidate_recall(candidates, reference, threshold):
    if candidates is None:
        return unassessed("The discovered candidate pool was not observed")
    if reference is None or any(grade is None for grade in reference.values()):
        return unassessed("The candidate reference collection is incompletely judged")
    if set(candidates) - reference.keys():
        return unassessed("The candidate pool contains an identity outside the reference collection")
    positives = {job for job, grade in reference.items() if grade >= threshold}
    return ratio(len(positives.intersection(candidates)), len(positives), undefined="No binary-relevant reference jobs")


def _cutoff(k, ranked, reference, threshold, eligible, outside, empty_reason):
    if reference is None or any(grade is None for grade in reference.values()):
        ideal = unassessed("The ideal ranking needs a completely judged reference collection")
        relevant_total = None
    else:
        ideal = measured(discounted_gain(sorted(reference.values(), reverse=True)[:k]))
        relevant_total = sum(grade >= threshold for grade in reference.values())
    if ranked is None:
        return CutoffResult(
            cutoff=k, precision=empty_reason, recall=empty_reason, hit=empty_reason, reciprocal_rank=empty_reason,
            dcg=empty_reason, idcg=ideal, ndcg=empty_reason, fill_rate=empty_reason,
        )

    prefix = ranked[:k]
    fill = ratio(len(prefix), k)
    def grade_for(job):
        return reference.get(job, 0 if job in outside else None)

    # A closed reference can distinguish a known grade of zero from either a
    # missing identity or an identity with no judgement.
    if reference is None or any(grade_for(job) is None for job in prefix):
        invalid = unassessed("The top K includes an unknown or unjudged identity"
                             if reference is not None else "The ranking reference pool was not observed")
        return CutoffResult(
            cutoff=k, positions=len(prefix), precision=invalid, recall=invalid, hit=invalid, reciprocal_rank=invalid,
            dcg=invalid, idcg=ideal, ndcg=invalid, fill_rate=fill,
        )

    seen = set()
    grades = []
    hits = []
    relevant_jobs = []
    irrelevant = []
    for position, job in enumerate(prefix, 1):
        if job in seen:
            grades.append(0)
            continue
        seen.add(job)
        grade = grade_for(job)
        grades.append(grade)
        if grade >= threshold:
            hits.append(position)
            relevant_jobs.append(job)
        if grade == 0:
            irrelevant.append(job)
    gain = discounted_gain(grades)
    if ideal.status != "measured":
        ndcg = ideal
    else:
        ndcg = ratio(gain, ideal.value, undefined="Ideal discounted gain is zero")
    recall = (
        unassessed("Recall needs a completely judged reference collection") if relevant_total is None
        else ratio(len(hits), relevant_total, undefined="No binary-relevant reference jobs")
    )
    return CutoffResult(
        cutoff=k, positions=len(prefix), relevant_unique=len(hits),
        eligible_relevant_unique=len(set(relevant_jobs) & eligible) if eligible is not None else None,
        precision=ratio(len(hits), k), recall=recall, hit=measured(int(bool(hits))),
        reciprocal_rank=measured(1 / hits[0] if hits else 0), dcg=measured(gain), idcg=ideal, ndcg=ndcg,
        fill_rate=fill, irrelevant=tuple(irrelevant),
        relevant_below_cutoff=tuple(dict.fromkeys(
            job for job in ranked[k:] if job not in seen and grade_for(job) is not None and grade_for(job) >= threshold
        )),
    )


def score_ranking(
    ranked: Sequence[str] | None,
    reference: Mapping[str, int | None] | None,
    *,
    cutoffs: Sequence[int] = DEFAULT_CUTOFFS,
    threshold: int = 2,
    eligible: set[str] | None = None,
    known_outside_reference: set[str] | None = None,
    applicable: bool = True,
) -> RankingView:
    """Score the actual ordered list. Duplicates occupy slots and add no gain."""
    ks = validate_cutoffs(cutoffs)
    if type(threshold) is not int or not 1 <= threshold <= 3:
        raise ValueError("binary relevance threshold must be an integer from 1 to 3")
    if reference is not None and any(
        grade is not None and (type(grade) is not int or not 0 <= grade <= 3)
        for grade in reference.values()
    ):
        raise ValueError("relevance grades must be integers from 0 to 3")
    unique = set(ranked) if ranked is not None else set()
    unjudged = {job for job, grade in reference.items() if grade is None} if reference is not None else set()
    outside = known_outside_reference or set()
    unknown = unique - reference.keys() - outside if reference is not None else set()
    empty_reason = (unassessed("The ranked result list was not observed") if applicable
                    else inapplicable("This scope has no global result order"))
    by_cutoff = {
        k: _cutoff(k, ranked if applicable else None, reference, threshold, eligible, outside, empty_reason)
        for k in ks
    }
    if not applicable:
        by_cutoff = {k: result.model_copy(update={"idcg": empty_reason}) for k, result in by_cutoff.items()}
    return RankingView(
        reference_size=len(reference) if reference is not None else None,
        reference_relevant_count=sum(grade >= threshold for grade in reference.values())
        if reference is not None and not unjudged else None,
        result_count=len(ranked) if ranked is not None else None,
        unique_count=len(unique) if ranked is not None else None,
        duplicate_count=len(ranked) - len(unique) if ranked is not None else None,
        unknown_results=tuple(sorted(unknown)), unjudged_results=tuple(sorted(unique & unjudged)),
        unjudged_reference=tuple(sorted(unjudged)), cutoffs=by_cutoff,
    )
