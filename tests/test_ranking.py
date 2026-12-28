from ranking import (
    calculate_relevance_score,
    get_eligibility_group,
    calculate_coverage
)


def test_weighted_score():
    assert calculate_relevance_score(80, 60) == 76


def test_missing_preferred_skills():
    assert calculate_relevance_score(80, None) == 80


def test_missing_required_skills():
    assert calculate_relevance_score(None, 80) is None


def test_eligibility_normalization():

    assert get_eligibility_group("Eligible") == "eligible"

    assert get_eligibility_group("Not Eligible") == "ineligible"

    assert get_eligibility_group("Unknown") == "needs_review"


def test_skill_coverage():

    coverage = calculate_coverage(
        ["Python", "SQL", "Docker"],
        {"python", "sql"}
    )

    assert round(coverage, 2) == 66.67