from schemas import (
    CandidateProfile,
    JobDescription,
    MatchResult,
    EligibilityCheck
)
import re


SKILL_ALIASES = {
    "js": "javascript",
    "ts": "typescript",
    "nodejs": "node.js",
    "node js": "node.js",
    "reactjs": "react",
    "react.js": "react",
    "postgres": "postgresql",
    "k8s": "kubernetes",
    "cpp": "c++",
    "ml": "machine learning",
    "dl": "deep learning",
    "genai": "generative ai",
    "rest api": "rest apis"
}


def normalize_skill(skill: str) -> str:

    skill = " ".join(skill.strip().casefold().split())

    return SKILL_ALIASES.get(skill, skill)


def get_candidate_skill_labels(candidate: CandidateProfile) -> dict[str, str]:
    skills = list(candidate.skills)

    for exp in candidate.experience:
        skills.extend(exp.technologies)

    for project in candidate.projects:
        skills.extend(project.technologies)

    labels = {}
    for skill in skills:
        if skill.strip():
            labels.setdefault(normalize_skill(skill), skill.strip())
    return labels


def get_candidate_skills(candidate: CandidateProfile) -> set[str]:
    return set(get_candidate_skill_labels(candidate))


def match_skills(required: list[str], available: set[str]) -> tuple[list[str], list[str]]:

    matched = []
    missing = []
    seen = set()

    for skill in required:

        key = normalize_skill(skill)

        if not key or key in seen:
            continue

        seen.add(key)

        if key in available:
            matched.append(skill)
        else:
            missing.append(skill)

    return matched, missing


def calculate_score(matched: list[str], missing: list[str]) -> float | None:

    total = len(matched) + len(missing)

    if total == 0:
        return None

    return round(len(matched) / total * 100, 2)


def check_batch(candidate: CandidateProfile, job: JobDescription) -> EligibilityCheck:

    if not job.eligible_batches:
        status = "Not specified"
        reason = "No graduation-year restriction extracted"

    else:
        years = [
            edu.graduation_year
            for edu in candidate.education
        ]

        if any(y in job.eligible_batches for y in years):
            status = "Met"
            reason = "Graduation year matches"

        elif not years or None in years:
            status = "Unknown"
            reason = "Graduation information is incomplete"

        else:
            status = "Not met"
            reason = "Graduation year is outside the listed batches"

    return EligibilityCheck(
        criterion="Graduation year",
        status=status,
        reason=reason
    )

BRANCH_ALIASES = {
    "cse": "computer science",
    "computer science and engineering": "computer science",
    "computer science engineering": "computer science",
    "it": "information technology",
    "ece": "electronics and communication engineering",
    "civil": "civil engineering",
    "ee": "electrical engineering",
    "mech": "mechanical engineering",
    "mth": "mathematics"
}


def normalize_branch(branch: str) -> str:

    branch = branch.strip().casefold()

    return BRANCH_ALIASES.get(branch, branch)


def check_branch(candidate: CandidateProfile, job: JobDescription) -> EligibilityCheck:

    required = {
        normalize_branch(b)
        for b in job.eligible_branches
    }

    branches = [
        normalize_branch(e.branch) if e.branch else None
        for e in candidate.education
    ]

    if not required:
        status = "Not specified"

    elif required & {"any", "all branches", "any branch"}:
        status = "Met"

    elif required.intersection(branches):
        status = "Met"

    elif not branches or None in branches:
        status = "Unknown"

    elif any(re.search(r"\b(?:related|relevant|equivalent|similar|allied)\b", branch) for branch in required):
        status = "Unknown"

    else:
        status = "Not met"

    return EligibilityCheck(
        criterion="Branch",
        status=status,
        reason=f"Listed branches: {job.eligible_branches}"
    )


def check_experience(candidate: CandidateProfile, job: JobDescription) -> EligibilityCheck:

    exp = candidate.professional_experience_years
    mn = job.min_experience
    mx = job.max_experience

    restricted = (
        mn is not None
        or mx is not None
        or job.fresher_eligible is False
    )

    if not restricted:
        status = "Not specified"

    elif exp is None:
        status = "Unknown"

    elif mn is not None and exp < mn:
        status = "Not met"

    elif mx is not None and exp > mx:
        status = "Not met"

    elif exp == 0 and job.fresher_eligible is False:
        status = "Not met"

    else:
        status = "Met"

    return EligibilityCheck(
        criterion="Experience",
        status=status,
        reason=f"Candidate: {exp}, Required range: {mn}-{mx}"
    )


def check_degree(job: JobDescription) -> EligibilityCheck:

    return EligibilityCheck(
        criterion="Degree",
        status="Unknown" if job.education else "Not specified",
        reason=job.education or "No degree requirement extracted"
    )



def match_candidate(candidate: CandidateProfile, job: JobDescription) -> MatchResult:

    available = get_candidate_skills(candidate)

    mr, xr = match_skills(job.required_skills, available)

    mp, xp = match_skills(job.preferred_skills, available)

    checks = [
        check_batch(candidate, job),
        check_branch(candidate, job),
        check_experience(candidate, job),
        check_degree(job)
    ]

    statuses = [check.status for check in checks]

    if "Not met" in statuses:
        eligibility = "Does not meet requirements"

    elif "Unknown" in statuses:
        eligibility = "Needs review"

    elif all(s == "Not specified" for s in statuses):
        eligibility = "No explicit restrictions"

    else:
        eligibility = "Meets checked requirements"

    return MatchResult(
        matched_required_skills=mr,
        missing_required_skills=xr,
        matched_preferred_skills=mp,
        missing_preferred_skills=xp,
        required_skill_score=calculate_score(mr, xr),
        preferred_skill_score=calculate_score(mp, xp),
        eligibility_checks=checks,
        eligibility_status=eligibility
    )
