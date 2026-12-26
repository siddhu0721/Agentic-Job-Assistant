from schemas import CandidateProfile, JobDescription
from workflow import analyze_application


def test_basic_workflow(monkeypatch):

    candidate = CandidateProfile(
        skills=["Python", "SQL"]
    )

    fake_job = JobDescription(
        role="Software Engineer",
        required_skills=["Python", "SQL", "Docker"]
    )

    monkeypatch.setattr(
        "workflow.analyze_job",
        lambda jd: fake_job
    )

    result = analyze_application(
        candidate,
        "Sample job description",
        mode="basic"
    )

    assert result.job.role == "Software Engineer"
    assert result.analysis_mode == "Basic"

    assert (
        result.result.exact_match.required_skill_score
        == 66.67
    )

    assert (
        result.result.exact_match.missing_required_skills
        == ["Docker"]
    )