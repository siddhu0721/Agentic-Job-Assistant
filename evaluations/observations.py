"""Serializable evidence and results shared by workers, evaluators and reporters."""

from datetime import datetime
from typing import Literal

from pydantic import JsonValue

from .experiment import ExperimentMetadata
from .judging.schemas import ContextMessage, JudgeConfig, JudgeResult
from .schemas import Category, DatasetModel, Split
from .search_models import ProviderResult, SearchEvidence, SearchEvaluation
from .workflow_types import StepTrajectory, WorkflowResult


Mode = Literal["scripted", "live"]
Status = Literal["passed", "failed", "error", "not_assessed", "not_applicable"]


class ToolCallObservation(DatasetModel):
    name: str
    call_id: str
    arguments: dict[str, JsonValue]
    outcome: Literal["succeeded", "failed", "declined", "blocked", "undispatched"] = "undispatched"
    dispatched: bool = False
    result: JsonValue = None
    occurrence_id: str | None = None
    step: int | None = None
    phase: Literal["message", "approval", "control"] | None = None
    position: int | None = None
    proposed_arguments: dict[str, JsonValue] | None = None
    dispatched_arguments: dict[str, JsonValue] | None = None
    validated_arguments: dict[str, JsonValue] | None = None
    validation_failed: bool = False
    execution_error: str | None = None


class TrackerRecord(DatasetModel):
    id: int
    company: str
    role: str
    status: str
    application_link: str | None = None


class LedgerWrite(DatasetModel):
    owner: str
    action: str
    call_id: str
    application_id: int
    arguments: dict[str, JsonValue]


class ApprovalObservation(DatasetModel):
    alias: str
    owner: str
    offered_calls: tuple[ToolCallObservation, ...]
    decisions: dict[str, bool]
    current: bool


class IsolationObservation(DatasetModel):
    foreign_history_status: int
    foreign_responses_private: bool
    actor_tracker_status: int
    actor_tracker_matches_store: bool
    owner_pending_preserved: bool


class StepObservation(DatasetModel):
    step: int
    actor: str
    thread: str
    kind: Literal["message", "approval", "control"]
    status_code: int | None = None
    chat_status: str | None = None
    response: str | None = None
    proposals: tuple[ToolCallObservation, ...] | None = None
    dispatches: tuple[ToolCallObservation, ...] | None = None
    proposal_coverage_complete: bool | None = None
    dispatch_coverage_complete: bool | None = None
    pending: tuple[ToolCallObservation, ...] | None = None
    approval: ApprovalObservation | None = None
    tracker_before: dict[str, tuple[TrackerRecord, ...]] | None = None
    tracker_after: dict[str, tuple[TrackerRecord, ...]] | None = None
    ledger_writes: tuple[LedgerWrite, ...] | None = None
    isolation: IsolationObservation | None = None
    error: str | None = None
    model_context: tuple[ContextMessage, ...] | None = None
    provider_results: tuple[ProviderResult, ...] | None = None
    trajectory: StepTrajectory | None = None


class EligibilityObservation(DatasetModel):
    match_status: str
    rank_group: str
    checks: dict[str, str]


class ExecutionObservation(DatasetModel):
    steps: tuple[StepObservation, ...] = ()
    eligibility: dict[str, EligibilityObservation] = {}
    ranked_jobs: tuple[str, ...] | None = None
    recommended_jobs: tuple[str, ...] | None = None
    searches: tuple[SearchEvidence, ...] = ()
    application_aliases: dict[str, int] = {}
    duration_seconds: float = 0
    workflow_elapsed_seconds: float | None = None
    error: str | None = None


class ArgumentResult(DatasetModel):
    field: str
    operator: str
    status: Literal["passed", "missing", "wrong_type", "incorrect"]
    expected: JsonValue = None
    observed: JsonValue = None
    observed_present: bool


class OccurrenceResult(DatasetModel):
    name: str
    occurrence_id: str
    call_id: str | None = None
    expected_id: str | None = None
    outcome: str | None = None
    arguments: tuple[ArgumentResult, ...] = ()
    schema_invalid_fields: tuple[str, ...] = ()
    schema_missing_fields: tuple[str, ...] = ()

    @property
    def arguments_correct(self):
        return not self.schema_invalid_fields and all(item.status == "passed" for item in self.arguments)


class ToolChannelResult(DatasetModel):
    channel: Literal["proposal", "dispatch"]
    complete: bool
    applicable: bool = True
    selection_applicable: bool = True
    reason: str | None = None
    matched: tuple[OccurrenceResult, ...] = ()
    missing: tuple[OccurrenceResult, ...] = ()
    optional: tuple[OccurrenceResult, ...] = ()
    unexpected: tuple[OccurrenceResult, ...] = ()
    forbidden: tuple[OccurrenceResult, ...] = ()
    repeated: tuple[str, ...] = ()
    ordering_violations: tuple[tuple[str, str], ...] = ()
    necessity: Literal[
        "correct_tool_needed", "correct_no_tool", "unnecessary_tool_use", "missing_tool_use",
    ] | None = None
    actual_count: int = 0
    trajectory_satisfied: bool | None = None


class ToolEvaluation(DatasetModel):
    step: int
    phase: Literal["message", "approval"] | None = None
    selected_alternative: str
    channels: tuple[ToolChannelResult, ...]


class EvaluatorResult(DatasetModel):
    name: str
    status: Status
    expected: JsonValue = None
    observed: JsonValue = None
    reason: str | None = None
    critical: bool = False
    required: bool = True
    tool_evaluation: ToolEvaluation | None = None


class EvaluationCaseResult(DatasetModel):
    case_id: str
    category: Category
    split: Split
    repetition: int
    dataset_version: str
    mode: Mode
    status: Status
    observation: ExecutionObservation
    checks: tuple[EvaluatorResult, ...]
    search_evaluations: tuple[SearchEvaluation, ...] = ()
    semantic_evaluations: tuple[JudgeResult, ...] = ()
    workflow_evaluation: WorkflowResult | None = None


class EvaluationRunResult(DatasetModel):
    run_id: str
    timestamp: datetime
    dataset_version: str
    dataset_fingerprint: str
    harness_fingerprint: str
    git_commit: str | None
    git_dirty: bool | None
    mode: Mode
    model_settings: dict[str, JsonValue]
    split: Split
    selected_scenarios: int
    repetitions: int
    search_cutoffs_override: tuple[int, ...] | None = None
    judge_settings: JudgeConfig = JudgeConfig()
    cases: tuple[EvaluationCaseResult, ...]
    metrics: dict[str, JsonValue]
    experiment: ExperimentMetadata | None = None
