from schemas import CandidateProfile, JobWatch, RankedJob, ScheduledWatch

from profile_store import load_profile
from source_registry import get_job_sources
from discovery_pipeline import search_jobs
from ranking import rank_analyzed_jobs

from discovery_tool import (
    check_filter,
    summarize_job
)

from alert_store import AlertStore
from job_cache import JobCache
from job_inventory import JobInventory
from user_storage import UserStorage
import logging

logger = logging.getLogger(__name__)


def matches_watch(
    job: RankedJob,
    watch: JobWatch | ScheduledWatch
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

def run_watch(watch: ScheduledWatch, profile: CandidateProfile, storage: UserStorage) -> int:
    return _run_watch(
        watch, profile, AlertStore(storage.monitoring_db),
        inventory=JobInventory(storage.inventory_db),
        cache=JobCache(storage.analysis_cache_db),
    )


def run_legacy_watch(watch: JobWatch) -> int:
    return _run_watch(watch, load_profile(watch.profile_path), AlertStore())


def _run_watch(watch, candidate, alerts, *, inventory=None, cache=None) -> int:
    result = search_jobs(
        sources=get_job_sources(),
        candidate=candidate,
        criteria=watch.criteria,
        inventory=inventory,
        cache=cache,
    )

    ranked = rank_analyzed_jobs(
        jobs=result.analysis.analyzed,
        candidate=candidate,
        criteria=watch.criteria
    )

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

    logger.info(
        "Watch %s analyzed %d jobs, %d analyses failed, %d sources failed, %d new alerts",
        watch.watch_id, len(result.analysis.analyzed), len(result.analysis.failed),
        len(result.discovery.failed_sources), new_alert_count,
    )

    return new_alert_count
