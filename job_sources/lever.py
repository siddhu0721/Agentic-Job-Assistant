import re
import requests

from dataclasses import dataclass

from schemas import DiscoveredJob
from job_sources.base import JobSourceError
from job_sources.utils import clean_html
from datetime import datetime, timezone
from uuid import UUID

from job_sources.utils import get_posting_json



BASE_URL = "https://api.lever.co/v0/postings"


WORK_MODE_MAP = {
    "remote": "Remote",
    "on-site": "Onsite",
    "onsite": "Onsite",
    "hybrid": "Hybrid"
}


EMPLOYMENT_TYPE_MAP = {
    "full-time": "Full-time",
    "full time": "Full-time",
    "fulltime": "Full-time",
    "intern": "Internship",
    "internship": "Internship",
    "part-time": "Part-time",
    "part time": "Part-time",
    "contract": "Contract",
    "contractor": "Contract"
}

def build_description(item: dict) -> str:

    sections = []

    main_description = (
        item.get("descriptionPlain")
        or clean_html(item.get("description") or "")
    )

    sections.append(main_description)

    for section in item.get("lists") or []:

        heading = section.get("text", "")
        content = clean_html(
            section.get("content") or ""
        )

        sections.append(f"{heading}\n{content}")

    additional = (
        item.get("additionalPlain")
        or clean_html(item.get("additional") or "")
    )

    if additional:
        sections.append(additional)

    return "\n\n".join(
        section for section in sections
        if section.strip()
    )

def normalize_lever_job(
    item: dict,
    site: str,
    company: str
) -> DiscoveredJob:

    categories = item.get("categories") or {}

    locations = categories.get("allLocations") or []

    location = (
        ", ".join(locations)
        if locations
        else categories.get("location")
    )

    commitment = (
        categories.get("commitment") or ""
    ).strip().casefold()

    workplace = (
        item.get("workplaceType") or ""
    ).strip().casefold()

    return DiscoveredJob(
        source="lever",
        board_token=site,
        source_job_id=str(item["id"]),

        company=company,
        title=item["text"],
        location=location,

        description=build_description(item),

        application_link=(
            item.get("applyUrl")
            or item["hostedUrl"]
        ),

        source_employment_type=EMPLOYMENT_TYPE_MAP.get(
            commitment
        ),

        source_work_mode=WORK_MODE_MAP.get(
            workplace
        )
    )

def fetch_lever_jobs(
    site: str,
    company: str
) -> list[DiscoveredJob]:

    if not re.fullmatch(r"[a-zA-Z0-9_-]+", site):
        raise ValueError("Invalid Lever site")

    url = f"{BASE_URL}/{site}"

    jobs = []
    seen = set()

    skip = 0
    limit = 100

    while True:

        response = requests.get(
            url,
            params={
                "mode": "json",
                "skip": skip,
                "limit": limit
            },
            timeout=20,
            allow_redirects=False,
        )

        response.raise_for_status()
        if response.status_code != 200:
            raise JobSourceError("Unexpected Lever board status")

        data = response.json()

        if not isinstance(data, list):
            raise ValueError("Unexpected Lever response")

        if not data:
            break

        new_count = 0

        for item in data:

            job_id = str(item["id"])

            if job_id in seen:
                continue

            seen.add(job_id)

            jobs.append(
                normalize_lever_job(
                    item,
                    site,
                    company
                )
            )

            new_count += 1

        if new_count == 0:
            raise ValueError("Pagination made no progress")

        skip += len(data)

    return jobs

@dataclass(frozen=True)
class LeverSource:

    site: str
    company: str

    @property
    def source_id(self) -> str:
        return f"lever:{self.site}"

    def fetch_jobs(self) -> list[DiscoveredJob]:

        try:

            return fetch_lever_jobs(
                site=self.site,
                company=self.company
            )

        except requests.RequestException as e:

            raise JobSourceError(
                f"Lever HTTP request failed: {e}"
            ) from e

        except (ValueError, KeyError, TypeError, AttributeError) as e:

            raise JobSourceError(
                f"Invalid Lever response: {e}"
            ) from e


def fetch_lever_posting(
    site: str,
    posting_id: str,
    company: str | None = None
) -> DiscoveredJob:

    if not re.fullmatch(r"[a-zA-Z0-9_-]+", site):
        raise ValueError("Invalid Lever site")

    posting_id = str(UUID(posting_id))

    url = f"{BASE_URL}/{site}/{posting_id}"

    item = get_posting_json(url)

    if str(item["id"]).casefold() != posting_id:
        raise JobSourceError("Posting ID mismatch")

    job = normalize_lever_job(
        item=item,
        site=site,
        company=(
            company
            or f"Unverified employer (board: {site})"
        )
    )

    return job.model_copy(
        update={
            "verified_at": datetime.now(timezone.utc)
        }
    )
