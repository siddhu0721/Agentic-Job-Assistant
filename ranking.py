from schemas import (
    CandidateProfile,
    DiscoveredJobAnalysis,
    JobSearchCriteria,
    RankedJob
)

from matcher import (
    get_candidate_skills,
    normalize_skill
)

from job_filters import contains_keyword


def calculate_coverage(
    job_skills: list[str],
    candidate_skills: set[str]
) -> float | None:

    required = {
        normalize_skill(skill)
        for skill in job_skills
        if skill.strip()
    }

    if not required:
        return None

    matched = required & candidate_skills

    return len(matched) / len(required) * 100

def calculate_relevance_score(
    required: float | None,
    preferred: float | None
) -> float | None:

    if required is None:
        return None

    if preferred is None:
        return round(required, 2)

    score = (
        0.8 * required
        + 0.2 * preferred
    )

    return round(score, 2)

def get_eligibility_group(status: str) -> str:

    status = status.strip().casefold()
    status = status.replace("_", " ")

    if status in {"eligible", "meets checked requirements"}:
        return "eligible"

    if status in {"ineligible", "not eligible", "does not meet requirements"}:
        return "ineligible"

    return "needs_review"

ELIGIBILITY_PRIORITY = {
    "eligible": 0,
    "needs_review": 1,
    "ineligible": 2
}


def ranking_key(job: RankedJob):

    return (
        ELIGIBILITY_PRIORITY[job.eligibility_group],
        job.relevance_score is None,
        -(job.relevance_score or 0),
        not job.preferred_location
    )


def rank_analyzed_jobs(
    jobs: list[DiscoveredJobAnalysis],
    candidate: CandidateProfile,
    criteria: JobSearchCriteria
) -> list[RankedJob]:

    ranked = []

    candidate_skills = {
        normalize_skill(skill)
        for skill in get_candidate_skills(candidate)
    }

    for item in jobs:

        jd = item.analysis.job
        match = item.analysis.result.exact_match

        required = calculate_coverage(
            jd.required_skills or [],
            candidate_skills
        )

        preferred = calculate_coverage(
            jd.preferred_skills or [],
            candidate_skills
        )

        score = calculate_relevance_score(
            required,
            preferred
        )

        eligibility = get_eligibility_group(
            match.eligibility_status
        )

        location_match = any(
            contains_keyword(
                item.source_job.location or "",
                location
            )
            for location in criteria.preferred_locations
        )

        ranked.append(
            RankedJob(
                item=item,
                eligibility_group=eligibility,
                required_coverage=required,
                preferred_coverage=preferred,
                relevance_score=score,
                preferred_location=location_match
            )
        )

    return sorted(ranked, key=ranking_key)
