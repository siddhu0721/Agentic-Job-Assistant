import re

from schemas import (
    DiscoveredJob,
    JobSearchCriteria,
    RejectedJob,
    FilterResult
)


def normalize_text(text: str) -> str:
    text = text.casefold()
    text = re.sub(r"[\s/_\-–—]+", " ", text)
    return text.strip()


def contains_keyword(text: str, keyword: str) -> bool:

    text = normalize_text(text)
    keyword = normalize_text(keyword)

    if not keyword:
        return False

    pattern = rf"(?<!\w){re.escape(keyword)}(?!\w)"

    return bool(re.search(pattern, text))

def deduplicate_jobs(
    jobs: list[DiscoveredJob]
) -> tuple[list[DiscoveredJob], int]:

    seen = set()
    unique_jobs = []
    duplicate_count = 0

    for job in jobs:

        key = (
            job.source,
            job.board_token,
            job.source_job_id
        )

        if key in seen:
            duplicate_count += 1
            continue

        seen.add(key)
        unique_jobs.append(job)

    return unique_jobs, duplicate_count

def filter_jobs(
    jobs: list[DiscoveredJob],
    criteria: JobSearchCriteria
) -> FilterResult:

    unique_jobs, duplicate_count = deduplicate_jobs(jobs)

    result = FilterResult(
        duplicate_count=duplicate_count
    )

    for job in unique_jobs:

        excluded = next(
            (
                keyword
                for keyword in criteria.excluded_title_keywords
                if contains_keyword(job.title, keyword)
            ),
            None
        )

        if excluded:
            result.rejected.append(
                RejectedJob(
                    job=job,
                    reason=f"Excluded keyword: {excluded}"
                )
            )
            continue

        if criteria.role_keywords and not any(
            contains_keyword(job.title, keyword)
            for keyword in criteria.role_keywords
        ):
            result.rejected.append(
                RejectedJob(
                    job=job,
                    reason="Role does not match search criteria"
                )
            )
            continue

        result.jobs.append(job)

    result.jobs.sort(
        key=lambda job: any(
            contains_keyword(
                job.location or "",
                location
            )
            for location in criteria.preferred_locations
        ),
        reverse=True
    )

    return result