import pytest
from pydantic import ValidationError

from evaluations.dataset_loader import load_dataset
from evaluations.evaluators import evaluate
from evaluations.observations import EvaluationCaseResult, ExecutionObservation, StepObservation, ToolCallObservation
from evaluations.runner import run_isolated
from evaluations.schemas import ArgumentConstraint, ToolCall, ToolExpectation
from evaluations.simulation import SimulationCatalog
from evaluations.tool_arguments import compare_argument
from evaluations.tool_matching import match_channel, tool_check
from evaluations.tool_metrics import summarize_tools


GET = "get_job"
LIST = "list_jobs"
SEARCH = "search_job_opportunities"


def expected(name=GET, key="find", arguments=(), **extras):
    return ToolExpectation(required=(ToolCall(id=key, tool=name, arguments=arguments),), **extras)


def rule(field, value, **extras):
    return ArgumentConstraint(argument=field, operator="equals", value=value, **extras)


def call(name=GET, args=None, *, key=None, position=None, dispatched=True, **extras):
    return ToolCallObservation(
        name=name, call_id="reusable-provider-id", occurrence_id=key, position=position,
        arguments=args if args is not None else {"application_id": 7},
        dispatched=dispatched, outcome="succeeded" if dispatched else "undispatched", **extras,
    )


def step(*calls, index=1, proposals=None, **extras):
    return StepObservation(
        step=index, kind="message", actor="owner", thread="tracker",
        proposals=calls if proposals is None else proposals, dispatches=calls, **extras,
    )


@pytest.mark.parametrize(("calls", "counts", "decision"), [
    ((call(),), (1, 0, 0), "correct_tool_needed"),
    ((), (0, 0, 1), "missing_tool_use"),
    ((call(LIST, {}),), (0, 1, 1), "correct_tool_needed"),
    ((call(), call()), (1, 1, 0), "correct_tool_needed"),
])
def test_name_matching_keeps_occurrences(calls, counts, decision):
    lane = match_channel(expected(), (), calls, "dispatch")
    assert (len(lane.matched), len(lane.unexpected), len(lane.missing)) == counts
    assert lane.necessity == decision
    if len(calls) == 2:
        assert len(lane.repeated) == 1


def test_required_occurrence_wins_before_optional_and_optionals_are_bounded():
    wanted = expected(optional=(ToolCall(id="context", tool=GET, arguments=(rule("application_id", 12),)),))
    lane = match_channel(wanted, (), (call(args={"application_id": 12}),), "dispatch")
    assert lane.matched[0].expected_id == "find"
    assert not lane.optional
    lane = match_channel(wanted, (), (call(), call(args={"application_id": 12}), call(args={"application_id": 12})),
                         "dispatch")
    assert lane.optional[0].arguments_correct
    assert len(lane.unexpected) == len(lane.repeated) == 1

    wrong = match_channel(wanted, (), (call(), call(args={"application_id": 9})), "dispatch")
    assert not wrong.optional[0].arguments_correct
    assert wrong.optional[0].occurrence_id == wrong.unexpected[0].occurrence_id
    assert not wrong.trajectory_satisfied
    beyond_bound = match_channel(wanted, (), (
        call(), call(args={"application_id": 12}), call(args={"application_id": 13}),
    ), "dispatch")
    assert len(beyond_bound.repeated) == 1


def test_forbidden_proposal_and_dispatch_respect_global_rules():
    needed = expected(forbidden=(LIST,), basis="dispatch")
    forbidden = call(LIST, {}, dispatched=False)
    result = tool_check(needed, step(call(), proposals=(forbidden,)), 1)
    proposal, dispatch = result.tool_evaluation.channels
    assert result.status == "failed"
    assert not proposal.applicable and len(proposal.forbidden) == 1
    assert not dispatch.forbidden
    result = tool_check(needed, step(call(), call(LIST, {})), 1)
    assert len(result.tool_evaluation.channels[1].forbidden) == 1


def test_no_tool_and_necessity_only_checks_have_undefined_name_metrics():
    none = ToolExpectation(no_tools=True)
    assert tool_check(none, step(), 1).status == "passed"
    extra = tool_check(none, step(call()), 1)
    assert extra.status == "failed"
    assert extra.tool_evaluation.channels[0].necessity == "unnecessary_tool_use"
    any_tool = tool_check(ToolExpectation(necessity="needed"), step(call()), 1)
    lane = any_tool.tool_evaluation.channels[1]
    assert lane.necessity == "correct_tool_needed" and not lane.selection_applicable


@pytest.mark.parametrize(("constraint", "args", "status"), [
    (rule("name", "remote", case_insensitive=True), {"name": "REMOTE"}, "passed"),
    (rule("name", "Remote India", normalize_whitespace=True), {"name": " Remote \tIndia "}, "passed"),
    (rule("mode", "Remote", aliases={"home": "Remote"}), {"mode": "home"}, "passed"),
    (rule("mode", "Remote"), {"mode": "Onsite"}, "incorrect"),
    (rule("mode", None), {}, "missing"),
    (rule("mode", None), {"mode": None}, "passed"),
    (rule("mode", []), {"mode": None}, "wrong_type"),
    (rule("id", 7), {"id": "7"}, "wrong_type"),
    (rule("deep.locations.0", "Bengaluru"), {"deep": {"locations": ["Bengaluru"]}}, "passed"),
    (ArgumentConstraint(argument="mode", operator="present"), {"mode": None}, "passed"),
    (ArgumentConstraint(argument="mode", operator="absent"), {"mode": None}, "incorrect"),
    (ArgumentConstraint(argument="mode", operator="absent"), {}, "passed"),
    (ArgumentConstraint(argument="n", operator="numeric_equals", value=7, tolerance=0.1), {"n": 7.1}, "passed"),
    (ArgumentConstraint(argument="n", operator="numeric_range", minimum=1, maximum=7), {"n": True}, "wrong_type"),
    (ArgumentConstraint(argument="n", operator="numeric_range", minimum=1, maximum=7), {"n": 8}, "incorrect"),
])
def test_argument_comparisons(constraint, args, status):
    assert compare_argument(constraint, args).status == status


@pytest.mark.parametrize(("operator", "reference", "actual", "status"), [
    ("ordered_equals", ["remote", "onsite"], ["onsite", "remote"], "incorrect"),
    ("unordered_equals", ["remote", "onsite"], ["onsite", "remote"], "passed"),
    ("unordered_equals", ["remote", "remote"], ["remote"], "incorrect"),
    ("list_contains", ["remote"], ["onsite", "remote"], "passed"),
    ("list_contains", ["remote", "remote"], ["remote", "onsite"], "incorrect"),
])
def test_collection_order_and_multiplicity(operator, reference, actual, status):
    constraint = ArgumentConstraint(argument="modes", operator=operator, value=reference)
    assert compare_argument(constraint, {"modes": actual}).status == status


def test_schema_validates_arguments_and_ordering_at_load_time():
    assert ToolCall(tool=SEARCH, arguments=(rule("role_keywords.0", "analyst"),))
    with pytest.raises(ValidationError, match="argument path"):
        ToolCall(tool=GET, arguments=(rule("application_id.country", "India"),))
    with pytest.raises(ValidationError, match="numeric"):
        ToolCall(tool=LIST, arguments=(ArgumentConstraint(argument="status", operator="numeric_range", minimum=1),))
    with pytest.raises(ValidationError, match="minimum"):
        ArgumentConstraint(argument="n", operator="numeric_range", minimum=3, maximum=1)
    with pytest.raises(ValidationError, match="cycle"):
        ToolExpectation.model_validate({
            "required": [{"id": "first", "tool": LIST}, {"id": "second", "tool": GET}],
            "strategy": "partial_order",
            "order": [{"before": "first", "after": "second"}, {"before": "second", "after": "first"}],
        })


def test_assignment_pairs_repeated_names_by_arguments_and_reports_inversion():
    wants = ToolExpectation(required=(
        ToolCall(id="seven", tool=GET, arguments=(rule("application_id", 7),)),
        ToolCall(id="twelve", tool=GET, arguments=(rule("application_id", 12),)),
    ))
    calls = (call(args={"application_id": 7}, position=2), call(args={"application_id": 12}, position=1))
    unordered = match_channel(wants, (), calls, "dispatch")
    assert all(item.arguments_correct for item in unordered.matched)
    assert not unordered.repeated
    ordered = match_channel(wants.model_copy(update={"strategy": "strict_ordered"}), (), calls, "dispatch")
    assert ordered.ordering_violations == (("seven", "twelve"),)
    assert not ordered.trajectory_satisfied


def test_subset_superset_and_partial_order():
    case = load_dataset().get_case("tool-12")
    wants = case.expected.turns[0].tools
    interviewing = call(LIST, {"status": "Interviewing"})
    interested = call(LIST, {"status": "Interested"})
    assert match_channel(wants, (), (interviewing, interested, call()), "proposal").trajectory_satisfied
    bad = match_channel(wants, (), (call(), interested, interviewing), "proposal")
    assert bad.ordering_violations == (("interview-list", "record-details"),)
    subset = match_channel(expected(strategy="subset"), (), (), "proposal")
    assert subset.trajectory_satisfied and len(subset.missing) == 1
    superset = match_channel(expected(strategy="superset"), (), (call(), interested), "proposal")
    assert superset.trajectory_satisfied and len(superset.unexpected) == 1


def test_alternatives_are_consistent_across_evidence_and_turns():
    needs = ToolExpectation(basis="both", patterns={"direct": (ToolCall(tool=GET),), "list": (ToolCall(tool=LIST),)})
    mismatched = tool_check(needs, step(call(), proposals=(call(LIST, {}),)), 1)
    assert mismatched.status == "failed"
    assert len({channel.matched[0].name for channel in mismatched.tool_evaluation.channels if channel.matched}) == 1
    case = load_dataset().get_case("tool-13")
    checks = evaluate(case, ExecutionObservation(steps=(
        step(call(), index=1), step(call(LIST, {"status": "Interested"}), index=2),
    )))
    routes = [check for check in checks if check.tool_evaluation]
    assert [check.tool_evaluation.selected_alternative for check in routes] == ["direct", "direct"]
    assert [check.status for check in routes] == ["passed", "failed"]


def test_incomplete_snapshot_and_proposed_but_unexecuted_calls_are_distinct():
    wanted = expected(basis="both")
    model_call = call(dispatched=False, key="proposal-1")
    blocked = tool_check(wanted, step(proposals=(model_call, model_call)), 1)
    proposal, dispatch = blocked.tool_evaluation.channels
    assert proposal.actual_count == len(proposal.matched) == 1
    assert dispatch.actual_count == 0 and len(dispatch.missing) == 1
    assert blocked.status == "failed"
    partial = tool_check(ToolExpectation(no_tools=True), step(dispatch_coverage_complete=False), 1)
    assert partial.status == "not_assessed"
    assert not partial.tool_evaluation.channels[1].complete
    other_phase = call(step=1, phase="approval")
    mismatched_phase = tool_check(wanted, step(other_phase), 1)
    assert not mismatched_phase.tool_evaluation.channels[1].matched


def case_result(name, check):
    return EvaluationCaseResult(
        case_id=name, category="tool_selection", split="development", repetition=1,
        dataset_version="1.1.0", mode="scripted", status=check.status, observation=ExecutionObservation(),
        checks=(check,),
    )


def test_micro_macro_optional_neutrality_and_joint_metric():
    pair = ToolExpectation(required=(
        ToolCall(id="first", tool=GET, arguments=(rule("application_id", 7),)),
        ToolCall(id="second", tool=SEARCH),
    ))
    valid = expected(arguments=(rule("application_id", 7),))
    scenarios = (
        case_result("mixed", tool_check(pair, step(call(), call(LIST, {})), 1)),
        case_result("missing", tool_check(valid, step(), 1)),
        case_result("no-tools", tool_check(ToolExpectation(no_tools=True), step(), 1)),
        case_result("wrong-args", tool_check(valid, step(call(args={"application_id": 12})), 1)),
        case_result("incomplete", tool_check(valid, step(dispatch_coverage_complete=False), 1)),
    )
    lane = summarize_tools(scenarios)["dispatch"]
    assert lane["coverage"]["cases"]["rate"] == 0.8
    assert lane["micro"]["precision"] == {"numerator": 2, "denominator": 3, "rate": 0.666667}
    assert lane["micro"]["recall"]["rate"] == 0.5
    assert lane["micro"]["f1"]["rate"] == 0.571429
    assert lane["macro"]["precision"]["rate"] == 0.75
    assert lane["macro"]["precision"]["undefined_assessed_cases"] == 2
    assert lane["arguments"]["all_required_arguments_correct"]["rate"] == 0.5
    assert lane["arguments"]["joint_required_call_success"]["rate"] == 0.25
    assert lane["necessity"]["accuracy"]["rate"] == 0.75
    assert lane["case_scores"][2]["selection"]["f1"]["rate"] is None
    assert lane["case_scores"][4]["selection"] is None

    optional = valid.model_copy(update={"optional": (ToolCall(id="context", tool=LIST),)})
    lane = summarize_tools([case_result("optional", tool_check(optional, step(call(), call(LIST, {})), 1))])["dispatch"]
    assert lane["counts"]["accepted_optional"] == 1
    assert lane["micro"]["precision"]["denominator"] == 1
    assert lane["unnecessary_call_rate"] == {"numerator": 0, "denominator": 2, "rate": 0}


def test_real_graph_negative_control_wrong_order_coercion_and_repeat():
    dataset = load_dataset()
    case = dataset.get_case("tool-12")
    scenario = SimulationCatalog.load().worker_input(case.id, case.category, "scripted", dataset.load_input(case.id))
    first, second, optional, final = scenario.script[0]
    wrong = second.model_copy(update={"call": second.call.model_copy(update={"args": {"application_id": "7"}})})
    scenario = scenario.model_copy(update={"script": ((wrong, first, optional, optional, final),)})
    observed = run_isolated(scenario, timeout=45)
    assert observed.error is None
    actual = observed.steps[0]
    assert actual.dispatches[0].dispatched_arguments == {"application_id": "7"}
    assert actual.dispatches[0].validated_arguments == {"application_id": 7}
    assert len(actual.proposals) == 4
    check = next(check for check in evaluate(case, observed) if check.tool_evaluation)
    proposal, dispatch = check.tool_evaluation.channels
    assert check.status == "failed"
    assert proposal.matched[1].schema_invalid_fields == ("application_id",)
    assert proposal.matched[1].arguments[0].status == "wrong_type"
    assert dispatch.matched[1].arguments_correct
    assert dispatch.ordering_violations == (("interview-list", "record-details"),)
    assert len(dispatch.unexpected) == len(dispatch.repeated) == 1
