from unittest.mock import Mock

from discovery import discover_jobs
from schemas import DiscoveredJob
from job_sources.base import JobSourceError


def test_discovery_partial_failure():

    job = DiscoveredJob(
        source="greenhouse",
        board_token="example",
        source_job_id="101",
        company="Example Company",
        title="AI Engineer Intern",
        description="Python and LangGraph",
        application_link="https://example.com/jobs/101"
    )

    source1 = Mock()
    source1.source_id = "source1"
    source1.fetch_jobs.return_value = [job]

    source2 = Mock()
    source2.source_id = "source2"
    source2.fetch_jobs.side_effect = JobSourceError(
        "API unavailable"
    )

    result = discover_jobs([source1, source2])

    assert len(result.jobs) == 1
    assert result.successful_sources["source1"] == 1
    assert "source2" in result.failed_sources