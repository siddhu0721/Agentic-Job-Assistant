from datetime import datetime, timezone
from typing import Literal

from langchain_core.tools import tool

from schemas import JobSearchCriteria, RankedJob
from profile_store import load_profile
from source_registry import get_job_sources
from discovery_pipeline import search_jobs
from job_cache import JobCache
from job_inventory import JobInventory
from job_filters import contains_keyword
from observability import sample
from personalized_search import active_search
from ranking import rank_analyzed_jobs
from web_discovery import search_web_leads
from web_verification import verify_web_leads

from schemas import VerificationResult
from web_discovery import parse_ats_url


def summarize_job(job: RankedJob) -> dict:

    source = job.item.source_job
    extracted = job.item.analysis.job
    match = job.item.analysis.result.exact_match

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
        "eligibility_status": match.eligibility_status,
        "eligibility_checks": [{"criterion": check.criterion, "status": check.status}
                               for check in match.eligibility_checks],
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

def create_discovery_tool(
    profile_path=None, *, profile_loader=None, preferences_loader=None, storage=None,
):

    @tool
    def search_job_opportunities(
        role_keywords: list[str] | None = None,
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
        Omit criteria to use saved preferences. Only put public job titles,
        skills and locations in web_query.
        Use employment_types and work_modes for strict requirements.
        Preferred locations are soft preferences.

        Set eligible_only to True only when confirmed eligibility
        is explicitly required.

        This tool does not submit or track job applications.
        """

        if not 1 <= max_results <= 20:
            raise ValueError("max_results must be between 1 and 20")

        candidate = profile_loader() if profile_loader else load_profile(profile_path)
        if candidate is None:
            raise ValueError("There is no saved profile. Import your résumé and save the draft in Profile first.")
        search = active_search.get()
        preferences = (preferences_loader() if preferences_loader else None) or JobSearchCriteria()
        if search is not None and excluded_title_keywords is None:
            requested = [*(role_keywords or ()), *search.work_modes, *search.employment_types]
            if "Internship" in search.employment_types:
                requested.extend(("Intern", "Internships"))
            excluded_title_keywords = [
                keyword for keyword in preferences.excluded_title_keywords
                if not any(contains_keyword(term, keyword) for term in requested)
            ]
        explicit = {
            "role_keywords": role_keywords,
            "excluded_title_keywords": excluded_title_keywords,
            "preferred_locations": preferred_locations,
        }
        criteria = preferences.model_copy(update={
            key: value for key, value in explicit.items() if value is not None
        })

        sources = get_job_sources()

        verification = VerificationResult()
        verification_started_at = None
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
                verification_started_at = datetime.now(timezone.utc)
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
            unavailable_keys=unavailable_keys,
            verification_started_at=verification_started_at,
            inventory=JobInventory(storage.inventory_db) if storage else None,
            cache=JobCache(storage.analysis_cache_db) if storage else None,
        )

        ranked = rank_analyzed_jobs(
            jobs=result.analysis.analyzed,
            candidate=candidate,
            criteria=criteria
        )

        matches = []
        needs_verification = []
        eligibility = {"eligible": 0, "ineligible": 0, "needs_review": 0}

        for job in ranked:

            eligibility[job.eligibility_group] += 1
            if job.eligibility_group == "ineligible":
                continue

            if eligible_only and job.eligibility_group != "eligible" and search is None:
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
            reasons = [
                field for field, outcome in zip(("employment_type_unknown", "work_mode_unknown"), checks)
                if outcome == "unknown"
            ]
            if search is not None and job.eligibility_group == "needs_review" and (
                eligible_only or search.eligibility_requested or summary["eligibility_status"] == "Needs review"
            ):
                reasons.append("eligibility_not_confirmed")

            if reasons:
                summary["verification_reasons"] = reasons
                needs_verification.append(summary)
            else:
                matches.append(summary)

        selected = matches[:max_results]

        remaining = max_results - len(selected)
        unverified = len(verification.failed) + len(verification.unsupported)
        discovered = len(result.discovery.jobs)
        verified = len({(job.source, job.board_token, job.source_job_id) for job in result.discovery.jobs})
        sample(
            "discovery_results", None, search_path="personalized" if search is not None else "generic",
            discovery_counts={
                "retrieved": discovered + unverified, "verified": verified, "unverified": unverified,
                "eligible": eligibility["eligible"], "ineligible": eligibility["ineligible"],
                "uncertain": eligibility["needs_review"], "recommended": len(selected),
            },
        )

        return {
            "search_path": "personalized" if search is not None else "verified_discovery",
            "discovered_count": discovered,
            "filtered_count": len(result.filtering.jobs),
            "analyzed_count": len(result.analysis.analyzed),
            "failed_sources": list(result.discovery.failed_sources),
            "failed_analysis_count": len(result.analysis.failed),
            "deferred_count": len(result.analysis.deferred),

            "cache_hits": result.analysis.cache_hits,

            "matching_count": len(matches),
            "unverified_count": len(needs_verification),
            "eligibility_counts": eligibility,

            "jobs": selected,
            "best_match": next((job for job in selected if job["eligibility"] == "eligible"), None),
            "needs_verification": needs_verification[:max_results if search is not None else remaining],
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

