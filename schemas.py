
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Literal, Optional, Self

class JobDescription(BaseModel):

    company: Optional[str] = Field(
        default=None,
        description="Name of the hiring company"
    )

    role: Optional[str] = Field(
        default=None,
        description="Title of the job position"
    )

    location: Optional[str] = None

    domain: Optional[str] = None

    employment_type: Optional[
        Literal["Full-time", "Internship", "Part-time", "Contract"]
    ] = None

    work_mode: Optional[
        Literal["Remote", "Onsite", "Hybrid"]
    ] = None

    min_experience: Optional[float] = Field(
        default=None,
        ge=0,
        description="Minimum mandatory professional experience in years, excluding preferred experience"
    )

    max_experience: Optional[float] = Field(
        default=None,
        ge=0,
        description="Maximum required experience in years"
    )

    required_skills: list[str] = Field(default_factory=list)

    preferred_skills: list[str] = Field(default_factory=list)

    education: Optional[str] = None

    eligible_branches: list[str] = Field(default_factory=list)

    eligible_batches: list[int] = Field(default_factory=list)

    fresher_eligible: Optional[bool] = Field(
        default=None,
        description="Whether candidates with zero professional experience are eligible"
    )

    salary: Optional[str] = None

    application_deadline: Optional[str] = None

    application_link: Optional[str] = None

    @field_validator("required_skills", "preferred_skills")

    @classmethod
    def clean_skills(cls, skills: list[str]) -> list[str]:

        seen = set()
        result = []

        for skill in skills:
            skill = skill.strip()

            if skill and skill.casefold() not in seen:
                seen.add(skill.casefold())
                result.append(skill)

        return result

    @model_validator(mode="after")
    def validate_experience(self)->Self:

        mn = self.min_experience
        mx = self.max_experience

        if mn is not None and mx is not None:
            if mn > mx:
                raise ValueError(
                    "Minimum experience cannot exceed maximum experience"
                )

        if mn is not None and mn > 0:
            if self.fresher_eligible is True:
                raise ValueError(
                    "Freshers cannot be eligible when prior experience is mandatory"
                )

        return self

class Education(BaseModel):

    degree: Optional[str] = None
    branch: Optional[str] = None
    graduation_year: Optional[int] = None


class WorkExperience(BaseModel):

    role: Optional[str] = None

    employment_type: Optional[
        Literal["Full-time", "Internship", "Part-time", "Contract"]
    ] = None

    duration_months: Optional[int] = Field(
        default=None,
        ge=0
    )

    technologies: list[str] = Field(default_factory=list)

    responsibilities: list[str] = Field(default_factory=list)


class Project(BaseModel):

    name: Optional[str] = None

    description: Optional[str] = None

    technologies: list[str] = Field(default_factory=list)


class CandidateProfile(BaseModel):

    education: list[Education] = Field(default_factory=list)

    skills: list[str] = Field(default_factory=list)

    experience: list[WorkExperience] = Field(default_factory=list)

    projects: list[Project] = Field(default_factory=list)

    professional_experience_years: Optional[float] = Field(
        default=None,
        ge=0
    )

    courses: list[str] = Field(default_factory=list)

    certifications: list[str] = Field(default_factory=list)


class EligibilityCheck(BaseModel):

    criterion: str

    status: Literal[
        "Met",
        "Not met",
        "Unknown",
        "Not specified"
    ]

    reason: str


class MatchResult(BaseModel):

    matched_required_skills: list[str] = Field(default_factory=list)

    missing_required_skills: list[str] = Field(default_factory=list)

    matched_preferred_skills: list[str] = Field(default_factory=list)

    missing_preferred_skills: list[str] = Field(default_factory=list)

    required_skill_score: Optional[float] = Field(
        default=None, ge=0, le=100
    )

    preferred_skill_score: Optional[float] = Field(
        default=None, ge=0, le=100
    )

    eligibility_checks: list[EligibilityCheck] = Field(
        default_factory=list
    )

    eligibility_status: Literal[
        "Meets checked requirements",
        "Does not meet requirements",
        "Needs review",
        "No explicit restrictions"
    ]


class SemanticMatch(BaseModel):

    required_skill: str

    related_skill: str

    similarity: float = Field(ge=-1, le=1)


class MatchAdvice(BaseModel):

    summary: str

    transferable_skills: list[str] = Field(default_factory=list)

    learning_priorities: list[str] = Field(default_factory=list)

    suggested_resume_improvements: list[str] = Field(
        default_factory=list
    )

    uncertainties: list[str] = Field(default_factory=list)


class HybridMatchResult(BaseModel):

    exact_match: MatchResult

    semantic_matches: list[SemanticMatch] = Field(
        default_factory=list
    )

    advice: Optional[MatchAdvice] = None


class ApplicationAnalysis(BaseModel):

    job: JobDescription

    result: HybridMatchResult

    analysis_mode: Literal["Basic", "Hybrid"]


ApplicationStatus = Literal[
    "Interested",
    "Applied",
    "Interviewing",
    "Offer",
    "Rejected",
    "Withdrawn"
]


class ApplicationRecord(BaseModel):

    id: int

    company: str

    role: str

    application_link: Optional[str] = None

    status: ApplicationStatus

    created_at: str

    updated_at: str

