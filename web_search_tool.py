from langchain_core.tools import tool

from web_discovery import search_web_leads
from observability import sample


@tool
def search_web_job_leads(
    query: str,
    max_results: int = 10,
    ats_only: bool = False
) -> dict:
    """
    Search the web for potential job opportunities beyond
    the configured company job boards.

    Use public job titles, skills, employment preferences
    and locations in the search query.

    Set ats_only to true when searching supported Greenhouse
    and Lever job pages.

    Results are unverified job leads, not confirmed vacancies.
    Do not use them to claim that a position is still open.
    """

    sample("discovery_route", None, search_path="generic")
    leads = search_web_leads(
        query=query,
        max_results=max_results,
        ats_only=ats_only
    )

    sample(
        "discovery_results", None, search_path="generic",
        discovery_counts={"retrieved": len(leads), "verified": 0, "unverified": len(leads),
                          "eligible": 0, "ineligible": 0, "uncertain": 0, "recommended": 0},
    )
    return {
        "query": query,
        "count": len(leads),
        "leads": [
            lead.model_dump(mode="json")
            for lead in leads
        ]
    }
