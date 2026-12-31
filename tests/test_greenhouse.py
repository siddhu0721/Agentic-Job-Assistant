from unittest.mock import patch, Mock
from job_sources.greenhouse import GreenhouseSource, fetch_greenhouse_jobs
from discovery import discover_jobs


@patch("job_sources.greenhouse.requests.get")
def test_fetch_greenhouse_jobs(mock_get):

    response = Mock()
    response.status_code = 200

    response.json.return_value = {
        "jobs": [
            {
                "id": 101,
                "title": "AI Engineer Intern",
                "location": {"name": "Remote"},
                "content": "<p>Python and LangGraph</p>",
                "absolute_url": "https://example.com/jobs/101"
            }
        ]
    }

    mock_get.return_value = response

    jobs = fetch_greenhouse_jobs(
        "example",
        "Example Company"
    )

    assert len(jobs) == 1
    assert jobs[0].source_job_id == "101"
    assert jobs[0].title == "AI Engineer Intern"
    assert jobs[0].description == "Python and LangGraph"

    response.raise_for_status.assert_called_once()


@patch("job_sources.greenhouse.requests.get")
def test_malformed_board_is_a_failed_source(mock_get):
    mock_get.return_value.status_code = 200
    mock_get.return_value.json.return_value = {"jobs": "unexpected"}
    result = discover_jobs([GreenhouseSource("example", "Example")])
    assert "greenhouse:example" in result.failed_sources
    assert not result.successful_sources
    assert mock_get.call_args.kwargs["allow_redirects"] is False
