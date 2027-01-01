"""Small wire schema shared by the telemetry writer and reader."""

from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, StrictInt, model_validator


OperationName = Literal["chat", "approval", "search", "watch", "auth"]
EventStage = Literal[
    "accepted", "worker_started", "graph_started", "graph_returned", "final_state_ready", "state_yielded",
    "stream_finalized", "discovery_started", "discovery_finished", "failed", "terminal", "model",
    "tool", "provider", "cache", "state_preparation", "client_disconnected", "sink_health",
    "profile_context", "discovery_route", "discovery_results", "tool_selection",
    "auth_event",
]
Outcome = Literal[
    "completed", "failed", "awaiting_approval", "incomplete", "rejected", "deferred", "skipped",
    "partial", "empty", "hit", "miss", "disconnected", "loss",
]
TERMINALS = {"completed", "failed", "awaiting_approval", "incomplete", "rejected", "deferred", "skipped", "partial", "empty"}
ToolName = Literal[
    "track_job", "update_job_status", "get_job", "list_jobs", "analyze_job_description",
    "match_job", "search_job_opportunities", "search_web_job_leads", "unknown",
]
TOOL_NAMES = set(ToolName.__args__)
AuthEvent = Literal[
    "login_succeeded", "login_failed", "login_throttled", "registration_throttled",
    "session_validation_failed", "logout", "rate_limiter_unavailable",
]


class DiscoveryCounts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    retrieved: StrictInt = Field(ge=0)
    verified: StrictInt = Field(ge=0)
    unverified: StrictInt = Field(ge=0)
    eligible: StrictInt = Field(ge=0)
    ineligible: StrictInt = Field(ge=0)
    uncertain: StrictInt = Field(ge=0)
    recommended: StrictInt = Field(ge=0)


class TelemetryEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1] = 1
    app_version: Literal["v10"] = "v10"
    at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    event_id: UUID = Field(default_factory=uuid4)
    operation_id: UUID | None = None
    operation: OperationName | None = None
    stage: EventStage
    outcome: Outcome | None = None
    elapsed_ms: FiniteFloat | None = Field(default=None, ge=0)
    category: Literal["greenhouse", "lever", "tavily", "other_provider", "agent_model", "job_extractor"] | None = None
    input_tokens: StrictInt | None = Field(default=None, ge=0)
    output_tokens: StrictInt | None = Field(default=None, ge=0)
    dropped: StrictInt | None = Field(default=None, ge=0)
    write_errors: StrictInt | None = Field(default=None, ge=0)
    profile_status: Literal["available", "incomplete", "missing"] | None = None
    search_path: Literal["personalized", "generic", "redirected", "blocked_missing_profile"] | None = None
    tool_name: ToolName | None = None
    discovery_counts: DiscoveryCounts | None = None
    auth_event: AuthEvent | None = None

    @model_validator(mode="after")
    def check_event(self):
        if self.at.utcoffset() != timedelta(0):
            raise ValueError("timestamps must be UTC")
        if self.stage == "sink_health":
            if (self.operation is not None or self.operation_id is not None
                    or self.outcome != "loss" or not (self.dropped or self.write_errors)):
                raise ValueError("invalid telemetry loss event")
        elif (self.operation is None or self.operation_id is None or self.dropped is not None
              or self.write_errors is not None):
            raise ValueError("operation events require diagnostic identifiers")
        if self.stage == "terminal" and self.outcome not in TERMINALS:
            raise ValueError("operation terminal requires a classified outcome")
        if self.stage in {"model", "tool", "provider"} and self.outcome not in {"completed", "failed", "empty"}:
            raise ValueError("sample events require an outcome")
        if self.stage == "cache" and self.outcome not in {"hit", "miss"}:
            raise ValueError("cache event requires a hit or miss")
        if self.stage != "model" and any(value is not None for value in (self.input_tokens, self.output_tokens)):
            raise ValueError("token counts require a model invocation sample")
        if self.profile_status is not None and self.stage != "profile_context":
            raise ValueError("profile status requires a profile context event")
        if self.search_path is not None and self.stage not in {"discovery_route", "discovery_results"}:
            raise ValueError("search path requires a discovery event")
        if self.tool_name is not None and self.stage not in {"tool_selection", "tool"}:
            raise ValueError("tool label requires a tool event")
        if self.discovery_counts is not None and self.stage != "discovery_results":
            raise ValueError("discovery counts require a search result event")
        if self.stage == "auth_event":
            if self.operation != "auth" or self.auth_event is None:
                raise ValueError("authentication events require an allowlisted event name")
        elif self.auth_event is not None or self.operation == "auth":
            raise ValueError("authentication fields require an authentication event")
        return self
