import os
import re
from time import perf_counter

from urllib.parse import urlsplit
from tavily import TavilyClient

from schemas import WebJobLead
from dotenv import load_dotenv
from observability import sample

load_dotenv()


def parse_ats_url(url: str):

    try:
        parsed = urlsplit(url)
        if parsed.port not in {None, 443}:
            return None
    except ValueError:
        return None

    if parsed.scheme != "https" or parsed.username is not None or parsed.password is not None:
        return None

    host = parsed.hostname
    path = parsed.path.rstrip("/")

    if host in {
        "job-boards.greenhouse.io",
        "boards.greenhouse.io"
    }:

        match = re.fullmatch(
            r"/([a-zA-Z0-9_-]+)/jobs/(\d+)",
            path
        )

        if match:
            return (
                "greenhouse",
                match.group(1),
                match.group(2).lower()
            )

    elif host == "jobs.lever.co":

        match = re.fullmatch(
            r"/([a-zA-Z0-9_-]+)/"
            r"([a-fA-F0-9]{8}-[a-fA-F0-9]{4}-"
            r"[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-"
            r"[a-fA-F0-9]{12})(?:/apply)?",
            path
        )

        if match:
            return (
                "lever",
                match.group(1),
                match.group(2)
            )

    return None

ATS_DOMAINS = [
    "job-boards.greenhouse.io",
    "boards.greenhouse.io",
    "jobs.lever.co"
]


def search_web_leads(
    query: str,
    max_results: int = 10,
    ats_only: bool = False,
    client: TavilyClient | None = None
) -> list[WebJobLead]:

    if not query.strip():
        raise ValueError("Search query cannot be empty")

    if not 1 <= max_results <= 20:
        raise ValueError("max_results must be between 1 and 20")

    if client is None:

        api_key = os.getenv("TAVILY_API_KEY")
        if not api_key:
            raise ValueError("Web search is not configured")
        client = TavilyClient(api_key=api_key)

    params = {
        "query": query,
        "search_depth": "basic",
        "max_results": max_results,
        "include_answer": False,
        "include_raw_content": False
    }

    if ats_only:
        params["include_domains"] = ATS_DOMAINS

    started = perf_counter()
    try:
        response = client.search(**params)
        results = response["results"]
    except Exception:
        sample("provider", "failed", started=started, category="tavily")
        raise
    sample("provider", "completed" if results else "empty", started=started, category="tavily")

    leads = []
    seen = set()

    for result in results:

        url = result["url"]

        ats_info = parse_ats_url(url)

        if ats_info:
            provider, board, posting = ats_info
            key = ats_info
        else:
            provider = board = posting = None
            key = url

        if key in seen:
            continue

        seen.add(key)

        leads.append(
            WebJobLead(
                title=result["title"],
                url=url,
                snippet=result.get("content") or "",
                search_score=result.get("score"),

                provider=provider,
                board_token=board,
                posting_id=posting
            )
        )

    return leads
