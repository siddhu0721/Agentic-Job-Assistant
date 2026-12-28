from job_cache import JobCache, content_fingerprint
from schemas import DiscoveredJob, JobDescription


def test_persistent_cache(tmp_path):

    db_path = tmp_path / "test_cache.db"

    job = DiscoveredJob(
        source="greenhouse",
        board_token="example",
        source_job_id="101",
        company="Example",
        title="Software Engineer",
        description="Python required",
        application_link="https://example.com/jobs/101"
    )

    analysis = JobDescription(
        company="Example",
        role="Software Engineer",
        required_skills=["Python"]
    )

    fingerprint = content_fingerprint(job.description)

    cache = JobCache(db_path)

    assert cache.get(job, fingerprint) is None

    cache.put(job, fingerprint, analysis)

    # Create a new instance using the same database.
    new_cache = JobCache(db_path)

    assert new_cache.get(job, fingerprint) == analysis

    changed = content_fingerprint("Python and SQL required")

    assert new_cache.get(job, changed) is None

    assert new_cache.get(
        job,
        fingerprint,
        version="jd-v2"
    ) is None