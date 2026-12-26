import pytest

from langchain_core.runnables import RunnableLambda
from resume_parser import parse_resume, extract_pdf_text


def test_empty_resume():

    with pytest.raises(ValueError):
        parse_resume(" ")


def test_missing_pdf():

    with pytest.raises(FileNotFoundError):
        extract_pdf_text("nonexistent_resume.pdf")


def test_resume_extraction():

    mock_chain = RunnableLambda(
        lambda x: {
            "education": [
                {
                    "branch": "Civil Engineering",
                    "graduation_year": 2027
                }
            ],
            "skills": ["Python", "SQL"]
        }
    )

    profile = parse_resume(
        "Sample resume",
        chain=mock_chain
    )

    assert profile.education[0].graduation_year == 2027
    assert profile.education[0].branch == "Civil Engineering"
    assert profile.skills == ["Python", "SQL"]
    assert profile.experience == []