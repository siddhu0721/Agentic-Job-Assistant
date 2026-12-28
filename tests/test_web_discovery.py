from unittest.mock import Mock

from web_discovery import (
    parse_ats_url,
    search_web_leads
)


def test_greenhouse_url():

    url = (
        "https://job-boards.greenhouse.io/"
        "example/jobs/12345"
    )

    assert parse_ats_url(url) == (
        "greenhouse",
        "example",
        "12345"
    )


def test_untrusted_hostname():

    assert parse_ats_url(
        "https://job-boards.greenhouse.io.example.com/"
        "company/jobs/12345"
    ) is None


def test_web_search():

    client = Mock()

    item = {
        "title": "AI Engineer Intern",
        "url": (
            "https://job-boards.greenhouse.io/"
            "example/jobs/12345"
        ),
        "content": "Example job description",
        "score": 0.92
    }

    client.search.return_value = {
        "results": [item, item]
    }

    leads = search_web_leads(
        query="AI internships",
        client=client
    )

    assert len(leads) == 1
    assert leads[0].provider == "greenhouse"
    assert leads[0].posting_id == "12345"
    assert leads[0].verification_status == "unverified"