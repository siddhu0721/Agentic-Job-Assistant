"""One-to-one assignment and trajectory checks over recorded tool occurrences."""

import json
from collections import Counter
from functools import lru_cache
from itertools import combinations

from .observations import EvaluatorResult, OccurrenceResult, ToolChannelResult, ToolEvaluation
from .schemas import REQUIRED_ARGUMENTS
from .tool_arguments import compare_argument, schema_invalid_fields


_MAX_SEARCH_STATES = 80_000
_ZERO = (0,) * 7


class AssignmentLimit(RuntimeError):
    pass


def _arguments(call, channel):
    if channel == "proposal":
        return call.proposed_arguments if call.proposed_arguments is not None else call.arguments
    if call.validated_arguments is not None:
        return call.validated_arguments
    return call.dispatched_arguments if call.dispatched_arguments is not None else call.arguments


def _evidence(calls):
    """Deduplicate snapshot copies only when they carry the same occurrence identity."""
    unique = []
    seen = {}
    conflicting = False
    for call in calls:
        if call.occurrence_id is None or call.occurrence_id not in seen:
            unique.append(call)
            if call.occurrence_id is not None:
                seen[call.occurrence_id] = call
        elif seen[call.occurrence_id] != call:
            conflicting = True
    if all(call.position is not None for call in unique):
        unique.sort(key=lambda call: call.position)
    return tuple(unique), conflicting


def _occurrence(call, index, channel, expected=None, occurrence_id=None):
    args = _arguments(call, channel)
    invalid = schema_invalid_fields(call.name, args) if expected else ()
    if channel == "dispatch" and call.validation_failed and not invalid:
        invalid = ("<tool validation>",)
    return OccurrenceResult(
        name=call.name, occurrence_id=call.occurrence_id or f"{channel}-{index + 1}", call_id=call.call_id,
        expected_id=occurrence_id, outcome=call.outcome,
        arguments=tuple(compare_argument(rule, args) for rule in expected.arguments) if expected else (),
        schema_invalid_fields=invalid,
        schema_missing_fields=tuple(sorted(REQUIRED_ARGUMENTS.get(call.name, set()) - args.keys()))
        if expected else (),
    )


def _reference(expected, option, empty):
    required, optional = ((), ()) if empty else ((*expected.required, *option), expected.optional)
    slots = (*required, *optional)
    ids = tuple(slot.id or f"@required-{index}" for index, slot in enumerate(slots, 1))
    if expected.strategy == "strict_ordered":
        edges = tuple(combinations(range(len(slots)), 2))
    elif expected.strategy == "partial_order" and slots:
        edges = tuple((ids.index(rule.before), ids.index(rule.after)) for rule in expected.order)
    else:
        edges = ()
    return slots, ids, len(required), edges


def _assign(candidates, edges, required):
    """Optimize required name coverage, argument-correct identities, then ordering."""
    n = len(candidates)
    links = [[] for _ in range(n)]
    future = [set() for _ in range(n + 1)]
    for a, b in edges:
        low, high = sorted((a, b))
        links[high].append((low, a == low))
        for depth in range(low + 1, high + 1):
            future[depth].add(low)
    relevant = [tuple(sorted(items)) for items in future]
    local_scores = []
    for slot, events in enumerate(candidates):
        values = {}
        for event, match in events.items():
            correct = int(match.arguments_correct)
            fields = sum(field.status == "passed" for field in match.arguments)
            values[event] = (
                (1, correct, 0, fields, 0, 0, 0) if slot < required else (0, 0, 0, 0, correct, fields, 1)
            )
        local_scores.append(values)
    upper = [_ZERO] * (n + 1)
    for slot in range(n - 1, -1, -1):
        optimum = max(local_scores[slot].values(), default=_ZERO)
        upper[slot] = tuple(a + b for a, b in zip(optimum, upper[slot + 1], strict=True))
    states = 0

    @lru_cache(maxsize=None)
    def solve(slot, used, history):
        nonlocal states
        states += 1
        if states > _MAX_SEARCH_STATES:
            raise AssignmentLimit("Tool assignment exceeded its bounded search budget")
        if slot == n:
            return _ZERO, ()

        known = dict(zip(relevant[slot], history, strict=True))
        best = None
        for event in (*candidates[slot], -1):
            if event >= 0 and used & (1 << event):
                continue
            conflicts = sum(
                event >= 0 and known[other] >= 0 and (
                    known[other] > event if other_first else event > known[other]
                )
                for other, other_first in links[slot]
            )
            known[slot] = event
            tail, assignment = solve(
                slot + 1, used | (1 << event) if event >= 0 else used,
                tuple(known[index] for index in relevant[slot + 1]),
            )
            local = local_scores[slot].get(event, _ZERO)
            score = (*local[:2], -conflicts, *local[3:])
            score = tuple(a + b for a, b in zip(score, tail, strict=True))
            if best is None or score > best[0]:
                best = score, (event, *assignment)
                if score == upper[slot]:
                    break
        return best

    return solve(0, 0, ())[1]


def match_channel(expected, option, calls, channel, *, complete=True, applicable=True, empty=False):
    actual, conflicting = _evidence(calls or ())
    forbidden = tuple(
        _occurrence(call, index, channel)
        for index, call in enumerate(actual) if call.name in expected.forbidden
    )
    if calls is None or not complete or conflicting or not applicable:
        return ToolChannelResult(
            channel=channel, applicable=applicable, complete=False, forbidden=forbidden, actual_count=len(actual),
            reason="Inconsistent occurrence snapshots" if conflicting else (
                "Tool observation is incomplete" if applicable else "This channel has no selection reference"
            ),
        )

    slots, ids, required, edges = _reference(expected, option, empty)
    if not slots and expected.necessity == "needed" and not empty:
        return ToolChannelResult(
            channel=channel, complete=True, selection_applicable=False, actual_count=len(actual), forbidden=forbidden,
            necessity="correct_tool_needed" if actual else "missing_tool_use",
        )
    forbidden_indices = {index for index, call in enumerate(actual) if call.name in expected.forbidden}
    candidates = [
        {index: _occurrence(call, index, channel, slot, key) for index, call in enumerate(actual)
         if call.name == slot.tool and index not in forbidden_indices}
        for slot, key in zip(slots, ids, strict=True)
    ]
    # The graph has a ten-dispatch budget. Proposals can exceed it, so bound
    # pathological assignment input as well as the solver state count.
    try:
        if slots and len(actual) > 16:
            raise AssignmentLimit("Too many observed calls for bounded tool assignment")
        assigned = _assign(candidates, edges, required)
    except AssignmentLimit as error:
        return ToolChannelResult(
            channel=channel, complete=False, actual_count=len(actual), forbidden=forbidden, reason=str(error),
        )

    matched = tuple(candidates[i][index] for i, index in enumerate(assigned[:required]) if index >= 0)
    missing = tuple(
        OccurrenceResult(name=slots[i].tool, occurrence_id=ids[i], expected_id=ids[i])
        for i, index in enumerate(assigned[:required]) if index < 0
    )
    optional = tuple(
        candidates[i][index] for i, index in enumerate(assigned) if i >= required and index >= 0
    )
    neutral = {item.occurrence_id for item in (*matched, *(item for item in optional if item.arguments_correct))}
    ordered = tuple(
        (ids[a], ids[b]) for a, b in edges if assigned[a] >= 0 and assigned[b] >= 0 and assigned[a] > assigned[b]
    )
    occurrences = tuple(_occurrence(call, index, channel) for index, call in enumerate(actual))
    signatures = tuple((call.name, json.dumps(_arguments(call, channel), sort_keys=True)) for call in actual)
    seen = {signature for info, signature in zip(occurrences, signatures, strict=True)
            if info.occurrence_id in neutral}
    repeated = set()
    unexpected = []
    for info, signature in zip(occurrences, signatures, strict=True):
        if info.occurrence_id not in neutral:
            unexpected.append(info)
            if signature in seen:
                repeated.add(info.occurrence_id)
        seen.add(signature)
    capacity = Counter(slot.tool for slot in slots)
    totals = Counter(call.name for call in actual)
    excess = {name: max(0, count - max(1, capacity[name])) for name, count in totals.items()}
    for item in unexpected:
        if item.occurrence_id in repeated:
            excess[item.name] = max(0, excess[item.name] - 1)
    for item in unexpected:
        if item.occurrence_id not in repeated and excess[item.name]:
            repeated.add(item.occurrence_id)
            excess[item.name] -= 1
    necessity = "none" if empty or expected.no_tools else expected.necessity
    if necessity is None and required:
        necessity = "needed"
    decision = None
    if necessity == "needed":
        decision = "correct_tool_needed" if actual else "missing_tool_use"
    elif necessity == "none":
        decision = "unnecessary_tool_use" if actual else "correct_no_tool"
    trajectory = not ordered and not forbidden and all(item.arguments_correct for item in (*matched, *optional))
    if expected.strategy != "subset":
        trajectory = trajectory and not missing
    if expected.strategy != "superset" or necessity == "none":
        trajectory = trajectory and not unexpected
    return ToolChannelResult(
        channel=channel, complete=True, matched=matched, missing=missing, optional=optional,
        unexpected=tuple(unexpected), forbidden=forbidden,
        repeated=tuple(item.occurrence_id for item in unexpected if item.occurrence_id in repeated),
        ordering_violations=ordered, necessity=decision, actual_count=len(actual), trajectory_satisfied=trajectory,
    )


def _failures(result, *, permits_extras=False):
    reasons = []
    channel = result.channel
    if result.forbidden:
        reasons.append(f"Forbidden {channel}: {', '.join(item.name for item in result.forbidden)}")
    if not result.complete:
        return reasons
    for item in result.missing:
        reasons.append(f"Required {channel} {item.name} ({item.expected_id}) was missing")
    if result.necessity == "missing_tool_use" and not result.missing:
        reasons.append(f"A tool {channel} was needed")
    if result.unexpected and (not permits_extras or result.necessity == "unnecessary_tool_use"):
        names = ", ".join(item.name for item in result.unexpected)
        reasons.append(f"{len(result.unexpected)} unexpected {channel} occurrence(s): {names}")
    for before, after in result.ordering_violations:
        reasons.append(f"Expected {before} before {after} in {channel} order")
    for item in (*result.matched, *result.optional):
        if item.schema_invalid_fields:
            reasons.append(f"{item.name} {channel} has invalid schema fields: {', '.join(item.schema_invalid_fields)}")
        for field in item.arguments:
            if field.status != "passed":
                value = json.dumps(field.observed, ensure_ascii=False) if field.observed_present else "<missing>"
                expected = field.operator if field.operator in {"present", "absent"} else json.dumps(field.expected)
                reasons.append(f"{item.name} {channel} {field.field}: expected {expected}, observed {value}")
    return reasons


def _channels(expected, step, option, pending):
    result = []
    has_selection = bool(expected.required or expected.optional or expected.no_tools or expected.necessity or option)
    for channel, raw in (("proposal", step.proposals if step else None), ("dispatch", step.dispatches if step else None)):
        if channel == "dispatch" and raw is not None:
            raw = tuple(call for call in raw if call.dispatched)
        if step and raw is not None:
            relevant = tuple(call for call in raw if (
                call.step in {None, step.step} and call.phase in {None, step.kind}
            ))
        else:
            relevant = raw
        complete = (
            step is not None and (expected.phase is None or expected.phase == step.kind)
            and getattr(step, f"{channel}_coverage_complete") is not False
        )
        result.append(match_channel(
            expected, option, relevant, channel, complete=complete,
            applicable=has_selection and expected.basis in {None, "both", channel},
            empty=pending and channel == "dispatch",
        ))
    return tuple(result)


def _quality(channels):
    assessed = [result for result in channels if result.applicable and result.complete]
    return (
        len(assessed),
        -sum(len(item.missing) + len(item.unexpected) for item in assessed),
        -sum(len(item.ordering_violations) for item in assessed),
        -sum(not call.arguments_correct for item in assessed for call in (*item.matched, *item.optional)),
        sum(len(item.matched) for item in assessed),
    )


def choose_group(turns, steps):
    """Choose one named reference across all turns in a correlated pattern group."""
    labels = sorted(turns[0].tools.options())

    def score(label):
        return _quality(tuple(
            lane for turn in turns
            for lane in _channels(turn.tools, steps.get(turn.step), turn.tools.options()[label], False)
        ))

    return max(labels, key=score)


def tool_check(expected, step, index, *, pending=False, selected=None):
    name = f"tools.{index}"
    if not (expected.required or expected.optional or expected.alternatives or expected.patterns
            or expected.no_tools or expected.forbidden or expected.necessity):
        return EvaluatorResult(name=name, status="not_applicable", required=False)

    options = expected.options()
    if selected is None:
        path = {key: _channels(expected, step, options[key], pending) for key in sorted(options)}
        selected = max(path, key=lambda key: _quality(path[key]))
        channels = path[selected]
    else:
        channels = _channels(expected, step, options[selected], pending)

    # Legacy required-call annotations gated dispatch success. Expose proposal
    # scores as well, while explicit basis="both" gates both channels.
    legacy_dispatch = expected.basis is None and not (expected.no_tools or expected.necessity == "none" or pending)
    gating = tuple(item for item in channels if item.applicable and (not legacy_dispatch or item.channel == "dispatch"))
    reasons = [reason for lane in gating for reason in _failures(lane, permits_extras=expected.strategy == "superset")]
    for lane in channels:
        if lane not in gating and lane.forbidden:
            reasons.append(f"Forbidden {lane.channel}: {', '.join(item.name for item in lane.forbidden)}")
    incomplete = [lane.reason for lane in gating if not lane.complete]
    # Global forbiddance needs complete proposal and dispatch evidence even when
    # a reference only scores one channel.
    if expected.forbidden and (
        step is None or step.proposals is None or step.dispatches is None
        or step.proposal_coverage_complete is False or step.dispatch_coverage_complete is False
    ):
        incomplete.append("Forbidden-call coverage is incomplete")
    if pending:
        paused = match_channel(expected, options[selected], step.pending if step else None, "proposal")
        if paused.complete:
            reasons.extend(_failures(paused))
        else:
            incomplete.append("Pending approval observation is missing")
    dispatch = channels[1]
    if dispatch in gating:
        failed = [event.name for event in dispatch.matched if event.outcome != "succeeded"]
        if failed:
            reasons.append(f"Required dispatch did not succeed: {', '.join(failed)}")
    return EvaluatorResult(
        name=name, status="failed" if reasons else "not_assessed" if incomplete else "passed",
        expected=expected.model_dump(mode="json", exclude_none=True),
        reason="; ".join(dict.fromkeys(reasons or incomplete)) or None,
        tool_evaluation=ToolEvaluation(
            step=index, phase=step.kind if step else expected.phase, selected_alternative=selected, channels=channels,
        ),
    )
