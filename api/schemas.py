from schemas import JobSearchCriteria, RankedJob
from uuid import UUID
from typing import Any, Literal, Annotated

from pydantic import (
    BaseModel,
    Field,
    StrictBool,
    StringConstraints
)

from pydantic import ConfigDict

class SearchRequest(BaseModel):

    criteria: JobSearchCriteria | None = None

    max_results: int = Field(
        default=10,
        ge=1,
        le=20
    )

    max_analyses: int | None = Field(
        default=None,
        ge=0
    )

class SearchResponse(BaseModel):

    discovered_count: int
    analyzed_count: int
    filtered_count: int

    failed_sources: list[str]
    failed_analysis_count: int
    skipped_count: int

    deferred_count: int
    cache_hits: int
    fresh_extractions: int

    jobs: list[RankedJob]


class ChatRequest(BaseModel):

    thread_id: UUID | None = None

    message: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=10000
        )
    ]


class ChatMessage(BaseModel):

    id: str | None = None
    role: Literal["user", "assistant"]
    content: str


class PendingToolCall(BaseModel):

    id: str
    name: str
    args: dict[str, Any]


class PendingApproval(BaseModel):

    interrupt_id: str
    checkpoint_id: str

    calls: list[PendingToolCall]


class ApprovalRequest(BaseModel):

    interrupt_id: str
    checkpoint_id: str

    decisions: dict[str, StrictBool]


class ChatResponse(BaseModel):

    thread_id: UUID

    status: Literal[
        "ready",
        "awaiting_approval",
        "incomplete"
    ]

    messages: list[ChatMessage]

    approval: PendingApproval | None = None

class AlertJobSummary(BaseModel):
    model_config = ConfigDict(extra="allow")

    company: str
    title: str
    application_link: str | None = None


class AlertItem(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: int
    watch_id: str
    created_at: str
    job: AlertJobSummary
