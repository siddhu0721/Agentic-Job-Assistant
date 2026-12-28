from html import unescape
from bs4 import BeautifulSoup

import requests

from job_sources.base import (
    JobSourceError,
    PostingUnavailableError
)



def clean_html(content: str) -> str:

    soup = BeautifulSoup(
        unescape(content),
        "html.parser"
    )

    for tag in soup(["script", "style"]):
        tag.decompose()

    return soup.get_text(
        separator="\n",
        strip=True
    )

def get_posting_json(url: str) -> dict:

    try:

        response = requests.get(
            url,
            timeout=20,
            allow_redirects=False
        )

    except requests.RequestException as e:

        raise JobSourceError(
            f"Request failed: {type(e).__name__}"
        ) from e

    if response.status_code in {404, 410}:
        raise PostingUnavailableError(
            "Posting unavailable"
        )

    if response.status_code != 200:
        raise JobSourceError(
            f"Unexpected HTTP status: {response.status_code}"
        )

    try:
        data = response.json()

    except ValueError as e:
        raise JobSourceError("Invalid JSON response") from e

    if not isinstance(data, dict):
        raise JobSourceError("Unexpected response structure")

    return data