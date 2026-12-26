from schemas import (
    CandidateProfile,
    ApplicationAnalysis,
    HybridMatchResult
)

from analyzer import analyze_job
from matcher import match_candidate
from hybrid_matcher import hybrid_match


def analyze_application(candidate: CandidateProfile, jd: str, mode: str = "basic") -> ApplicationAnalysis:

    mode = mode.lower()

    if mode not in {"basic", "hybrid"}:
        raise ValueError("Invalid analysis mode")

    job = analyze_job(jd)

    if mode == "basic":

        result = HybridMatchResult(
            exact_match=match_candidate(candidate, job)
        )

    else:

        result = hybrid_match(candidate, job)

    return ApplicationAnalysis(
        job=job,
        result=result,
        analysis_mode=mode.capitalize()
    )


def analyze_multiple_jobs(candidate: CandidateProfile, descriptions: list[str], mode: str = "basic") -> list[ApplicationAnalysis]:

    results = []

    for jd in descriptions:

        try:
            result = analyze_application(
                candidate,
                jd,
                mode
            )

            results.append(result)

        except Exception as e:
            print(f"Job analysis failed: {e}")

    return results


def rank_jobs(results: list[ApplicationAnalysis]) -> list[ApplicationAnalysis]:

    def score(item):

        value = item.result.exact_match.required_skill_score

        return -1 if value is None else value

    return sorted(
        results,
        key=score,
        reverse=True
    )