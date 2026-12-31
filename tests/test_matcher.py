from matcher import (
    normalize_skill,
    match_skills,
    calculate_score,
    match_candidate
)

from schemas import CandidateProfile, JobDescription, Education


def test_skill_alias():

    assert normalize_skill("JS") == "javascript"


def test_skill_matching():

    matched, missing = match_skills(
        ["Python", "JavaScript", "Docker"],
        {"python", "javascript"}
    )

    assert len(matched) == 2
    assert missing == ["Docker"]


def test_score():

    assert calculate_score(["Python"], ["SQL"]) == 50.0


def test_empty_requirements():

    assert calculate_score([], []) is None


def test_branch_ineligible():

    candidate = CandidateProfile(
        education=[
            Education(branch="Civil Engineering")
        ]
    )

    job = JobDescription(
        eligible_branches=["CSE"]
    )

    result = match_candidate(candidate, job)

    assert result.eligibility_status == "Does not meet requirements"


def test_related_degree_language_preserves_uncertainty():
    candidate = CandidateProfile(education=[Education(branch="Civil Engineering")])
    result = match_candidate(
        candidate, JobDescription(eligible_branches=["Computer Science or related discipline"])
    )
    assert result.eligibility_status == "Needs review"
