from typing import Literal

from langchain_core.tools import tool

from schemas import JobSearchCriteria, RankedJob
from profile_store import load_profile
from source_registry import get_job_sources
from discovery_pipeline import search_jobs
from ranking import rank_analyzed_jobs
from web_discovery import search_web_leads
from web_verification import verify_web_leads

from schemas import VerificationResult
from web_discovery import parse_ats_url


def summarize_job(job: RankedJob) -> dict:

    source = job.item.source_job
    extracted = job.item.analysis.job

    return {
        "source": source.source,
        "job_id": source.source_job_id,
        "company": source.company,
        "title": source.title,
        "location": source.location,
        "application_link": str(source.application_link),

        "employment_type": extracted.employment_type,
        "work_mode": extracted.work_mode,

        "eligibility": job.eligibility_group,
        "relevance_score": job.relevance_score,

        "required_coverage": job.required_coverage,
        "preferred_coverage": job.preferred_coverage
    }

def check_filter(
    value: str | None,
    allowed: list[str] | None
) -> str:

    if not allowed:
        return "match"

    if not value or value.casefold() in {
        "unknown",
        "not specified"
    }:
        return "unknown"

    allowed_values = {
        item.casefold()
        for item in allowed
    }

    if value.casefold() in allowed_values:
        return "match"

    return "mismatch"

def create_discovery_tool(profile_path: str):

    @tool
    def search_job_opportunities(
        role_keywords: list[str],
        excluded_title_keywords: list[str] | None = None,
        preferred_locations: list[str] | None = None,
        employment_types: list[
            Literal["Full-time", "Internship", "Part-time", "Contract"]
        ] | None = None,
        work_modes: list[
            Literal["Remote", "Onsite", "Hybrid"]
        ] | None = None,
        eligible_only: bool = False,
        max_results: int = 10,
        web_query: str | None = None,
        max_web_results: int = 10
    ) -> dict:
        """
        Discover current jobs from configured company job boards,
        analyze their requirements, match them against the candidate
        profile, and return ranked recommendations.

        Use role_keywords for relevant job titles and domain synonyms.
        Use employment_types and work_modes for strict requirements.
        Preferred locations are soft preferences.

        Set eligible_only to True only when confirmed eligibility
        is explicitly required.

        This tool does not submit or track job applications.
        """

        if not 1 <= max_results <= 20:
            raise ValueError("max_results must be between 1 and 20")

        candidate = load_profile(profile_path)

        criteria = JobSearchCriteria(
            role_keywords=role_keywords,
            excluded_title_keywords=excluded_title_keywords or [],
            preferred_locations=preferred_locations or []
        )

        sources = get_job_sources()

        verification = VerificationResult()
        web_search_error = None

        if web_query:

            company_names = {
                source.source_id: source.company
                for source in sources
                if hasattr(source, "company")
            }

            try:

                leads = search_web_leads(
                    query=web_query,
                    max_results=max_web_results,
                    ats_only=True
                )

            except Exception as e:
                web_search_error = type(e).__name__

            else:

                verification = verify_web_leads(
                    leads,
                    company_names
                )

        unavailable_keys = []

        for lead in verification.unavailable:

            key = parse_ats_url(str(lead.url))

            if key is not None:
                unavailable_keys.append(key)

        result = search_jobs(
            sources=sources,
            candidate=candidate,
            criteria=criteria,
            additional_jobs=verification.jobs,
            unavailable_keys=unavailable_keys
        )

        ranked = rank_analyzed_jobs(
            jobs=result.analysis.analyzed,
            candidate=candidate,
            criteria=criteria
        )

        matches = []
        needs_verification = []

        for job in ranked:

            if job.eligibility_group == "ineligible":
                continue

            if eligible_only and job.eligibility_group != "eligible":
                continue

            extracted = job.item.analysis.job

            checks = [
                check_filter(
                    extracted.employment_type,
                    employment_types
                ),
                check_filter(
                    extracted.work_mode,
                    work_modes
                )
            ]

            if "mismatch" in checks:
                continue

            summary = summarize_job(job)

            if "unknown" in checks:
                needs_verification.append(summary)
            else:
                matches.append(summary)

        selected = matches[:max_results]

        remaining = max_results - len(selected)

        return {
            "discovered_count": len(result.discovery.jobs),
            "filtered_count": len(result.filtering.jobs),
            "analyzed_count": len(result.analysis.analyzed),
            "failed_sources": list(result.discovery.failed_sources),
            "failed_analysis_count": len(result.analysis.failed),
            "deferred_count": len(result.analysis.deferred),

            "cache_hits": result.analysis.cache_hits,

            "matching_count": len(matches),
            "unverified_count": len(needs_verification),

            "jobs": selected,
            "needs_verification": needs_verification[:remaining],
            "web_verification": {
                "requested": web_query is not None,
                "search_error": web_search_error,
                "retrieved": len(verification.jobs),
                "unavailable": len(verification.unavailable),
                "failed": len(verification.failed),
                "unsupported": len(verification.unsupported)
            },
            "inventory": {
                "new_jobs": len(result.inventory.new_jobs),
                "changed_jobs": len(result.inventory.changed_jobs),
                "reappeared_jobs": len(
                    result.inventory.reappeared_jobs
                ),
                "missing_jobs": result.inventory.marked_missing_count,
                "unavailable_jobs": (
                    result.inventory.marked_unavailable_count
                )
            }
        }

    return search_job_opportunities

