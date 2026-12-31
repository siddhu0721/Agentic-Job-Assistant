"""Worker-only observers at production search boundaries."""

from collections import defaultdict
from time import perf_counter
from unittest.mock import patch

from .search_models import JobExclusion, RankedListing, SearchEvidence


class SearchObserver:
    def __init__(self, providers, scope):
        self.providers = providers
        self.scope = scope
        self.provider_offset = len(providers.provider_results)
        self.identities = providers.job_keys
        self.presentation_keys = defaultdict(list)
        for alias, job in providers.jobs.items():
            self.presentation_keys[job.source, job.source_job_id, str(job.application_link)].append(alias)
        self.stages = {}
        self.elapsed = defaultdict(float)

    def identity(self, job):
        triple = (job.source, job.board_token, job.source_job_id)
        return self.identities.get(triple, "unmapped:" + ":".join(triple))

    def presented(self, job):
        pair = (job["source"], job["job_id"])
        aliases = self.presentation_keys.get((*pair, job["application_link"]), ())
        return RankedListing(
            job=aliases[0] if len(aliases) == 1 else "unmapped-presentation:" + ":".join(pair),
            eligibility_group=job["eligibility"], score=job["relevance_score"],
        )

    def time(self, name, fn, *args, **kwargs):
        start = perf_counter()
        try:
            return fn(*args, **kwargs)
        finally:
            self.elapsed[name] += perf_counter() - start

    def discover(self, fn, *args, **kwargs):
        result = self.time("discovery", fn, *args, **kwargs)
        self.stages["normalized_jobs"] = tuple(map(self.identity, result.jobs))
        self.stages["provider_failures"] = tuple(result.failed_sources)
        return result

    def deduplicate(self, fn, *args, **kwargs):
        result = self.time("deduplication", fn, *args, **kwargs)
        self.stages["candidates"] = tuple(map(self.identity, result[0]))
        return result

    def filter(self, fn, *args, **kwargs):
        result = self.time("filtering", fn, *args, **kwargs)
        self.stages["filtered_out"] = tuple(
            JobExclusion(job=self.identity(item.job), reason=item.reason) for item in result.rejected
        )
        return result

    def extract(self, fn, job, *args, **kwargs):
        self.stages["analysis_attempted"].append(self.identity(job))
        return fn(job, *args, **kwargs)

    def analyze(self, fn, jobs, *args, **kwargs):
        self.stages["analysis_input"] = tuple(map(self.identity, jobs))
        self.stages["analysis_attempted"] = []
        result = self.time("analysis", fn, jobs, *args, **kwargs)
        self.stages["analysis_exclusions"] = tuple(
            JobExclusion(job=self.identity(item.job), reason=item.reason)
            for item in (*result.failed, *result.skipped)
        ) + tuple(JobExclusion(job=self.identity(job), reason="Analysis deferred") for job in result.deferred)
        self.stages["cache_hits"] = result.cache_hits
        self.stages["fresh_extractions"] = result.fresh_extractions
        return result

    def rank(self, fn, jobs, *args, **kwargs):
        self.stages["ranker_input"] = tuple(self.identity(job.source_job) for job in jobs)
        result = self.time("ranking", fn, jobs, *args, **kwargs)
        self.stages["ranked"] = tuple(
            RankedListing(
                job=self.identity(row.item.source_job),
                eligibility_status=row.item.analysis.result.exact_match.eligibility_status,
                eligibility_group=row.eligibility_group,
                score=row.relevance_score,
            )
            for row in result
        )
        return result

    def presentation(self, result):
        displayed = tuple(self.presented(job) for job in result["jobs"])
        self.stages["displayed"] = displayed
        self.stages["groups"] = {
            "eligible": tuple(job for job in displayed if job.eligibility_group == "eligible"),
            "needs_verification": tuple(self.presented(job) for job in result["needs_verification"]),
        }
        web = result["web_verification"]
        failures = self.stages.get("provider_failures", ())
        if web["search_error"]:
            failures += ("tavily:lead_search",)
        if web["failed"]:
            failures += ("ats:verification",)
        self.stages["provider_failures"] = failures

    def install(self, stack):
        import discovery_pipeline
        import discovery_tool
        import job_filters

        def observe(module, name, observer):
            original = getattr(module, name)
            stack.enter_context(patch.object(module, name, lambda *args, **kwargs: observer(original, *args, **kwargs)))

        observe(discovery_pipeline, "extract_job_with_cache", self.extract)
        if self.scope == "end_to_end":
            observe(discovery_pipeline, "discover_jobs", self.discover)
            observe(job_filters, "deduplicate_jobs", self.deduplicate)
            observe(discovery_pipeline, "filter_jobs", self.filter)
            observe(discovery_pipeline, "analyze_discovered_jobs", self.analyze)
            observe(discovery_tool, "rank_analyzed_jobs", self.rank)
            observe(discovery_tool, "search_web_leads", self._lead_search)
            observe(discovery_tool, "verify_web_leads", self._verify)

    def _lead_search(self, fn, *args, **kwargs):
        return self.time("lead_search", fn, *args, **kwargs)

    def _verify(self, fn, *args, **kwargs):
        return self.time("posting_verification", fn, *args, **kwargs)

    def evidence(self):
        events = self.providers.provider_results[self.provider_offset:]
        return SearchEvidence(
            scope=self.scope,
            provider_results=tuple(events) if events or "normalized_jobs" in self.stages else None,
            stage_seconds=dict(self.elapsed), **self.stages,
        )
