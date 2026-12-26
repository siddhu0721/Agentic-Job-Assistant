import pytest

from pydantic import ValidationError
from schemas import JobDescription


def test_valid_experience():

    job = JobDescription(
        min_experience=0,
        max_experience=2
    )

    assert job.min_experience == 0
    assert job.max_experience == 2


def test_invalid_experience():

    with pytest.raises(ValidationError):
        JobDescription(
            min_experience=5,
            max_experience=2
        )


def test_duplicate_skills():

    job = JobDescription(
        required_skills=["Python", "python", " SQL ", ""]
    )

    assert job.required_skills == ["Python", "SQL"]


def test_fresher_conflict():

    with pytest.raises(ValidationError):
        JobDescription(
            min_experience=3,
            fresher_eligible=True
        )


def test_missing_information():

    job = JobDescription()

    assert job.salary is None
    assert job.required_skills == []