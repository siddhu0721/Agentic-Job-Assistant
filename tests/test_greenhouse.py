from unittest.mock import patch, Mock
from job_sources.greenhouse import fetch_greenhouse_jobs


@patch("job_sources.greenhouse.requests.get")
def test_fetch_greenhouse_jobs(mock_get):

    response = Mock()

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