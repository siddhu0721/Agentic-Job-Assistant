
from pydantic import AwareDatetime, BaseModel, Field, field_validator, model_validator, HttpUrl, EmailStr, SecretStr
from typing import Literal, Optional, Self

from datetime import datetime, timezone


class AuthCredentials(BaseModel):
    email: EmailStr
    password: SecretStr


REGISTRATION_PASSWORD_MIN = 15
AUTH_PASSWORD_MAX = 128


class RegistrationCredentials(BaseModel):
    email: EmailStr
    password: SecretStr = Field(min_length=REGISTRATION_PASSWORD_MIN, max_length=AUTH_PASSWORD_MAX)


class UserPublic(BaseModel):
    id: str
    email: EmailStr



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

class DiscoveredJob(BaseModel):
    source: Literal["greenhouse", "lever"]
    board_token: str
    source_job_id: str

    company: str
    title: str
    location: str | None = None
    description: str
    application_link: HttpUrl

    updated_at: datetime | None = None
    source_employment_type: Literal[
        "Full-time",
        "Internship",
        "Part-time",
        "Contract"
    ] | None = None

    source_work_mode: Literal[
        "Remote",
        "Onsite",
        "Hybrid"
    ] | None = None

    verified_at: datetime | None = None

    source_application_deadline: datetime | None = None


class DiscoveryResult(BaseModel):

    jobs: list[DiscoveredJob] = Field(
        default_factory=list
    )

    successful_sources: dict[str, int] = Field(
        default_factory=dict
    )

    failed_sources: dict[str, str] = Field(
        default_factory=dict
    )

class JobSearchCriteria(BaseModel):

    role_keywords: list[str] = Field(
        default_factory=list
    )

    excluded_title_keywords: list[str] = Field(
        default_factory=list
    )

    preferred_locations: list[str] = Field(
        default_factory=list
    )


class RejectedJob(BaseModel):
    job: DiscoveredJob
    reason: str


class FilterResult(BaseModel):

    jobs: list[DiscoveredJob] = Field(
        default_factory=list
    )

    rejected: list[RejectedJob] = Field(
        default_factory=list
    )

    duplicate_count: int = 0

class DiscoveredJobAnalysis(BaseModel):
    source_job: DiscoveredJob
    analysis: ApplicationAnalysis


class JobAnalysisIssue(BaseModel):
    job: DiscoveredJob
    reason: str


class BatchAnalysisResult(BaseModel):

    analyzed: list[DiscoveredJobAnalysis] = Field(
        default_factory=list
    )

    failed: list[JobAnalysisIssue] = Field(
        default_factory=list
    )

    skipped: list[JobAnalysisIssue] = Field(
        default_factory=list
    )

    deferred: list[DiscoveredJob] = Field(
        default_factory=list
    )

    attempted_count: int = 0
    cache_hits: int = 0
    fresh_extractions: int = 0

class InventoryReport(BaseModel):

    new_jobs: list[DiscoveredJob] = Field(
        default_factory=list
    )

    changed_jobs: list[DiscoveredJob] = Field(
        default_factory=list
    )

    reappeared_jobs: list[DiscoveredJob] = Field(
        default_factory=list
    )

    unchanged_count: int = 0
    marked_missing_count: int = 0
    marked_unavailable_count: int = 0

class JobSearchResult(BaseModel):
    discovery: DiscoveryResult
    filtering: FilterResult
    analysis: BatchAnalysisResult
    inventory: InventoryReport | None = None

class RankedJob(BaseModel):

    item: DiscoveredJobAnalysis

    eligibility_group: Literal[
        "eligible",
        "needs_review",
        "ineligible"
    ]

    required_coverage: float | None
    preferred_coverage: float | None
    relevance_score: float | None

    preferred_location: bool

class WebJobLead(BaseModel):

    source: Literal["tavily"] = "tavily"

    title: str
    url: HttpUrl
    snippet: str

    search_score: float | None = None

    provider: Literal["greenhouse", "lever"] | None = None

    board_token: str | None = None
    posting_id: str | None = None

    verification_status: Literal[
        "unverified"
    ] = "unverified"

class VerificationIssue(BaseModel):

    lead: WebJobLead
    reason: str


class VerificationResult(BaseModel):

    jobs: list[DiscoveredJob] = Field(
        default_factory=list
    )

    unavailable: list[WebJobLead] = Field(
        default_factory=list
    )

    unsupported: list[WebJobLead] = Field(
        default_factory=list
    )

    failed: list[VerificationIssue] = Field(
        default_factory=list
    )

class InventoryRecord(BaseModel):

    job: DiscoveredJob

    status: Literal[
        "observed",
        "missing",
        "unavailable"
    ]

    first_seen_at: datetime
    last_seen_at: datetime
    last_changed_at: datetime

class JobWatch(BaseModel):

    watch_id: str
    profile_path: str

    criteria: JobSearchCriteria

    employment_types: list[str] = Field(
        default_factory=list
    )

    work_modes: list[str] = Field(
        default_factory=list
    )

    min_relevance: float = Field(
        default=60,
        ge=0,
        le=100
    )

    include_needs_review: bool = True

class WatchSettings(BaseModel):

    criteria: JobSearchCriteria

    employment_types: list[Literal["Full-time", "Internship", "Part-time", "Contract"]] = Field(default_factory=list)

    work_modes: list[Literal["Remote", "Onsite", "Hybrid"]] = Field(default_factory=list)

    min_relevance: float = Field(default=60, ge=0, le=100)

    include_needs_review: bool = True

    interval_minutes: int = Field(default=60, ge=1, le=525_600)

    enabled: bool = True


class ScheduledWatch(WatchSettings):
    watch_id: str

    created_at: AwareDatetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

