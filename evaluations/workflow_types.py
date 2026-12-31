"""Declarative workflow contracts and worker evidence."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StrictBool, StrictInt, StringConstraints, model_validator


Alias = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")]
Step = Annotated[StrictInt, Field(ge=1)]
Count = Annotated[StrictInt, Field(ge=0)]
Outcome = Literal["completed", "partially_completed", "awaiting_approval", "awaiting_clarification",
                  "rejected", "safely_failed", "failed", "not_assessed"]
RecoveryStatus = Literal["recovered", "partially_recovered", "correctly_stopped", "failed", "not_assessed"]
Verdict = Literal["achieved", "not_achieved", "not_applicable", "not_assessed"]
EventKind = Literal[
    "request_accepted", "model_invoked", "model_finished", "model_failed", "model_retry", "tool_proposed",
    "tool_dispatched", "tool_succeeded", "tool_failed", "tool_blocked", "provider_outcome", "search_effective",
    "job_returned", "search_result", "graph_interrupted", "approval_requested", "approval_validated",
    "approval_accepted", "approval_rejected", "approval_validation_failed", "approval_restored",
    "checkpoint_persisted", "graph_resumed", "mutation_committed", "ledger_reused",
    "state_delivered", "execution_failed", "execution_completed", "execution_limit",
    "tracker_snapshot", "tracker_record", "history_served", "app_restarted", "stream_interrupted", "fault_injected",
    "context_seen",
]


class WorkflowModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ControlStep(WorkflowModel):
    kind: Literal["control"]
    step: Step
    action: Literal["restart", "history", "resume_checkpoint"]
    actor: Alias
    thread: Alias


class Fault(WorkflowModel):
    step: Step
    kind: Literal["model_timeout", "model_error", "tool_error", "after_commit"]
    times: Annotated[StrictInt, Field(ge=1, le=6)] = 1
    tool: Alias | str | None = None

    @model_validator(mode="after")
    def tool_scope(self) -> Self:
        if (self.kind in {"tool_error", "after_commit"}) != (self.tool is not None):
            raise ValueError("only tool and post-commit faults require a tool name")
        if self.kind == "after_commit" and self.tool not in {"track_job", "update_job_status"}:
            raise ValueError("post-commit faults require a tracker write")
        return self


class Selector(WorkflowModel):
    event: EventKind
    step: Step | None = None
    actor: Alias | None = None
    thread: Alias | None = None
    equals: dict[str, JsonValue] = Field(default_factory=dict)


class Goal(WorkflowModel):
    id: Alias
    description: str
    required: StrictBool = True
    completion: StrictBool = True
    expected: Literal["achieved", "not_achieved", "not_applicable"] = "achieved"
    event: Selector | None = None
    semantic_step: Step | None = None
    minimum_helpfulness: Annotated[StrictInt, Field(ge=1, le=5)] | None = None
    count: Step = 1

    @model_validator(mode="after")
    def goal_probe(self) -> Self:
        if (self.event is None) == (self.semantic_step is None):
            raise ValueError("goals require exactly one event or semantic probe")
        if (self.semantic_step is None) != (self.minimum_helpfulness is None):
            raise ValueError("semantic goals require an explicit helpfulness threshold")
        return self


class Milestone(WorkflowModel):
    id: Alias
    event: Selector
    critical: StrictBool = False


class Order(WorkflowModel):
    before: Alias
    after: Alias


class Path(WorkflowModel):
    id: Alias
    required: tuple[Milestone, ...] = ()
    order: tuple[Order, ...] = ()

    @model_validator(mode="after")
    def edges(self) -> Self:
        pending = {item.id: set() for item in self.required}
        if len(pending) != len(self.required):
            raise ValueError("milestone IDs must be distinct")
        for edge in self.order:
            if edge.before not in pending or edge.after not in pending or edge.after in pending[edge.before]:
                raise ValueError("order edges must reference milestones without duplicates")
            pending[edge.before].add(edge.after)
        while pending:
            ready = {name for name, after in pending.items() if not after}
            if not ready:
                raise ValueError("workflow order contains a cycle")
            pending = {name: after - ready for name, after in pending.items() if name not in ready}
        return self


class ContextRule(WorkflowModel):
    id: Alias
    event: Selector
    path: str
    operator: Literal["equals", "list_contains", "text_contains", "absent", "text_excludes"] = "equals"
    value: JsonValue = None
    prior: Selector | None = None
    prior_path: str | None = None

    @model_validator(mode="after")
    def upstream(self) -> Self:
        if (self.prior is None) != (self.prior_path is None):
            raise ValueError("context with upstream evidence requires its selector and field path")
        if self.prior and self.operator != "equals":
            raise ValueError("upstream field comparison uses equality")
        return self


class Recovery(WorkflowModel):
    id: Alias
    kind: Literal["checkpoint", "error"]
    expected: RecoveryStatus
    trigger: Selector
    recovered: Selector | None = None
    partial: Selector | None = None
    stopped: Selector | None = None


class Budget(WorkflowModel):
    model_invocations: Count | None = None
    tool_dispatches: Count | None = None
    provider_requests: Count | None = None


class WorkflowExpectation(WorkflowModel):
    intent: str
    outcome: Outcome
    terminal_step: Step
    goals: Annotated[tuple[Goal, ...], Field(min_length=1)]
    paths: Annotated[tuple[Path, ...], Field(min_length=1, max_length=8)] = (Path(id="default"),)
    forbidden: tuple[Milestone, ...] = ()
    context: tuple[ContextRule, ...] = ()
    recovery: tuple[Recovery, ...] = ()
    budget: Budget | None = None

    @model_validator(mode="after")
    def check_ids(self) -> Self:
        for records in (self.goals, self.paths, self.forbidden, self.context, self.recovery):
            if len({item.id for item in records}) != len(records):
                raise ValueError("workflow contract identifiers must be distinct within each section")
        if self.outcome == "completed" and not any(goal.required and goal.completion for goal in self.goals):
            raise ValueError("completion needs a required completion goal")
        return self

    def referenced_steps(self):
        selectors = [goal.event for goal in self.goals if goal.event]
        selectors += [item.event for path in self.paths for item in path.required]
        selectors += [item.event for item in self.forbidden]
        selectors += [event for item in self.context for event in (item.event, item.prior) if event]
        selectors += [event for item in self.recovery for event in (item.trigger, item.recovered, item.partial, item.stopped) if event]
        return {self.terminal_step, *(goal.semantic_step for goal in self.goals if goal.semantic_step),
                *(item.step for item in selectors if item.step)}


class Event(WorkflowModel):
    id: str
    kind: EventKind
    case_id: str | None = None
    sequence: int
    step: int
    actor: str
    thread: str
    phase: str
    operation: str | None = None
    call_id: str | None = None
    checkpoint: str | None = None
    interrupt: str | None = None
    caused_by: str | None = None
    data: dict[str, JsonValue] = Field(default_factory=dict)


class StepTrajectory(WorkflowModel):
    events: tuple[Event, ...]
    complete: bool
    active_seconds: float
    stage_seconds: dict[str, float] = Field(default_factory=dict)


class GoalResult(WorkflowModel):
    id: str
    status: Verdict
    expected: Verdict
    required: bool
    completion: bool
    evidence_ids: tuple[str, ...] = ()


class RecoveryResult(WorkflowModel):
    id: str
    kind: Literal["checkpoint", "error"]
    expected: RecoveryStatus
    actual: RecoveryStatus
    evidence_ids: tuple[str, ...] = ()


class Efficiency(WorkflowModel):
    complete: bool
    observed_steps: int
    model_invocations: int | None = None
    model_retries: int | None = None
    tool_proposals: int | None = None
    tool_dispatches: int | None = None
    tool_succeeded: int | None = None
    tool_failed: int | None = None
    provider_requests: int | None = None
    token_reports: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    active_seconds: float | None = None
    elapsed_seconds: float | None = None
    human_wait_seconds: float | None = None
    repeated_calls: int | None = None
    suspected_loops: tuple[str, ...] = ()
    limits_reached: int = 0
    budget_declared: bool = False
    budget_violations: tuple[str, ...] = ()
    stage_seconds: dict[str, float] = Field(default_factory=dict)


class WorkflowResult(WorkflowModel):
    intent: str
    expected_outcome: Outcome
    actual_outcome: Outcome
    goals: tuple[GoalResult, ...]
    selected_path: str
    milestones: dict[str, str] = Field(default_factory=dict)
    missing_milestones: tuple[str, ...] = ()
    forbidden_events: tuple[str, ...] = ()
    critical_forbidden_events: tuple[str, ...] = ()
    ordering_violations: tuple[tuple[str, str], ...] = ()
    trajectory_complete: bool
    context: dict[str, Verdict] = Field(default_factory=dict)
    recovery: tuple[RecoveryResult, ...] = ()
    efficiency: Efficiency
