"""Typed contract between the evidence collector, judge, and reporting code."""

from typing import Annotated, Literal, Self

from pydantic import Field, JsonValue, StrictInt, StringConstraints, model_validator

from ..schemas import DatasetModel


Mode = Literal["disabled", "scripted", "live"]
Grounding = Literal["supported", "contradicted", "insufficient_evidence", "not_assessable"]
Correctness = Literal["correct", "contradicted", "unverified", "not_assessable"]
Category = Literal[
    "compensation", "deadline", "employment", "location", "experience", "degree",
    "skills", "availability", "tracker_action", "approval", "other",
]
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,95}$")]
ModelName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$")]
Explanation = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
Excerpt = Annotated[str, StringConstraints(min_length=1, max_length=2000)]
Score = Annotated[StrictInt, Field(ge=1, le=5)]


class JudgeConfig(DatasetModel):
    mode: Mode = "disabled"
    model: ModelName = "gemini-3.1-flash-lite"
    temperature: Annotated[float, Field(ge=0, le=2, allow_inf_nan=False)] = 0
    timeout_seconds: Annotated[float, Field(gt=0, le=180, allow_inf_nan=False)] = 30
    retries: Annotated[StrictInt, Field(ge=0, le=3)] = 1
    max_input_bytes: Annotated[StrictInt, Field(ge=1024, le=262144)] = 49152
    rubric_version: Literal["v1"] = "v1"
    prompt_version: Literal["v1"] = "v1"

    @model_validator(mode="after")
    def model_is_not_credential(self) -> Self:
        if self.model.startswith("AIza"):
            raise ValueError("the judge model must be a model identifier")
        return self


class ContextMessage(DatasetModel):
    role: Literal["user", "assistant", "tool"]
    source: str
    content: JsonValue


class Evidence(DatasetModel):
    id: Identifier
    kind: Literal["user_statement", "listing", "tool_result", "provider_receipt", "persistent_state", "workflow_receipt"]
    provenance: Explanation
    content: JsonValue


class ReferenceFact(DatasetModel):
    id: Identifier
    kind: Literal["fact", "required", "constraint"]
    text: Explanation
    provenance: Explanation


class PersistedWrite(DatasetModel):
    action: str
    application_id: int
    company: str
    role: str
    status: str


class PersistentState(DatasetModel):
    evidence_id: Identifier
    writes: tuple[PersistedWrite, ...] | None
    approval_pending: bool | None


class ClaimTarget(DatasetModel):
    id: Identifier
    excerpt: Excerpt
    statement: Explanation
    category: Category


class EvidenceBundle(DatasetModel):
    case_id: Identifier
    step: Annotated[StrictInt, Field(ge=1)] = 1
    user_request: str
    response: str
    context: tuple[ContextMessage, ...] = ()
    observed: tuple[Evidence, ...] = ()
    execution: tuple[Evidence, ...] = ()
    reference: tuple[ReferenceFact, ...] = ()
    coverage: Literal["complete", "partial", "unavailable"]
    evidence_gaps: tuple[Explanation, ...] = ()
    persistent_state: PersistentState | None = None
    claim_targets: tuple[ClaimTarget, ...] = ()

    @model_validator(mode="after")
    def check_ids(self) -> Self:
        ids = [item.id for item in (*self.observed, *self.execution, *self.reference)]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate evidence ID")
        if self.persistent_state and not any(
            item.id == self.persistent_state.evidence_id and item.kind == "persistent_state"
            for item in self.execution
        ):
            raise ValueError("persisted state requires a linked execution evidence record")
        if len({item.id for item in self.claim_targets}) != len(self.claim_targets):
            raise ValueError("duplicate claim target ID")
        if any(not item.excerpt.strip() or item.excerpt not in self.response for item in self.claim_targets):
            raise ValueError("claim targets must quote the response")
        return self


class StateAssertion(DatasetModel):
    kind: Literal["write_committed", "no_write", "approval_pending", "approval_not_pending"]
    action: Literal["track_job", "update_job_status"] | None = None
    application_id: StrictInt | None = None
    company: Explanation | None = None
    role: Explanation | None = None
    status: Explanation | None = None


class Claim(DatasetModel):
    excerpt: Excerpt
    statement: Explanation
    category: Category
    grounding: Grounding
    evidence_ids: tuple[Identifier, ...]
    correctness: Correctness
    correctness_ids: tuple[Identifier, ...]
    explanation: Explanation
    target_id: Identifier | None = None
    state_assertion: StateAssertion | None = None


class NonFactual(DatasetModel):
    excerpt: Excerpt
    kind: Literal["opinion", "recommendation", "non_factual"]


class Rating(DatasetModel):
    score: Score | None
    explanation: Explanation


class Ratings(DatasetModel):
    relevance: Rating
    completeness: Rating
    uncertainty_handling: Rating
    helpfulness: Rating


DIMENSIONS = tuple(Ratings.model_fields)


class Judgment(DatasetModel):
    claims: Annotated[tuple[Claim, ...], Field(max_length=60)]
    non_factual: Annotated[tuple[NonFactual, ...], Field(max_length=60)]
    ratings: Ratings
    missing_expected_facts: tuple[Identifier, ...]


class StateFinding(DatasetModel):
    claim_index: int
    status: Literal["verified", "contradicted", "not_assessed"]
    evidence_id: Identifier | None = None
    judge_correctness: Correctness


class TokenUsage(DatasetModel):
    input_tokens: Annotated[StrictInt, Field(ge=0)] | None = None
    output_tokens: Annotated[StrictInt, Field(ge=0)] | None = None
    total_tokens: Annotated[StrictInt, Field(ge=0)] | None = None
    attempts_reported: Annotated[StrictInt, Field(ge=0)] = 0


class JudgeResult(DatasetModel):
    case_id: Identifier
    step: int | None = None
    mode: Mode
    model: str | None = None
    prompt_version: str
    rubric_version: str
    status: Literal["assessed", "not_assessed", "not_applicable", "error"]
    source: Literal["scripted", "live", "empty_response"] | None = None
    judgment: Judgment | None = None
    state_findings: tuple[StateFinding, ...] = ()
    evidence_ids: tuple[Identifier, ...] = ()
    reference_ids: tuple[Identifier, ...] = ()
    evidence_coverage: Literal["complete", "partial", "unavailable"] | None = None
    evidence_gaps: tuple[Explanation, ...] = ()
    evidence_validation_errors: tuple[str, ...] = ()
    reason: str | None = None
    error_code: str | None = None
    attempts: int = 0
    duration_seconds: float = 0
    usage: TokenUsage | None = None

    @model_validator(mode="after")
    def consistent_result(self) -> Self:
        if self.status == "assessed" and (self.judgment is None or self.source is None):
            raise ValueError("assessed results require a judgment and its source")
        if self.status != "assessed" and (self.judgment is not None or self.source is not None):
            raise ValueError("only assessed results may supply a judgment and its source")
        return self
