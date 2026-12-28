from unittest.mock import patch

from schemas import WebJobLead
from web_verification import verify_web_leads
from job_sources.base import PostingUnavailableError


def test_unsupported_url():

    lead = WebJobLead(
        title="Software Engineer",
        url="https://example.com/careers/101",
        snippet="Software engineering role"
    )

    result = verify_web_leads([lead])

    assert len(result.unsupported) == 1
    assert len(result.jobs) == 0


@patch("web_verification.fetch_greenhouse_posting")
def test_unavailable_posting(mock_fetch):

    mock_fetch.side_effect = PostingUnavailableError(
        "Posting unavailable"
    )

    lead = WebJobLead(
        title="Software Engineer",
        url="https://job-boards.greenhouse.io/example/jobs/101",
        snippet="Software engineering role"
    )

    result = verify_web_leads([lead])

    assert len(result.unavailable) == 1
    assert len(result.failed) == 0
    assert len(result.jobs) == 0