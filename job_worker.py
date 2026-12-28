from schemas import JobWatch, RankedJob

from profile_store import load_profile
from source_registry import get_job_sources
from discovery_pipeline import search_jobs
from ranking import rank_analyzed_jobs

from discovery_tool import (
    check_filter,
    summarize_job
)

from alert_store import AlertStore


def matches_watch(
    job: RankedJob,
    watch: JobWatch
) -> bool:

    if job.eligibility_group == "ineligible":
        return False

    if (
        job.eligibility_group == "needs_review"
        and not watch.include_needs_review
    ):
        return False

    if (
        job.relevance_score is None
        or job.relevance_score < watch.min_relevance
    ):
        return False

    extracted = job.item.analysis.job

    checks = [
        check_filter(
            extracted.employment_type,
            watch.employment_types
        ),
        check_filter(
            extracted.work_mode,
            watch.work_modes
        )
    ]

    return all(
        check == "match"
        for check in checks
    )

def run_watch(watch: JobWatch) -> int:

    candidate = load_profile(
        watch.profile_path
    )

    result = search_jobs(
        sources=get_job_sources(),
        candidate=candidate,
        criteria=watch.criteria
    )

    ranked = rank_analyzed_jobs(
        jobs=result.analysis.analyzed,
        candidate=candidate,
        criteria=watch.criteria
    )

    alerts = AlertStore()

    new_alert_count = 0

    for job in ranked:

        if not matches_watch(job, watch):
            continue

        summary = summarize_job(job)

        created = alerts.add_alert(
            watch_id=watch.watch_id,
            job=job.item.source_job,
            payload=summary
        )

        if created:

            new_alert_count += 1

            print(
                "[NEW JOB]",
                summary["company"],
                summary["title"],
                summary["application_link"]
            )

    print(
        "Watch:", watch.watch_id,
        "| Analyzed:", len(result.analysis.analyzed),
        "| Failed:", len(result.analysis.failed),
        "| Failed sources:", len(result.discovery.failed_sources),
        "| New alerts:", new_alert_count
    )

    return new_alert_count