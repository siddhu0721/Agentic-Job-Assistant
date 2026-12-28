from schemas import DiscoveredJob, JobSearchCriteria
from job_filters import filter_jobs, contains_keyword


def make_job(job_id, title, location="Remote"):

    return DiscoveredJob(
        source="greenhouse",
        board_token="example",
        source_job_id=job_id,
        company="Example Company",
        title=title,
        location=location,
        description="Example description",
        application_link=f"https://example.com/jobs/{job_id}"
    )


def test_keyword_matching():

    assert contains_keyword("AI/ML Engineer", "AI")
    assert contains_keyword("Full-Stack Developer", "full stack")
    assert not contains_keyword("Retail Manager", "AI")


def test_filter_jobs():

    job1 = make_job("1", "AI Engineer Intern")
    job2 = make_job("2", "Senior AI Engineer")
    job3 = make_job("3", "Marketing Manager")

    criteria = JobSearchCriteria(
        role_keywords=["ai engineer"],
        excluded_title_keywords=["senior", "manager"]
    )

    result = filter_jobs(
        [job1, job2, job3, job1],
        criteria
    )

    assert len(result.jobs) == 1
    assert result.duplicate_count == 1
    assert len(result.rejected) == 2


def test_location_preference():

    job1 = make_job("1", "AI Engineer", "Bengaluru")
    job2 = make_job("2", "AI Engineer", "Remote")

    criteria = JobSearchCriteria(
        preferred_locations=["remote"]
    )

    result = filter_jobs([job1, job2], criteria)

    assert len(result.jobs) == 2
    assert result.jobs[0].source_job_id == "2"