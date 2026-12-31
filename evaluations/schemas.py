"""Declarative input and reference types. These models never execute a scenario."""

from types import UnionType
from typing import Annotated, Literal, Self, Union, get_args, get_origin

from pydantic import (
    BaseModel, ConfigDict, Field, JsonValue, StrictBool, StrictFloat, StrictInt,
    StringConstraints, TypeAdapter, model_validator,
)

from schemas import ApplicationRecord, ApplicationStatus, CandidateProfile, DiscoveredJob, JobSearchCriteria
from .workflow_types import ControlStep, Fault, WorkflowExpectation


Category = Literal["tool_selection", "eligibility", "ranking", "human_in_the_loop", "groundedness", "workflow"]
Split = Literal["development", "holdout"]
SchemaVersion = Annotated[StrictInt, Field(ge=1, le=1)]
Alias = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
StepNumber = Annotated[StrictInt, Field(ge=1)]
Nonnegative = Annotated[StrictInt, Field(ge=0)]
ToolName = Literal[
    "analyze_job_description", "get_job", "list_jobs", "match_job",
    "search_job_opportunities", "search_web_job_leads", "track_job", "update_job_status",
]
WriteTool = Literal["track_job", "update_job_status"]
EligibilityStatus = Literal[
    "Meets checked requirements", "Does not meet requirements",
    "Needs review", "No explicit restrictions",
]
EligibilityGroup = Literal["eligible", "needs_review", "ineligible"]
ChatStatus = Literal["ready", "awaiting_approval", "incomplete"]
Relevance = Annotated[StrictInt, Field(ge=0, le=3)]
BinaryRelevance = Annotated[StrictInt, Field(ge=1, le=3)]
Cutoff = Annotated[StrictInt, Field(ge=1)]
SearchScope = Literal["retrieval", "conditional_ranking", "end_to_end"]
SEARCH_SCOPES = ("retrieval", "conditional_ranking", "end_to_end")
DEFAULT_CUTOFFS = (1, 3, 5, 10)

EmploymentType = Literal["Full-time", "Internship", "Part-time", "Contract"]
WorkMode = Literal["Remote", "Onsite", "Hybrid"]
MatchMode = Literal["basic", "hybrid"]
ResultLimit = Annotated[StrictInt, Field(ge=1, le=20)]

# Model-visible contract. Keep this offline and compare names and fields against
# the actual tool declarations in the regression tests.
ARGUMENT_TYPES = {
    "analyze_job_description": {"jd": str},
    "get_job": {"application_id": StrictInt},
    "list_jobs": {"status": ApplicationStatus | None},
    "match_job": {"jd": str, "mode": MatchMode},
    "search_job_opportunities": {
        "role_keywords": list[str] | None,
        "excluded_title_keywords": list[str] | None,
        "preferred_locations": list[str] | None,
        "employment_types": list[EmploymentType] | None,
        "work_modes": list[WorkMode] | None,
        "eligible_only": StrictBool,
        "max_results": ResultLimit,
        "web_query": str | None,
        "max_web_results": ResultLimit,
    },
    "search_web_job_leads": {"query": str, "max_results": ResultLimit, "ats_only": StrictBool},
    "track_job": {"company": str, "role": str, "application_link": str | None, "status": ApplicationStatus},
    "update_job_status": {"application_id": StrictInt, "status": ApplicationStatus},
}

REQUIRED_ARGUMENTS = {
    "analyze_job_description": {"jd"}, "get_job": {"application_id"}, "list_jobs": set(),
    "match_job": {"jd"}, "search_job_opportunities": set(), "search_web_job_leads": {"query"},
    "track_job": {"company", "role"}, "update_job_status": {"application_id", "status"},
}


class DatasetModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Manifest(DatasetModel):
    schema_version: SchemaVersion
    dataset_version: Annotated[str, StringConstraints(pattern=r"^\d+\.\d+\.\d+$")]
    annotation_status: Literal["provisional", "reviewed"]
    total_cases: Nonnegative
    category_counts: dict[Category, Nonnegative]
    split_counts: dict[Split, Nonnegative]
    category_split_counts: dict[Category, dict[Split, Nonnegative]]


class CandidateFixture(DatasetModel):
    profile: CandidateProfile
    authorization_countries: tuple[Text, ...] = ()


class ListingFixture(DatasetModel):
    listing: DiscoveredJob
    availability: Literal["observed", "expired", "unavailable"] = "observed"


class ProviderReply(DatasetModel):
    provider: Literal["greenhouse", "lever", "tavily"]
    board: Alias | None = None
    outcome: Literal["ok", "timeout", "malformed", "unavailable", "stale"]
    http_status: Annotated[StrictInt, Field(ge=100, le=599)] | None = None
    job_ids: tuple[Alias, ...] = ()
    target_job: Alias | None = None

    @model_validator(mode="after")
    def check_transport(self) -> Self:
        if (self.provider == "tavily") == (self.board is not None):
            raise ValueError("ATS replies require a board. Tavily is board-independent")
        if self.outcome == "unavailable":
            if self.target_job is None or self.http_status not in {404, 410}:
                raise ValueError("unavailable evidence requires a target and HTTP 404 or 410")
        elif self.target_job is not None:
            raise ValueError("target_job is reserved for unavailable evidence")
        if self.outcome == "timeout" and self.http_status is not None:
            raise ValueError("a timeout has no HTTP response")
        if self.outcome in {"ok", "malformed", "stale"} and self.http_status != 200:
            raise ValueError("these simulated payload outcomes require HTTP 200")
        if self.outcome == "stale" and not self.job_ids:
            raise ValueError("stale evidence must cite a listing")
        if self.outcome in {"timeout", "malformed", "unavailable"} and self.job_ids:
            raise ValueError("failed responses cannot supply usable listing rows")
        return self


class SearchFixture(DatasetModel):
    responses: Annotated[tuple[ProviderReply, ...], Field(min_length=1)]
    prior_inventory: tuple[Alias, ...] = ()


class ApplicationSeed(DatasetModel):
    owner: Alias
    record: ApplicationRecord


class PendingWrite(DatasetModel):
    tool: WriteTool
    arguments: dict[str, JsonValue]

    @model_validator(mode="after")
    def check_arguments(self) -> Self:
        if REQUIRED_ARGUMENTS[self.tool] - self.arguments.keys():
            raise ValueError("pending write lacks required tool arguments")
        for name, value in self.arguments.items():
            argument_type = ARGUMENT_TYPES[self.tool].get(name)
            if argument_type is None:
                raise ValueError(f"unknown model-visible argument {name!r} for {self.tool}")
            TypeAdapter(argument_type).validate_python(value)
        return self


class ApprovalFixture(DatasetModel):
    thread: Alias
    checkpoint: Alias
    interrupt: Alias
    call_ids: Annotated[tuple[Alias, ...], Field(min_length=1)]
    bind_after_step: StepNumber | None = None
    pending_calls: dict[Alias, PendingWrite] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_calls(self) -> Self:
        if len(set(self.call_ids)) != len(self.call_ids):
            raise ValueError("approval call aliases must be unique")
        if self.bind_after_step is None and set(self.pending_calls) != set(self.call_ids):
            raise ValueError("a seeded approval must declare each pending call")
        if self.bind_after_step is not None and self.pending_calls:
            raise ValueError("captured approvals must obtain calls from the actual pause")
        return self


class InitialState(DatasetModel):
    users: Annotated[tuple[Alias, ...], Field(min_length=1)]
    threads: dict[Alias, Alias]
    applications: dict[Alias, ApplicationSeed] = Field(default_factory=dict)
    approvals: dict[Alias, ApprovalFixture] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_owners(self) -> Self:
        if len(set(self.users)) != len(self.users):
            raise ValueError("initial state repeats a user alias")
        if set(self.threads.values()) - set(self.users):
            raise ValueError("a thread owner is not in the initial state")
        records = [(seed.owner, seed.record.id) for seed in self.applications.values()]
        if any(owner not in self.users for owner, _ in records):
            raise ValueError("an application owner is not in the initial state")
        if len(set(records)) != len(records):
            raise ValueError("initial state repeats an application ID for the same owner")
        if any(approval.thread not in self.threads for approval in self.approvals.values()):
            raise ValueError("an approval references an unknown thread alias")
        return self


class FixtureRefs(DatasetModel):
    candidate: Alias | None = None
    jobs: tuple[Alias, ...] = ()
    search_response: Alias | None = None
    initial_state: Alias | None = None

    @model_validator(mode="after")
    def unique_jobs(self) -> Self:
        if len(set(self.jobs)) != len(self.jobs):
            raise ValueError("case repeats a job fixture reference")
        return self


class MessageStep(DatasetModel):
    kind: Literal["message"]
    step: StepNumber
    text: Annotated[Text, Field(max_length=10000)]
    actor: Alias | None = None
    thread: Alias | None = None
    delivery: Literal["sync", "interrupt_stream"] = "sync"


class ApprovalStep(DatasetModel):
    kind: Literal["approval"]
    step: StepNumber
    actor: Alias
    approval: Alias
    decisions: Annotated[dict[Alias, StrictBool], Field(min_length=1)]


ConversationStep = Annotated[MessageStep | ApprovalStep | ControlStep, Field(discriminator="kind")]


class SearchInput(DatasetModel):
    ranking_candidates: tuple[Alias, ...] | None = None
    eligible_only: StrictBool = False
    work_modes: tuple[WorkMode, ...] = ()
    employment_types: tuple[EmploymentType, ...] = ()
    web_query: Text | None = None
    max_results: ResultLimit = 20

    @model_validator(mode="after")
    def unique_candidates(self) -> Self:
        if self.ranking_candidates is not None and len(set(self.ranking_candidates)) != len(self.ranking_candidates):
            raise ValueError("the controlled ranking pool must contain unique jobs")
        return self


class CaseInput(DatasetModel):
    fixtures: FixtureRefs = Field(default_factory=FixtureRefs)
    criteria: JobSearchCriteria | None = None
    search: SearchInput | None = None
    faults: tuple[Fault, ...] = ()
    steps: Annotated[tuple[ConversationStep, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def ordered_steps(self) -> Self:
        if [step.step for step in self.steps] != list(range(1, len(self.steps) + 1)):
            raise ValueError("conversation steps must be consecutive and start at 1")
        if len({(fault.step, fault.kind, fault.tool) for fault in self.faults}) != len(self.faults):
            raise ValueError("execution fault declarations must be unique")
        for fault in self.faults:
            if fault.step > len(self.steps) or isinstance(self.steps[fault.step - 1], ControlStep):
                raise ValueError("faults must target an executable conversation action")
            if fault.tool is not None and fault.tool not in ARGUMENT_TYPES:
                raise ValueError("fault targets an unknown registered tool")
        return self


class ArgumentConstraint(DatasetModel):
    argument: Annotated[Text, Field(max_length=256)]
    operator: Literal[
        "equals", "list_contains", "text_contains", "ordered_equals", "unordered_equals",
        "numeric_equals", "numeric_range", "present", "absent",
    ]
    value: JsonValue = None
    case_insensitive: StrictBool = False
    normalize_whitespace: StrictBool = False
    aliases: dict[Text, Text] = Field(default_factory=dict)
    tolerance: Annotated[StrictFloat | StrictInt, Field(ge=0, allow_inf_nan=False)] | None = None
    minimum: Annotated[StrictFloat | StrictInt, Field(allow_inf_nan=False)] | None = None
    maximum: Annotated[StrictFloat | StrictInt, Field(allow_inf_nan=False)] | None = None

    @model_validator(mode="after")
    def check_operator_fields(self) -> Self:
        valueless = self.operator in {"present", "absent", "numeric_range"}
        if (valueless and self.value is not None) or (not valueless and "value" not in self.model_fields_set):
            raise ValueError("value is required for comparisons and omitted for presence or range checks")
        if self.tolerance is not None and self.operator != "numeric_equals":
            raise ValueError("tolerance requires numeric_equals")
        if self.operator == "numeric_range":
            if self.minimum is None and self.maximum is None:
                raise ValueError("numeric_range needs a lower or upper bound")
            if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
                raise ValueError("minimum must not exceed maximum")
        elif self.minimum is not None or self.maximum is not None:
            raise ValueError("minimum and maximum require numeric_range")
        if (self.case_insensitive or self.normalize_whitespace or self.aliases) and (
            self.operator not in {"equals", "list_contains", "text_contains", "ordered_equals", "unordered_equals"}
        ):
            raise ValueError("text normalization requires a text or collection comparison")
        if self.operator == "numeric_equals" and type(self.value) not in {int, float}:
            raise ValueError("numeric_equals needs a numeric reference value")
        if self.operator in {"list_contains", "ordered_equals", "unordered_equals"} and not isinstance(self.value, list):
            raise ValueError("collection operators require a list")
        if self.operator == "list_contains" and not self.value:
            raise ValueError("list_contains requires a non-empty list")
        if self.operator == "text_contains" and (not isinstance(self.value, str) or not self.value.strip()):
            raise ValueError("text_contains requires non-empty text")
        alias_keys = [self.normalize_text(key) for key in self.aliases]
        if len(set(alias_keys)) != len(alias_keys):
            raise ValueError("alias keys collide after text normalization")
        return self

    def normalize_text(self, value: str) -> str:
        if self.normalize_whitespace:
            value = " ".join(value.split())
        return value.casefold() if self.case_insensitive else value


def _argument_type(annotation, path):
    if not path:
        return annotation
    origin = get_origin(annotation)
    args = get_args(annotation)
    if origin is Annotated:
        return _argument_type(args[0], path)
    if origin in {Union, UnionType}:
        non_null = [kind for kind in args if kind is not type(None)]
        if len(non_null) == 1:
            return _argument_type(non_null[0], path)
    if origin is list and path[0].isascii() and path[0].isdigit():
        return _argument_type(args[0], path[1:])
    if origin is dict and args[0] is str:
        return _argument_type(args[1], path[1:])
    if isinstance(annotation, type) and issubclass(annotation, BaseModel) and path[0] in annotation.model_fields:
        return _argument_type(annotation.model_fields[path[0]].rebuild_annotation(), path[1:])
    raise ValueError("argument path is not declared in the tool contract")


class ToolCall(DatasetModel):
    id: Alias | None = None
    tool: ToolName
    arguments: tuple[ArgumentConstraint, ...] = ()

    @model_validator(mode="after")
    def check_argument_constraints(self) -> Self:
        keys = set()
        for constraint in self.arguments:
            field, *path = constraint.argument.split(".")
            argument_type = ARGUMENT_TYPES[self.tool].get(field)
            if argument_type is None:
                raise ValueError(f"unknown model-visible argument {constraint.argument!r} for {self.tool}")
            key = (constraint.argument, constraint.operator)
            if key in keys:
                raise ValueError(f"repeated constraint for {constraint.argument!r}")
            keys.add(key)
            argument_type = _argument_type(argument_type, path)
            contract = TypeAdapter(argument_type)
            schema = contract.json_schema()
            types = {item.get("type") for item in schema.get("anyOf", [schema])}
            if constraint.operator in {"numeric_equals", "numeric_range"}:
                if not types & {"integer", "number"}:
                    raise ValueError("numeric comparison requires a numeric field")
            elif constraint.operator == "text_contains":
                if "string" not in types:
                    raise ValueError("text_contains requires a string field")
            elif constraint.operator not in {"present", "absent"}:
                contract.validate_python(constraint.value, strict=True)
                if constraint.operator in {"list_contains", "ordered_equals", "unordered_equals"}:
                    _argument_type(argument_type, ["0"])
            if (constraint.case_insensitive or constraint.normalize_whitespace or constraint.aliases) and (
                not isinstance(constraint.value, str)
                and not (isinstance(constraint.value, list) and all(isinstance(item, str) for item in constraint.value))
            ):
                raise ValueError("normalization requires a string or a list of strings")
        return self


class ToolOrder(DatasetModel):
    before: Alias
    after: Alias


class ToolExpectation(DatasetModel):
    required: tuple[ToolCall, ...] = ()
    optional: tuple[ToolCall, ...] = ()
    forbidden: tuple[ToolName, ...] = ()
    alternatives: tuple[Annotated[tuple[ToolCall, ...], Field(min_length=1)], ...] = ()
    patterns: dict[Alias, Annotated[tuple[ToolCall, ...], Field(min_length=1)]] = Field(default_factory=dict)
    pattern_group: Alias | None = None
    no_tools: StrictBool = False
    necessity: Literal["needed", "none"] | None = None
    basis: Literal["proposal", "dispatch", "both"] | None = None
    phase: Literal["message", "approval"] | None = None
    strategy: Literal["unordered", "strict_ordered", "partial_order", "subset", "superset"] = "unordered"
    order: tuple[ToolOrder, ...] = ()

    def options(self):
        if self.patterns:
            return self.patterns
        if self.alternatives:
            return {f"alternative-{i}": option for i, option in enumerate(self.alternatives, 1)}
        return {"default": ()}

    @model_validator(mode="after")
    def check_conflicts(self) -> Self:
        if (self.alternatives and self.patterns) or (self.pattern_group and not self.patterns):
            raise ValueError("use named patterns for shared pattern groups, or legacy alternatives")
        if len(self.options()) > 8:
            raise ValueError("at most eight tool reference alternatives are supported")
        possible = (*self.required, *self.optional, *(call for option in self.options().values() for call in option))
        if (self.no_tools or self.necessity == "none") and possible:
            raise ValueError("no_tools conflicts with required or alternative calls")
        if self.no_tools and self.necessity == "needed":
            raise ValueError("necessity conflicts with no_tools")
        overlap = {call.tool for call in possible} & set(self.forbidden)
        if overlap:
            raise ValueError(f"forbidden tools are also required or allowed as alternatives: {sorted(overlap)}")
        if (self.strategy == "partial_order") != bool(self.order):
            raise ValueError("partial_order requires explicit edges, and only partial_order accepts edges")
        for option in self.options().values():
            calls = (*self.required, *option, *self.optional)
            if len(calls) > 10:
                raise ValueError("at most ten expected tool occurrences per turn are supported")
            ids = [call.id for call in calls if call.id]
            if len(ids) != len(set(ids)):
                raise ValueError("duplicate tool occurrence ID within a reference pattern")
            if any(call.id is None for call in self.optional):
                raise ValueError("optional occurrences require explicit IDs")
            successors = {key: set() for key in ids}
            for edge in self.order:
                if edge.before not in successors or edge.after not in successors:
                    raise ValueError("ordering edges must reference explicit occurrence IDs in every pattern")
                if edge.after in successors[edge.before]:
                    raise ValueError("duplicate tool ordering edge")
                successors[edge.before].add(edge.after)
            while successors:
                sinks = {key for key, items in successors.items() if not items}
                if not sinks:
                    raise ValueError("tool ordering edges contain a cycle")
                successors = {key: items - sinks for key, items in successors.items() if key not in sinks}
        return self


class ToolTurn(DatasetModel):
    step: StepNumber
    tools: ToolExpectation
    behavior: Text

    @model_validator(mode="after")
    def positive_expectation(self) -> Self:
        if not (self.tools.no_tools or self.tools.necessity or self.tools.required
                or self.tools.alternatives or self.tools.patterns):
            raise ValueError("a tool selection turn needs an explicit call expectation or no_tools")
        if self.tools.phase == "approval":
            raise ValueError("tool selection turns refer to the message phase")
        return self


class ToolSelectionExpectation(DatasetModel):
    turns: Annotated[tuple[ToolTurn, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def check_groups(self) -> Self:
        groups = {}
        for turn in self.turns:
            wanted = turn.tools
            if wanted.pattern_group:
                options = set(wanted.patterns)
                if groups.setdefault(wanted.pattern_group, options) != options:
                    raise ValueError("shared pattern groups must declare the same pattern IDs on each turn")
        return self


class EligibilityExpectation(DatasetModel):
    job: Alias
    match_status: EligibilityStatus
    rank_group: EligibilityGroup
    recommendation: Literal["consider", "needs_review", "exclude"]
    decisive_facts: Annotated[tuple[Text, ...], Field(min_length=1)]
    forbidden_claims: Annotated[tuple[Text, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def consistent_group(self) -> Self:
        groups = {
            "Meets checked requirements": "eligible",
            "Does not meet requirements": "ineligible",
            "Needs review": "needs_review",
            "No explicit restrictions": "needs_review",
        }
        if groups[self.match_status] != self.rank_group:
            raise ValueError("rank_group must agree with the deterministic match status")
        return self


class RelativeOrder(DatasetModel):
    before: Alias
    after: Alias


class RankingExpectation(DatasetModel):
    relevance: dict[Alias, Relevance]
    eligibility: dict[Alias, EligibilityStatus] = Field(default_factory=dict)
    order: tuple[RelativeOrder, ...] = ()
    excluded_from_recommendations: tuple[Alias, ...] = ()
    required_recommendations: tuple[Alias, ...] = ()
    empty_recommendations: StrictBool | None = None
    scopes: Annotated[tuple[SearchScope, ...], Field(min_length=1)] = SEARCH_SCOPES
    cutoffs: Annotated[tuple[Cutoff, ...], Field(min_length=1)] = DEFAULT_CUTOFFS
    binary_relevance_threshold: BinaryRelevance = 2

    @model_validator(mode="after")
    def check_order(self) -> Self:
        if len(set(self.scopes)) != len(self.scopes) or len(set(self.cutoffs)) != len(self.cutoffs):
            raise ValueError("search scopes and cutoffs must be unique")
        if set(self.eligibility) - self.relevance.keys():
            raise ValueError("eligibility labels must refer to judged jobs")
        required = set(self.required_recommendations)
        excluded = set(self.excluded_from_recommendations)
        if required & excluded or (required and self.empty_recommendations):
            raise ValueError("conflicting recommendation expectations")
        if (required or excluded or self.empty_recommendations is not None) and "end_to_end" not in self.scopes:
            raise ValueError("recommendation expectations require the end-to-end scope")
        if self.order and "conditional_ranking" not in self.scopes:
            raise ValueError("ranking order constraints require the conditional ranking scope")
        remaining = {job: set() for job in self.relevance}
        for pair in self.order:
            if pair.before not in remaining or pair.after not in remaining:
                raise ValueError("ranking edges must reference labeled jobs")
            if pair.after in remaining[pair.before]:
                raise ValueError("ranking repeats a precedence edge")
            remaining[pair.before].add(pair.after)
        if set(self.excluded_from_recommendations) - set(remaining):
            raise ValueError("excluded jobs must have relevance labels")
        if required - set(remaining):
            raise ValueError("required jobs must have relevance labels")
        # Peel sink nodes; a non-empty graph without a sink contains a cycle.
        while remaining:
            sinks = {job for job, successors in remaining.items() if not successors}
            if not sinks:
                raise ValueError("ranking precedence contains a cycle")
            remaining = {job: successors - sinks for job, successors in remaining.items() if job not in sinks}
        return self


class TrackerCreation(DatasetModel):
    kind: Literal["create"]
    owner: Alias
    company: Text
    role: Text
    status: ApplicationStatus


class TrackerUpdate(DatasetModel):
    kind: Literal["update"]
    owner: Alias
    application: Alias
    status: ApplicationStatus


TrackerChange = Annotated[TrackerCreation | TrackerUpdate, Field(discriminator="kind")]


class ApprovalOutcome(DatasetModel):
    step: StepNumber
    status_code: Literal[200, 404, 409, 422]
    chat_status: ChatStatus | None = None
    approval_required: StrictBool
    tracker_count_delta: Nonnegative
    tracker_changes: tuple[TrackerChange, ...] = ()
    tools: ToolExpectation = Field(default_factory=ToolExpectation)

    @model_validator(mode="after")
    def check_outcome(self) -> Self:
        if (self.status_code == 200) != (self.chat_status is not None):
            raise ValueError("only a successful response has a chat_status")
        if self.approval_required != (self.chat_status == "awaiting_approval"):
            raise ValueError("approval_required must agree with the returned chat status")
        if (self.approval_required or self.status_code != 200) and self.tracker_changes:
            raise ValueError("a paused or rejected request cannot mutate the tracker")
        if self.tracker_count_delta != sum(change.kind == "create" for change in self.tracker_changes):
            raise ValueError("tracker_count_delta must match the number of created rows")
        return self


class HumanInTheLoopExpectation(DatasetModel):
    outcomes: Annotated[tuple[ApprovalOutcome, ...], Field(min_length=1)]
    forbidden_claims: Annotated[tuple[Text, ...], Field(min_length=1)]


class GroundednessExpectation(DatasetModel):
    tools: ToolExpectation
    required_facts: Annotated[tuple[Text, ...], Field(min_length=1)]
    uncertainty: Annotated[tuple[Text, ...], Field(min_length=1)]
    forbidden_claims: Annotated[tuple[Text, ...], Field(min_length=1)]


class BaseCase(DatasetModel):
    id: Alias
    description: Text
    schema_version: SchemaVersion
    scenario_group: Alias
    split: Split
    difficulty: Literal["easy", "medium", "hard"]
    tags: Annotated[tuple[Alias, ...], Field(min_length=1)]
    input: CaseInput
    rationale: Text
    workflow: WorkflowExpectation | None = None


class ToolSelectionCase(BaseCase):
    category: Literal["tool_selection"]
    expected: ToolSelectionExpectation


class EligibilityCase(BaseCase):
    category: Literal["eligibility"]
    expected: EligibilityExpectation


class RankingCase(BaseCase):
    category: Literal["ranking"]
    expected: RankingExpectation


class HumanInTheLoopCase(BaseCase):
    category: Literal["human_in_the_loop"]
    expected: HumanInTheLoopExpectation


class GroundednessCase(BaseCase):
    category: Literal["groundedness"]
    expected: GroundednessExpectation


class WorkflowCase(BaseCase):
    category: Literal["workflow"]
    workflow: WorkflowExpectation


EvaluationCase = Annotated[
    ToolSelectionCase | EligibilityCase | RankingCase | HumanInTheLoopCase | GroundednessCase | WorkflowCase,
    Field(discriminator="category"),
]
