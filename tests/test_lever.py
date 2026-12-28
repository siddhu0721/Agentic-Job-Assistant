from job_sources.lever import normalize_lever_job


def test_normalize_lever_job():

    item = {
        "id": "101",
        "text": "AI Engineer Intern",
        "categories": {
            "location": "Bengaluru",
            "commitment": "Internship"
        },
        "workplaceType": "hybrid",
        "descriptionPlain": "AI engineering role",
        "lists": [
            {
                "text": "Requirements",
                "content": "<li>Python</li>"
            }
        ],
        "applyUrl": "https://example.com/jobs/101"
    }

    job = normalize_lever_job(
        item,
        "example",
        "Example Company"
    )

    assert job.source == "lever"
    assert job.source_job_id == "101"

    assert job.source_work_mode == "Hybrid"
    assert job.source_employment_type == "Internship"

    assert "Python" in job.description
    assert "Requirements" in job.description