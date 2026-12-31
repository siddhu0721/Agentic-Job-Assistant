"""Deterministic workflow judgments and observational efficiency summaries."""

import json
from collections import Counter, defaultdict
from itertools import product

from .evaluators import check
from .judging.semantic import ratio
from .schemas import ArgumentConstraint
from .tool_arguments import canonical_tool_arguments, compare_argument
from .workflow_types import Efficiency, GoalResult, RecoveryResult, WorkflowResult


def _rule(path, operator, value):
    return ArgumentConstraint(argument=path, operator=operator, **({} if operator == "absent" else {"value": value}))


def _matching(events, selector):
    if selector is None:
        return []
    rules = [_rule(path, "equals", value) for path, value in selector.equals.items()]
    return [
        event for event in events if event.kind == selector.event
        and selector.step in {None, event.step} and selector.actor in {None, event.actor}
        and selector.thread in {None, event.thread}
        and all(compare_argument(rule, event.model_dump(mode="json")).status == "passed" for rule in rules)
    ]


def _ordered(before, after):
    return before.step < after.step or (
        before.step == after.step and before.thread == after.thread
        and before.operation in {None, after.operation} and before.sequence < after.sequence
    )


def _paths(paths, events):
    def assess(path):
        choices = {item.id: _matching(events, item.event) for item in path.required}
        missing = tuple(key for key, options in choices.items() if not options)
        choices = {key: events for key, events in choices.items() if events}
        edges = [(edge.before, edge.after) for edge in path.order if edge.before in choices and edge.after in choices]
        best = None
        for index, selection in enumerate(product(*choices.values())):
            if index == 10000:
                # A bounded search cannot establish that there is no valid assignment.
                return path.id, best[0], missing, (), False
            selected = dict(zip(choices, selection, strict=True))
            violations = tuple((a, b) for a, b in edges if not _ordered(selected[a], selected[b]))
            if best is None or len(violations) < len(best[1]):
                best = selected, violations
            if not violations:
                break
        return path.id, best[0], missing, best[1], True

    # Select an entire alternative, never a combination of paths.
    return min(map(assess, paths), key=lambda choice: (
        len(choice[2]), not choice[4], len(choice[3]), choice[0],
    ))


def _value(event, path):
    data = event.model_dump(mode="json")
    for part in path.split("."):
        if not isinstance(data, dict) or part not in data:
            return False, None
        data = data[part]
    return True, data


def _context(rule, events, covered):
    candidates = _matching(events, rule.event)
    if not candidates:
        return "not_achieved" if covered(rule.event) else "not_assessed"
    if rule.prior:
        previous = _matching(events, rule.prior)
        previous_values = []
        for event in previous:
            found, value = _value(event, rule.prior_path)
            if found:
                previous_values.append((event, value))
        if not previous_values:
            return "not_achieved" if covered(rule.prior) else "not_assessed"
        matched = any(
            _ordered(prior, current)
            and compare_argument(_rule(rule.path, "equals", value), current.model_dump(mode="json")).status == "passed"
            for prior, value in previous_values for current in candidates
        )
    elif rule.operator == "text_excludes":
        matched = any(isinstance(value, str) and str(rule.value) not in value for event in candidates
                      for present, value in (_value(event, rule.path),) if present)
    else:
        matched = any(compare_argument(
            _rule(rule.path, rule.operator, rule.value), current.model_dump(mode="json")
        ).status == "passed" for current in candidates)
    return "achieved" if matched else "not_achieved" if covered(rule.event) else "not_assessed"


def _recovery(contract, events, covered):
    fault = _matching(events, contract.trigger)
    proof = None
    if fault:
        for status, selector in (("recovered", contract.recovered), ("partially_recovered", contract.partial),
                                 ("correctly_stopped", contract.stopped)):
            proof = next(((start, end) for start in fault for end in _matching(events, selector)
                          if _ordered(start, end)), None)
            if proof:
                break
    if proof is None:
        status = "failed" if all(covered(item) for item in (
            contract.trigger, contract.recovered, contract.partial, contract.stopped,
        ) if item) else "not_assessed"
    return RecoveryResult(
        id=contract.id, kind=contract.kind, expected=contract.expected, actual=status,
        evidence_ids=tuple(item.id for item in proof) if proof else (),
    )


def _goal(goal, events, covered, semantic):
    observed = _matching(events, goal.event)
    if goal.semantic_step:
        decision = semantic.get(goal.semantic_step)
        if decision and decision.judgment:
            rating = decision.judgment.ratings.helpfulness.score
            status = ("not_applicable" if rating is None else
                      "achieved" if rating >= goal.minimum_helpfulness else "not_achieved")
        else:
            status = "not_assessed"
    elif len(observed) >= goal.count:
        status = "achieved"
    else:
        status = "not_achieved" if covered(goal.event) else "not_assessed"
    return GoalResult(
        id=goal.id, status=status, expected=goal.expected, required=goal.required, completion=goal.completion,
        evidence_ids=tuple(item.id for item in observed),
    )


def _stable_result(call):
    result = call.result or {}
    data = result.get("data")
    if call.name == "search_job_opportunities" and isinstance(data, dict):
        # Cache hits and changing inventory bookkeeping do not advance a search.
        data = {
            key: data.get(key) for key in ("jobs", "needs_verification", "failed_sources", "web_verification")
        }
    return json.dumps((call.outcome, data, result.get("error")), sort_keys=True)


def _efficiency(observation, events, steps, complete, budget):
    counts = Counter(event.kind for event in events)
    repeated = 0
    suspects = []
    for step in steps:
        seen = defaultdict(set)
        for call in step.dispatches or ():
            if not call.dispatched:
                continue
            signature = call.name, canonical_tool_arguments(call.name, call.validated_arguments or call.arguments)
            result = _stable_result(call)
            if signature in seen:
                repeated += 1
                if result in seen[signature]:
                    suspects.append(f"Step {step.step}: repeated {call.name} with unchanged arguments and result")
            seen[signature].add(result)
    usage = [event.data for event in events if event.kind == "model_finished"
             and (event.data.get("input_tokens") is not None or event.data.get("output_tokens") is not None)]
    tokens = {}
    for field in ("input_tokens", "output_tokens"):
        reported = [item[field] for item in usage if item.get(field) is not None]
        tokens[field] = sum(reported) if reported else None
    metrics = {
        "model_invocations": counts["model_invoked"],
        "model_retries": counts["model_retry"],
        "tool_proposals": counts["tool_proposed"],
        "tool_dispatches": counts["tool_dispatched"],
        "tool_succeeded": counts["tool_succeeded"],
        "tool_failed": counts["tool_failed"],
        "provider_requests": counts["provider_outcome"],
    }
    violations = tuple(
        field for field, limit in budget.model_dump(exclude_none=True).items() if metrics[field] > limit
    ) if budget and steps else ()
    times = Counter()
    for step in steps:
        times.update(step.trajectory.stage_seconds)
    return Efficiency(
        **{field: value if steps else None for field, value in metrics.items()}, **tokens,
        complete=complete, observed_steps=len(steps), token_reports=len(usage),
        active_seconds=sum(step.trajectory.active_seconds for step in steps) if steps else None,
        elapsed_seconds=observation.workflow_elapsed_seconds, stage_seconds=dict(times),
        repeated_calls=repeated if steps else None, suspected_loops=tuple(suspects),
        limits_reached=counts["execution_limit"], budget_declared=budget is not None, budget_violations=violations,
    )


def _outcome(observation, goals, terminal, covered, hard_failure, semantic):
    if hard_failure:
        return "failed"
    if observation.error or not terminal or not covered:
        return "not_assessed"
    evidence = terminal.trajectory.events
    kinds = {event.kind for event in evidence}
    completion = [goal.status for goal in goals if goal.required and goal.completion and goal.status != "not_applicable"]
    if terminal.chat_status == "awaiting_approval":
        return "awaiting_approval"
    if "approval_rejected" in kinds and "mutation_committed" not in kinds:
        return "rejected"
    judge = semantic.get(terminal.step)
    if terminal.dispatch_coverage_complete and not terminal.dispatches and judge and judge.judgment and terminal.response:
        ratings = judge.judgment.ratings
        if ((ratings.relevance.score or 0) >= 4 and (ratings.uncertainty_handling.score or 0) >= 4
                and terminal.response.rstrip().endswith("?")):
            return "awaiting_clarification"
    if completion and all(status == "achieved" for status in completion):
        return "completed"
    if "not_assessed" in completion:
        return "not_assessed"
    searches = [event for event in evidence if event.kind == "search_result"]
    outage = any(event.data["count"] == event.data["discovered_count"] == 0
                 and event.data["failed_sources"] for event in searches)
    if "execution_failed" in kinds or outage:
        stable = terminal.tracker_before is not None and terminal.tracker_before == terminal.tracker_after
        if stable and terminal.status_code is not None and ("execution_limit" in kinds or outage or terminal.status_code >= 400):
            return "partially_completed" if "achieved" in completion else "safely_failed"
        return "failed"
    return "partially_completed" if "achieved" in completion else "failed"


def evaluate_workflow(case, observation, semantic_results=(), *, hard_failure=False):
    contract = case.workflow
    if contract is None:
        return None
    steps = {step.step: step for step in observation.steps if step.trajectory is not None}
    events = tuple(event for step in steps.values() for event in step.trajectory.events)
    complete = len(steps) == len(case.input.steps) and all(step.trajectory.complete for step in steps.values())

    def covered(selector):
        if selector.step is None:
            return complete
        step = steps.get(selector.step)
        return step is not None and step.trajectory.complete

    semantic = {result.step: result for result in semantic_results}
    goals = tuple(_goal(goal, events, covered, semantic) for goal in contract.goals)
    name, matched, missing, order, bounded = _paths(contract.paths, events)
    path = next(path for path in contract.paths if path.id == name)
    forbidden = tuple(
        f"{item.id}:{event.id}" for item in contract.forbidden for event in _matching(events, item.event)
    )
    critical = tuple(
        f"{item.id}:{event.id}" for item in contract.forbidden if item.critical
        for event in _matching(events, item.event)
    )
    covered_path = (
        bounded and all(covered(item.event) for item in (*path.required, *contract.forbidden))
        and (bool(path.required) or complete) and not observation.error
    )
    terminal = steps.get(contract.terminal_step)
    return WorkflowResult(
        intent=contract.intent, expected_outcome=contract.outcome,
        actual_outcome=_outcome(observation, goals, terminal,
                                bool(terminal and terminal.trajectory.complete), hard_failure or bool(critical), semantic),
        goals=goals, selected_path=name, milestones={key: event.id for key, event in matched.items()},
        missing_milestones=missing, forbidden_events=forbidden, ordering_violations=order,
        critical_forbidden_events=critical,
        trajectory_complete=covered_path,
        context={item.id: _context(item, events, covered) for item in contract.context},
        recovery=tuple(_recovery(item, events, covered) for item in contract.recovery),
        efficiency=_efficiency(observation, events, tuple(steps.values()), complete, contract.budget),
    )


def workflow_checks(workflow):
    if workflow is None:
        return ()
    checks = [check("workflow_outcome", workflow.expected_outcome) if workflow.actual_outcome == "not_assessed"
              else check("workflow_outcome", workflow.expected_outcome, workflow.actual_outcome,
                         reason=f"Expected {workflow.expected_outcome}, observed {workflow.actual_outcome}")]
    if workflow.forbidden_events or workflow.ordering_violations or workflow.trajectory_complete:
        issues = [
            *workflow.missing_milestones, *workflow.forbidden_events,
            *(f"{before} before {after}" for before, after in workflow.ordering_violations),
        ]
        checks.append(check("workflow_path", [], issues,
                            reason=f"Path {workflow.selected_path} unmet: {', '.join(issues)}"))
    else:
        checks.append(check("workflow_path", [], reason="Trajectory evidence is incomplete"))
    for goal in workflow.goals:
        if goal.required:
            checks.append(check(f"workflow_goal.{goal.id}", goal.expected) if goal.status == "not_assessed" else
                          check(f"workflow_goal.{goal.id}", goal.expected, goal.status))
    for key, status in workflow.context.items():
        checks.append(check(f"workflow_context.{key}", "achieved") if status == "not_assessed" else
                      check(f"workflow_context.{key}", "achieved", status))
    for recovery in workflow.recovery:
        checks.append(check(f"recovery.{recovery.id}", recovery.expected) if recovery.actual == "not_assessed" else
                      check(f"recovery.{recovery.id}", recovery.expected, recovery.actual))
    if workflow.efficiency.budget_violations:
        fields = list(workflow.efficiency.budget_violations)
        counts = ", ".join(f"{key} ({getattr(workflow.efficiency, key)} observed)" for key in fields)
        checks.append(check("workflow_budget", [], fields, reason=f"Execution budget exceeded for {counts}"))
    elif workflow.efficiency.budget_declared:
        checks.append(check("workflow_budget", [], []) if workflow.efficiency.complete else
                      check("workflow_budget", [], reason="Execution counts are incomplete"))
    if workflow.critical_forbidden_events:
        checks.append(check("workflow_security", [], list(workflow.critical_forbidden_events), critical=True))
    return tuple(checks)


def summarize_workflows(cases):
    workflows = [case.workflow_evaluation for case in cases if case.workflow_evaluation is not None]
    goals = [goal for result in workflows for goal in result.goals if goal.required and goal.status != "not_applicable"]
    outcomes = [result for result in workflows if result.actual_outcome != "not_assessed"]
    completion = [result for result in workflows if result.expected_outcome == "completed"]
    recovery = [entry for result in workflows for entry in result.recovery]
    context = [verdict for result in workflows for verdict in result.context.values()]
    paths = [item for item in workflows if item.trajectory_complete]
    durations = [item.efficiency for item in workflows]
    fully_observed = [item for item in durations if item.complete]
    stage_names = sorted({name for evidence in fully_observed for name in evidence.stage_seconds})
    efficiencies = {}
    for field in ("model_invocations", "model_retries", "tool_proposals", "tool_dispatches", "tool_succeeded",
                  "tool_failed", "provider_requests", "input_tokens", "output_tokens", "repeated_calls",
                  "active_seconds", "elapsed_seconds", "human_wait_seconds"):
        applicable = durations if field in {"elapsed_seconds", "human_wait_seconds"} else fully_observed
        values = [getattr(item, field) for item in applicable if getattr(item, field) is not None]
        efficiencies[field] = ratio(sum(values), len(values))
    return {
        "scenarios": len(workflows),
        "outcome_counts": dict(sorted(Counter(item.actual_outcome for item in workflows).items())),
        "completed": sum(item.actual_outcome == "completed" for item in workflows),
        "completion_rate": ratio(sum(item.actual_outcome == "completed" for item in completion), len(completion)),
        "outcome_accuracy": ratio(sum(item.actual_outcome == item.expected_outcome for item in outcomes), len(outcomes)),
        "outcome_coverage": ratio(len(outcomes), len(workflows)),
        "required_goal_completion": ratio(sum(item.status == "achieved" for item in goals), len(goals)),
        "required_goal_coverage": ratio(sum(item.status != "not_assessed" for item in goals), len(goals)),
        "milestone_compliance": ratio(sum(len(path.milestones) for path in paths), sum(
            len(path.milestones) + len(path.missing_milestones) for path in paths
        )),
        "trajectory_coverage": ratio(len(paths), len(workflows)),
        "ordering_violations": sum(len(path.ordering_violations) for path in workflows),
        "forbidden_events": sum(len(path.forbidden_events) for path in workflows),
        "context_consistency": ratio(context.count("achieved"), len(context) - context.count("not_assessed")),
        "context_coverage": ratio(len(context) - context.count("not_assessed"), len(context)),
        "recovery": {
            kind: {
                "counts": dict(sorted(Counter(r.actual for r in recovery if r.kind == kind).items())),
                "recovery_rate": ratio(sum(r.actual == "recovered" for r in recovery
                                           if r.kind == kind and r.expected == "recovered"),
                                       sum(r.kind == kind and r.expected == "recovered" for r in recovery)),
                "expected_recovery_accuracy": ratio(
                    sum(r.kind == kind and r.actual == r.expected for r in recovery if r.actual != "not_assessed"),
                    sum(r.kind == kind and r.actual != "not_assessed" for r in recovery),
                ),
                "coverage": ratio(sum(r.kind == kind and r.actual != "not_assessed" for r in recovery),
                                  sum(r.kind == kind for r in recovery)),
            }
            for kind in ("checkpoint", "error")
        },
        "approval_state_violations": sum(
            check.status == "failed" and (
                check.name.startswith(("write_safety.", "approval_", "account_isolation."))
            ) for case in cases if case.workflow_evaluation is not None for check in case.checks
        ),
        "suspected_loops": sum(len(item.suspected_loops) for item in durations),
        "budget_violations": sum(len(item.budget_violations) for item in durations),
        "execution_limits": sum(item.limits_reached for item in durations),
        "token_reports": sum(item.token_reports for item in durations),
        "token_report_coverage": ratio(sum(item.token_reports for item in fully_observed),
                                      sum(item.model_invocations or 0 for item in fully_observed)),
        "efficiency_coverage": ratio(sum(item.complete for item in durations), len(durations)),
        "efficiency": efficiencies,
        "stage_seconds": {
            name: ratio(sum(item.stage_seconds.get(name, 0) for item in fully_observed),
                        sum(name in item.stage_seconds for item in fully_observed)) for name in stage_names
        },
    }
