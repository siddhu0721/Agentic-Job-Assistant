from unittest.mock import patch

from discovery_pipeline import analyze_discovered_jobs
from job_cache import JobCache
from ranking import rank_analyzed_jobs
from schemas import (
    CandidateProfile,
    DiscoveredJob,
    Education,
    JobDescription,
    JobSearchCriteria
)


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


@patch("discovery_pipeline.analyze_job")
def test_zero_budget(mock_analyze, tmp_path):

    jobs = [make_job(i) for i in range(5)]
    candidate = CandidateProfile()

    result = analyze_discovered_jobs(
        jobs,
        candidate,
        max_analyses=0,
        cache=JobCache(tmp_path / "cache.db")
    )

    assert len(result.analyzed) == 0
    assert len(result.deferred) == 5
    assert result.attempted_count == 0

    mock_analyze.assert_not_called()


@patch("discovery_pipeline.analyze_job")
def test_analysis_failure(mock_analyze, tmp_path):

    mock_analyze.side_effect = RuntimeError("API unavailable")

    jobs = [make_job(i) for i in range(5)]
    candidate = CandidateProfile()

    result = analyze_discovered_jobs(
        jobs,
        candidate,
        max_analyses=3,
        cache=JobCache(tmp_path / "cache.db")
    )

    assert result.attempted_count == 1
    assert len(result.failed) == 1
    assert len(result.deferred) == 4

    mock_analyze.assert_called_once()


@patch("discovery_pipeline.analyze_job")
def test_ranks_successfully_analyzed_jobs_by_eligibility(mock_analyze, tmp_path):
    mock_analyze.side_effect = [
        JobDescription(eligible_batches=[2028], required_skills=["Python"]),
        JobDescription(required_skills=["Python"]),
        JobDescription(eligible_batches=[2027], required_skills=["SQL"])
    ]
    jobs = [make_job(job_id) for job_id in range(1, 4)]
    candidate = CandidateProfile(
        education=[Education(graduation_year=2027)],
        skills=["Python"]
    )

    analysis = analyze_discovered_jobs(
        jobs, candidate, cache=JobCache(tmp_path / "cache.db")
    )
    assert analysis.failed == []
    assert analysis.deferred == []
    assert len(analysis.analyzed) == 3
    assert all(item.analysis.analysis_mode == "Basic" for item in analysis.analyzed)

    ranked = rank_analyzed_jobs(analysis.analyzed, candidate, JobSearchCriteria())
    assert [job.item.source_job.source_job_id for job in ranked] == ["3", "2", "1"]
    assert [job.eligibility_group for job in ranked] == [
        "eligible", "needs_review", "ineligible"
    ]
