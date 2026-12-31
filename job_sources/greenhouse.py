import re
import requests

from schemas import DiscoveredJob

from dataclasses import dataclass
from job_sources.base import JobSourceError

from job_sources.utils import clean_html
from datetime import datetime, timezone
from job_sources.utils import get_posting_json



BASE_URL = "https://boards-api.greenhouse.io/v1/boards"


def fetch_greenhouse_jobs(
    board_token: str,
    company: str
) -> list[DiscoveredJob]:

    if not re.fullmatch(r"[a-zA-Z0-9_-]+", board_token):
        raise ValueError("Invalid board token")

    url = f"{BASE_URL}/{board_token}/jobs"

    response = requests.get(
        url,
        params={"content": "true"},
        timeout=20,
        allow_redirects=False,
    )

    response.raise_for_status()
    if response.status_code != 200:
        raise JobSourceError("Unexpected Greenhouse board status")

    data = response.json()
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise ValueError("Unexpected Greenhouse board response")
    jobs = []

    for item in data["jobs"]:
        if not isinstance(item, dict):
            raise ValueError("Unexpected Greenhouse posting")

        location = item.get("location") or {}
        if not isinstance(location, dict):
            raise ValueError("Unexpected Greenhouse location")

        if (
            "internal_job_id" in item
            and item["internal_job_id"] is None
        ):
            continue

        job = DiscoveredJob(
            source="greenhouse",
            board_token=board_token,
            source_job_id=str(item["id"]),
            company=company,
            title=item["title"],
            location=location.get("name"),
            description=clean_html(item.get("content") or ""),
            application_link=item["absolute_url"],
            updated_at=item.get("updated_at")
        )

        jobs.append(job)

    return jobs


@dataclass(frozen=True)
class GreenhouseSource:

    board_token: str
    company: str

    @property
    def source_id(self) -> str:
        return f"greenhouse:{self.board_token}"

    def fetch_jobs(self) -> list[DiscoveredJob]:

        try:
            return fetch_greenhouse_jobs(
                board_token=self.board_token,
                company=self.company
            )

        except requests.RequestException as e:
            raise JobSourceError(
                f"HTTP request failed: {e}"
            ) from e

        except (ValueError, KeyError, TypeError) as e:
            raise JobSourceError(
                f"Invalid API response or configuration: {e}"
            ) from e


def fetch_greenhouse_posting(
    board_token: str,
    posting_id: str,
    company: str | None = None
) -> DiscoveredJob:

    if not re.fullmatch(r"[a-zA-Z0-9_-]+", board_token):
        raise ValueError("Invalid board token")

    if not re.fullmatch(r"\d+", posting_id):
        raise ValueError("Invalid posting ID")

    url = f"{BASE_URL}/{board_token}/jobs/{posting_id}"

    item = get_posting_json(url)

    if str(item["id"]) != posting_id:
        raise JobSourceError("Posting ID mismatch")

    if (
        "internal_job_id" in item
        and item["internal_job_id"] is None
    ):
        raise JobSourceError("Not a specific vacancy")

    return DiscoveredJob(

        source="greenhouse",
        board_token=board_token,
        source_job_id=posting_id,

        company=(
            item.get("company_name")
            or company
            or f"Unverified employer (board: {board_token})"
        ),

        title=item["title"],

        location=(item.get("location") or {}).get("name"),

        description=clean_html(
            item.get("content") or ""
        ),

        application_link=item["absolute_url"],

        updated_at=item.get("updated_at"),

        source_application_deadline=item.get(
            "application_deadline"
        ),

        verified_at=datetime.now(timezone.utc)
    )
