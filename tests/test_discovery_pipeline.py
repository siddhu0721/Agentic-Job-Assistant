from unittest.mock import patch, Mock

from schemas import CandidateProfile, DiscoveredJob
from discovery_pipeline import analyze_discovered_jobs


def make_job(job_id):

    return DiscoveredJob(
        source="greenhouse",
        board_token="example",
        source_job_id=str(job_id),
        company="Example Company",
        title="Software Engineer",
        description="Python and SQL required",
        application_link=f"https://example.com/jobs/{job_id}"
    )


@patch("discovery_pipeline.analyze_application")
def test_zero_budget(mock_analyze):

    jobs = [make_job(i) for i in range(5)]
    candidate = Mock(spec=CandidateProfile)

    result = analyze_discovered_jobs(
        jobs,
        candidate,
        max_analyses=0
    )

    assert len(result.analyzed) == 0
    assert len(result.deferred) == 5
    assert result.attempted_count == 0

    mock_analyze.assert_not_called()


@patch("discovery_pipeline.analyze_application")
def test_analysis_failure(mock_analyze):

    mock_analyze.side_effect = RuntimeError("API unavailable")

    jobs = [make_job(i) for i in range(5)]
    candidate = Mock(spec=CandidateProfile)

    result = analyze_discovered_jobs(
        jobs,
        candidate,
        max_analyses=3
    )

    assert result.attempted_count == 1
    assert len(result.failed) == 1
    assert len(result.deferred) == 4

    mock_analyze.assert_called_once()