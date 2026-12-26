import pytest

from langchain_core.runnables import RunnableLambda
from analyzer import analyze_job


def test_empty_description():

    with pytest.raises(ValueError):
        analyze_job("   ")


def test_analyze_job():

    mock_chain = RunnableLambda(
        lambda x: {
            "company": "ABC Technologies",
            "role": "Software Engineer",
            "required_skills": ["Python", "SQL"],
            "fresher_eligible": True
        }
    )

    result = analyze_job(
        "Sample job description",
        chain=mock_chain
    )

    assert result.company == "ABC Technologies"
    assert result.role == "Software Engineer"
    assert result.fresher_eligible is True
    assert result.required_skills == ["Python", "SQL"]