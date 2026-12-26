
from pydantic import BaseModel, Field
from typing import Literal, Optional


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
        description="Minimum required experience in years"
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
