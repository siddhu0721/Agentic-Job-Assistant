from schemas import (
    CandidateProfile,
    DiscoveredJob,
    DiscoveredJobAnalysis,
    JobAnalysisIssue,
    BatchAnalysisResult
)

from discovery import discover_jobs
from job_filters import filter_jobs
from job_sources.base import JobSource

from schemas import (
    JobSearchCriteria,
    JobSearchResult
)

from analyzer import analyze_job

from job_cache import (
    JobCache,
    content_fingerprint
)

from matcher import match_candidate
from schemas import ApplicationAnalysis, HybridMatchResult

from schemas import JobDescription
from job_inventory import JobInventory

from pathlib import Path
from filelock import FileLock
from progress import emit_progress


def format_job_description(job: DiscoveredJob) -> str:

    return (
        f"Company: {job.company}\n"
        f"Role: {job.title}\n"
        f"Location: {job.location or 'Not specified'}\n\n"
        f"Job Description:\n{job.description}"
    )


def analyze_discovered_jobs(
    jobs: list[DiscoveredJob],
    candidate: CandidateProfile,
    max_analyses: int | None = None,
    stop_on_failure: bool = True,
    *,
    cache: JobCache | None = None
) -> BatchAnalysisResult:

    if max_analyses is not None and (
        type(max_analyses) is not int
        or max_analyses < 0
    ):
        raise ValueError("Invalid analysis limit")

    if cache is None:
        cache = JobCache()

    result = BatchAnalysisResult()

    emit_progress(
        "analysis",
        "started",
        completed=0,
        total=len(jobs)
    )

    for i, job in enumerate(jobs):

        emit_progress(
            "analysis",
            "running",
            completed=i,
            total=len(jobs)
        )

        if (
            max_analyses is not None
            and result.attempted_count >= max_analyses
        ):
            result.deferred.extend(jobs[i:])
            break

        if not job.description.strip():

            result.skipped.append(
                JobAnalysisIssue(
                    job=job,
                    reason="Empty job description"
                )
            )
            continue

        result.attempted_count += 1

        try:

            extracted, cache_hit = extract_job_with_cache(
                job,
                cache
            )

            updates = {}

            if job.source_work_mode is not None:
                updates["work_mode"] = job.source_work_mode

            if job.source_employment_type is not None:
                updates["employment_type"] = job.source_employment_type

            if updates:
                extracted = extracted.model_copy(
                    update=updates
                )

            if cache_hit:
                result.cache_hits += 1
            else:
                result.fresh_extractions += 1

            match = match_candidate(
                candidate,
                extracted
            )

            analysis = ApplicationAnalysis(
                job=extracted,
                result=HybridMatchResult(exact_match=match),
                analysis_mode="Basic"
            )

            result.analyzed.append(
                DiscoveredJobAnalysis(
                    source_job=job,
                    analysis=analysis
                )
            )

        except Exception as e:

            result.failed.append(
                JobAnalysisIssue(
                    job=job,
                    reason=type(e).__name__
                )
            )

            if stop_on_failure:
                result.deferred.extend(jobs[i + 1:])
                break
    
    emit_progress(
        "analysis",
        "finished",
        completed=(
            len(result.analyzed)
            + len(result.failed)
            + len(result.skipped)
        ),
        total=len(jobs)
    )
    
    return result


def search_jobs(
    sources: list[JobSource],
    candidate: CandidateProfile,
    criteria: JobSearchCriteria,
    max_analyses: int | None = None,
    *,
    additional_jobs: list[DiscoveredJob] | None = None,
    inventory: JobInventory | None = None,

    unavailable_keys: list[
        tuple[str, str, str]
    ] | None = None
) -> JobSearchResult:

    lock_path = Path(__file__).resolve().parent / "data" / "discovery.lock"

    lock_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with FileLock(str(lock_path), timeout=120):

        emit_progress(
            "discovery",
            "started"
        )

        discovery = discover_jobs(sources)

        emit_progress(
            "discovery",
            "finished"
        )

        if additional_jobs:
            discovery.jobs = additional_jobs + discovery.jobs

        if inventory is None:
            inventory = JobInventory()

        inventory_report = inventory.record_discovery(
            jobs=discovery.jobs,

            complete_source_ids=list(
                discovery.successful_sources
            ),

            unavailable_keys=unavailable_keys
        )

    emit_progress(
        "filtering",
        "started"
    )

    filtering = filter_jobs(
        discovery.jobs,
        criteria
    )

    emit_progress(
        "filtering",
        "finished"
    )

    analysis = analyze_discovered_jobs(
        jobs=filtering.jobs,
        candidate=candidate,
        max_analyses=max_analyses
    )

    return JobSearchResult(
        discovery=discovery,
        filtering=filtering,
        analysis=analysis,
        inventory=inventory_report
    )

def extract_job_with_cache(
    job: DiscoveredJob,
    cache: JobCache
) -> tuple[JobDescription, bool]:

    jd_text = format_job_description(job)

    fingerprint = content_fingerprint(jd_text)

    cached = cache.get(job, fingerprint)

    if cached is not None:
        return cached, True

    analysis = analyze_job(jd_text)

    cache.put(
        job=job,
        content_hash=fingerprint,
        analysis=analysis
    )

    return analysis, False

