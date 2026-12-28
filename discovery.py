from collections.abc import Iterable

from schemas import DiscoveryResult
from job_sources.base import JobSource, JobSourceError


def discover_jobs(
    sources: Iterable[JobSource]
) -> DiscoveryResult:

    result = DiscoveryResult()

    for source in sources:

        source_id = source.source_id

        try:
            jobs = source.fetch_jobs()

            result.jobs.extend(jobs)

            result.successful_sources[source_id] = len(jobs)

        except JobSourceError as e:
            result.failed_sources[source_id] = str(e)

    return result