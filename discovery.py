from collections.abc import Iterable
from time import perf_counter

from schemas import DiscoveryResult
from job_sources.base import JobSource, JobSourceError
from observability import sample


def discover_jobs(
    sources: Iterable[JobSource]
) -> DiscoveryResult:

    result = DiscoveryResult()

    for source in sources:

        source_id = source.source_id
        provider = source_id.partition(":")[0]
        category = provider if provider in {"greenhouse", "lever"} else "other_provider"
        started = perf_counter()

        try:
            jobs = source.fetch_jobs()

            result.jobs.extend(jobs)

            result.successful_sources[source_id] = len(jobs)

        except JobSourceError as e:
            sample("provider", "failed", started=started, category=category)
            result.failed_sources[source_id] = str(e)
        except Exception:
            sample("provider", "failed", started=started, category=category)
            raise
        else:
            sample("provider", "completed" if jobs else "empty", started=started, category=category)

    return result
