"""Local JSON validation and read-only access to the benchmark."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, get_args
from urllib.parse import urlsplit

from pydantic import TypeAdapter, ValidationError

from .schemas import (
    Alias, ApprovalStep, CandidateFixture, CaseInput, Category, EligibilityCase,
    EvaluationCase, GroundednessCase, HumanInTheLoopCase, InitialState, ListingFixture, Manifest,
    MessageStep, RankingCase, SearchFixture, Split, ToolSelectionCase,
)
from .schemas import WorkflowCase
from .workflow_types import ControlStep


PACKAGE_ROOT = Path(__file__).resolve().parent
CATEGORIES = get_args(Category)
SPLITS = get_args(Split)
_UNREADABLE = object()


@dataclass(frozen=True)
class DatasetSummary:
    total_cases: int
    category_counts: dict[str, int]
    split_counts: dict[str, int]
    category_split_counts: dict[str, dict[str, int]]


class DatasetValidationError(ValueError):
    def __init__(self, errors: list[str], summary: DatasetSummary):
        self.errors = tuple(errors)
        self.summary = summary
        super().__init__("\n".join(errors))


@dataclass(frozen=True)
class FixtureCatalog:
    candidate_profiles: dict[str, CandidateFixture]
    job_listings: dict[str, ListingFixture]
    search_responses: dict[str, SearchFixture]
    initial_states: dict[str, InitialState]


@dataclass(frozen=True)
class ResolvedInput:
    """Scenario inputs only. Annotation data is accessed separately via get_case."""

    input: CaseInput
    candidate: CandidateFixture | None
    jobs: dict[str, ListingFixture]
    search_response: SearchFixture | None
    initial_state: InitialState | None


@dataclass(frozen=True)
class Dataset:
    manifest: Manifest
    fixtures: FixtureCatalog
    _cases: tuple[EvaluationCase, ...]

    def select_cases(
        self, *, category: Category | None = None,
        split: Split | Literal["all"] = "development",
    ) -> tuple[EvaluationCase, ...]:
        """Select cases in stable ID order. Holdout access is always explicit."""
        if category is not None and category not in CATEGORIES:
            raise ValueError(f"unknown category: {category}")
        if split != "all" and split not in SPLITS:
            raise ValueError(f"unknown split: {split}")
        return tuple(
            case for case in self._cases
            if (category is None or case.category == category)
            and (split == "all" or case.split == split)
        )

    def get_case(self, case_id: str) -> EvaluationCase:
        for case in self._cases:
            if case.id == case_id:
                return case
        raise KeyError(case_id)

    def load_input(self, case_id: str) -> ResolvedInput:
        scenario = self.get_case(case_id).input
        refs = scenario.fixtures
        search = self.fixtures.search_responses.get(refs.search_response)
        job_ids = set(refs.jobs)
        if search is not None:
            job_ids.update(_search_job_ids(search))
        return ResolvedInput(
            input=scenario.model_copy(deep=True),
            candidate=_copy(self.fixtures.candidate_profiles.get(refs.candidate)),
            jobs={job: self.fixtures.job_listings[job].model_copy(deep=True) for job in sorted(job_ids)},
            search_response=_copy(search),
            initial_state=_copy(self.fixtures.initial_states.get(refs.initial_state)),
        )

    def summary(self) -> DatasetSummary:
        return _summarize(self._cases)


def _copy(fixture):
    return fixture.model_copy(deep=True) if fixture is not None else None


def _summarize(cases) -> DatasetSummary:
    cells = {category: dict.fromkeys(SPLITS, 0) for category in CATEGORIES}
    for case in cases:
        cells[case.category][case.split] += 1
    return DatasetSummary(
        total_cases=len(cases),
        category_counts={category: sum(counts.values()) for category, counts in cells.items()},
        split_counts={split: sum(counts[split] for counts in cells.values()) for split in SPLITS},
        category_split_counts=cells,
    )


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError(f"{value} is not a JSON value")


def _read_json(root: Path, relative: str, errors: list[str]):
    try:
        path = (root / relative).resolve()
        if not path.is_relative_to(root):
            raise ValueError("file resolves outside the evaluation root")
        return json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_invalid_constant,
        )
    except (OSError, ValueError, RuntimeError) as error:
        errors.append(f"{relative}: {error}")
        return _UNREADABLE


def _validate(value, model, location: str, errors: list[str]):
    try:
        return TypeAdapter(model).validate_python(value)
    except ValidationError as error:
        for issue in error.errors(include_url=False, include_input=False):
            field = ".".join(map(str, issue["loc"]))
            errors.append(f"{location}{'.' + field if field else ''}: {issue['msg']}")
        return None


def _load_fixtures(root: Path, errors: list[str]) -> FixtureCatalog:
    collections = {}
    for name, model in (
        ("candidate_profiles", CandidateFixture), ("job_listings", ListingFixture),
        ("search_responses", SearchFixture), ("initial_states", InitialState),
    ):
        path = f"fixtures/{name}.json"
        data = _read_json(root, path, errors)
        if data is not _UNREADABLE:
            collections[name] = _validate(data, dict[Alias, model], path, errors) or {}
        else:
            collections[name] = {}
    return FixtureCatalog(**collections)


def _search_job_ids(search: SearchFixture) -> set[str]:
    ids = set(search.prior_inventory)
    for response in search.responses:
        ids.update(response.job_ids)
        if response.target_job is not None:
            ids.add(response.target_job)
    return ids


def _example_url(value: str) -> bool:
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        return False
    host = url.hostname or ""
    domains = ("example.com", "example.org", "example.net")
    return (
        url.scheme == "https" and url.username is None and url.password is None and port in {None, 443}
        and any(host == domain or host.endswith("." + domain) for domain in domains)
    )


def _check_fixtures(fixtures: FixtureCatalog, errors: list[str]) -> None:
    identities = {}
    for alias, fixture in sorted(fixtures.job_listings.items()):
        job = fixture.listing
        identity = (job.source, job.board_token, job.source_job_id)
        if identity in identities:
            errors.append(f"job fixture {alias}: provider identity duplicates {identities[identity]}")
        identities[identity] = alias
        if not _example_url(str(job.application_link)):
            errors.append(f"job fixture {alias}: use a reserved HTTPS example domain")
    for alias, state in sorted(fixtures.initial_states.items()):
        for record in state.applications.values():
            if record.record.application_link and not _example_url(record.record.application_link):
                errors.append(f"initial state {alias}: use a reserved HTTPS example domain")
        for approval in state.approvals.values():
            for call in approval.pending_calls.values():
                link = call.arguments.get("application_link")
                if isinstance(link, str) and not _example_url(link):
                    errors.append(f"initial state {alias}: use a reserved HTTPS example domain")

    for alias, search in sorted(fixtures.search_responses.items()):
        for job_id in sorted(_search_job_ids(search) - fixtures.job_listings.keys()):
            errors.append(f"search fixture {alias}: missing job fixture {job_id!r}")
        for response in search.responses:
            ids = (*response.job_ids, response.target_job) if response.target_job else response.job_ids
            for job_id in ids:
                job = fixtures.job_listings.get(job_id)
                if job and response.provider != "tavily" and (
                    (job.listing.source, job.listing.board_token) != (response.provider, response.board)
                ):
                    errors.append(f"search fixture {alias}: {job_id!r} belongs to a different board")


def _check_steps(case: EvaluationCase, state: InitialState | None, errors: list[str]) -> None:
    messages = {step.step for step in case.input.steps if isinstance(step, MessageStep)}
    outcomes_by_step = {}
    if isinstance(case, ToolSelectionCase):
        turn_ids = [turn.step for turn in case.expected.turns]
        if turn_ids != sorted(messages):
            errors.append(f"{case.id}: tool expectations must cover each message step in order")
    if isinstance(case, GroundednessCase) and (
        case.expected.tools.phase == "approval" or case.expected.tools.pattern_group is not None
    ):
        errors.append(f"{case.id}: groundedness tool expectations refer to a single message phase")
    if isinstance(case, HumanInTheLoopCase):
        if state is None:
            errors.append(f"{case.id}: approval scenarios require an initial state")
        outcomes = case.expected.outcomes
        outcomes_by_step = {outcome.step: outcome for outcome in outcomes}
        if [item.step for item in outcomes] != [step.step for step in case.input.steps]:
            errors.append(f"{case.id}: approval outcomes must cover every step in order")
        for step, outcome in zip(case.input.steps, outcomes):
            if outcome.tools.phase is not None and outcome.tools.phase != step.kind:
                errors.append(f"{case.id} step {step.step}: tool phase does not match the action")
            if outcome.tools.pattern_group is not None:
                errors.append(f"{case.id} step {step.step}: shared tool patterns belong in tool_selection cases")
        if state is not None:
            for outcome in outcomes:
                for change in outcome.tracker_changes:
                    if change.owner not in state.users:
                        errors.append(f"{case.id}: tracker change names an unknown owner")
                    if change.kind == "update" and (
                        change.application not in state.applications
                        or state.applications[change.application].owner != change.owner
                    ):
                        errors.append(f"{case.id}: tracker update references an unknown or foreign record")
    elif not isinstance(case, WorkflowCase) and len(messages) != len(case.input.steps):
        errors.append(f"{case.id}: approval actions belong in human_in_the_loop cases")

    for step in case.input.steps:
        outcome = outcomes_by_step.get(step.step)
        if isinstance(step, ControlStep):
            if state is None or step.actor not in state.users or step.thread not in state.threads:
                errors.append(f"{case.id} step {step.step}: workflow control needs known account and thread aliases")
            elif step.action != "history" and state.threads[step.thread] != step.actor:
                errors.append(f"{case.id} step {step.step}: restart and checkpoint resume require the owner")
            continue
        if isinstance(step, MessageStep):
            if outcome is not None and outcome.tracker_changes:
                errors.append(f"{case.id} step {step.step}: writes require an explicit approval decision")
            if state is None:
                if step.actor is not None or step.thread is not None:
                    errors.append(f"{case.id} step {step.step}: actor/thread aliases require an initial state")
            elif step.actor not in state.users or step.thread not in state.threads:
                errors.append(f"{case.id} step {step.step}: unknown or missing actor/thread alias")
            continue
        if state is None or step.actor not in state.users or step.approval not in state.approvals:
            errors.append(f"{case.id} step {step.step}: unknown approval or actor alias")
            continue
        approval = state.approvals[step.approval]
        if outcome is not None:
            owner = state.threads[approval.thread]
            if step.actor != owner and outcome.status_code != 404:
                errors.append(f"{case.id} step {step.step}: foreign approval must return 404")
            if outcome.tracker_changes and (
                not any(step.decisions.values())
                or any(change.owner != owner for change in outcome.tracker_changes)
            ):
                errors.append(f"{case.id} step {step.step}: writes require approval for the thread owner")
        if approval.bind_after_step is not None and (
            approval.bind_after_step not in messages or approval.bind_after_step >= step.step
        ):
            errors.append(f"{case.id} step {step.step}: approval must bind to an earlier message step")
        if set(step.decisions) != set(approval.call_ids):
            errors.append(f"{case.id} step {step.step}: decisions must name the declared call aliases")


def _check_cases(cases, fixtures: FixtureCatalog, errors: list[str]) -> None:
    seen = set()
    groups = {}
    for case in cases:
        if case.id in seen:
            errors.append(f"{case.id}: duplicate case ID")
        seen.add(case.id)
        if groups.setdefault(case.scenario_group, case.split) != case.split:
            errors.append(f"{case.id}: scenario group {case.scenario_group!r} overlaps dataset splits")

        refs = case.input.fixtures
        for label, reference, collection in (
            ("candidate", refs.candidate, fixtures.candidate_profiles),
            ("search response", refs.search_response, fixtures.search_responses),
            ("initial state", refs.initial_state, fixtures.initial_states),
        ):
            if reference is not None and reference not in collection:
                errors.append(f"{case.id}: missing {label} fixture {reference!r}")
        for job in sorted(set(refs.jobs) - fixtures.job_listings.keys()):
            errors.append(f"{case.id}: missing job fixture {job!r}")

        if isinstance(case, EligibilityCase):
            if refs.candidate is None or case.expected.job not in refs.jobs:
                errors.append(f"{case.id}: eligibility needs a candidate and the referenced job")
        elif isinstance(case, RankingCase):
            if len(case.input.steps) != 1 or not isinstance(case.input.steps[0], MessageStep):
                errors.append(f"{case.id}: a ranking scenario needs one search message")
            if refs.candidate is None or set(case.expected.relevance) != set(refs.jobs):
                errors.append(f"{case.id}: ranking needs a candidate and relevance labels for every referenced job")
            provider_fixture = fixtures.search_responses.get(refs.search_response)
            if provider_fixture and _search_job_ids(provider_fixture) - set(refs.jobs):
                errors.append(f"{case.id}: the complete collection must judge every provider and inventory fixture")
            candidates = case.input.search.ranking_candidates if case.input.search else None
            if candidates is not None:
                if set(candidates) - set(refs.jobs):
                    errors.append(f"{case.id}: controlled ranking candidates must belong to the complete collection")
                if any(edge.before not in candidates or edge.after not in candidates for edge in case.expected.order):
                    errors.append(f"{case.id}: ordering constraints must refer to controlled ranking candidates")
        if not isinstance(case, RankingCase) and case.input.search is not None:
            errors.append(f"{case.id}: structured search inputs belong in ranking scenarios")
        if case.workflow and (isinstance(case, (RankingCase, EligibilityCase)) or
                              case.workflow.referenced_steps() - {step.step for step in case.input.steps}):
            errors.append(f"{case.id}: workflow references must point to steps in a conversation scenario")
        if not isinstance(case, WorkflowCase) and (
            case.input.faults or any(isinstance(step, MessageStep) and step.delivery != "sync" for step in case.input.steps)
        ):
            errors.append(f"{case.id}: controlled faults and delivery belong in workflow scenarios")
        _check_steps(case, fixtures.initial_states.get(refs.initial_state), errors)


def load_dataset(root: str | Path = PACKAGE_ROOT) -> Dataset:
    """Validate all shards and fixture references before exposing cases."""
    root = Path(root).resolve()
    errors: list[str] = []
    manifest_path = "datasets/manifest.json"
    data = _read_json(root, manifest_path, errors)
    manifest = _validate(data, Manifest, manifest_path, errors) if data is not _UNREADABLE else None
    fixtures = _load_fixtures(root, errors)
    _check_fixtures(fixtures, errors)

    cases = []
    for category in CATEGORIES:
        path = f"datasets/{category}.json"
        items = _read_json(root, path, errors)
        if items is _UNREADABLE:
            continue
        if not isinstance(items, list):
            errors.append(f"{path}: expected an array of cases")
            continue
        for index, item in enumerate(items):
            case = _validate(item, EvaluationCase, f"{path}[{index}]", errors)
            if case is not None:
                if case.category != category:
                    errors.append(f"{case.id}: category does not match shard {path}")
                cases.append(case)

    _check_cases(cases, fixtures, errors)
    summary = _summarize(cases)
    if manifest is not None:
        for field in ("total_cases", "category_counts", "split_counts", "category_split_counts"):
            if getattr(manifest, field) != getattr(summary, field):
                errors.append(f"{manifest_path}: {field} does not match the dataset")
        for case in cases:
            if case.schema_version != manifest.schema_version:
                errors.append(f"{case.id}: schema_version does not match manifest")
    for category, counts in summary.category_split_counts.items():
        if (category != "workflow" and not all(counts.values())) or (category == "workflow" and not counts["development"]):
            errors.append(f"{category}: both splits must contain at least one case")
    if errors:
        raise DatasetValidationError(errors, summary)
    assert manifest is not None
    return Dataset(manifest, fixtures, tuple(sorted(cases, key=lambda case: case.id)))
