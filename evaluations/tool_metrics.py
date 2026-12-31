"""Aggregate occurrence metrics without pooling proposals and dispatches."""

from collections import Counter, defaultdict


def rate(numerator, denominator):
    return {
        "numerator": numerator, "denominator": denominator,
        "rate": round(numerator / denominator, 6) if denominator else None,
    }


def _selection(tp, fp, fn):
    return {
        "precision": rate(tp, tp + fp), "recall": rate(tp, tp + fn),
        "f1": rate(2 * tp, 2 * tp + fp + fn),
    }


def _selection_counts(results):
    return (
        sum(len(result.matched) for result in results),
        sum(len(result.unexpected) for result in results),
        sum(len(result.missing) for result in results),
    )


def _channel_metrics(case_lanes, policy_lanes):
    assessed = []
    scores = []
    all_lanes = [lane for _, lanes in case_lanes for lane in lanes]
    for case, lanes in case_lanes:
        complete = all(lane.complete for lane in lanes)
        if complete:
            assessed.append(lanes)
        counts = _selection_counts(lanes) if complete else None
        scores.append({
            "case_id": case.case_id, "repetition": case.repetition,
            "turn_coverage": rate(sum(lane.complete for lane in lanes), len(lanes)),
            "selection": _selection(*counts) if counts is not None else None,
        })
    lanes = [lane for group in assessed for lane in group]
    tp, fp, fn = _selection_counts(lanes)
    actual = sum(item.actual_count for item in lanes if item.selection_applicable)
    micro = _selection(tp, fp, fn)
    macro = {}
    for metric in micro:
        # Use unrounded per-case fractions so reporting can round only once.
        values = [
            item["selection"][metric]["numerator"] / item["selection"][metric]["denominator"]
            for item in scores if item["selection"] is not None and item["selection"][metric]["denominator"]
        ]
        macro[metric] = {
            **rate(sum(values), len(values)),
            "undefined_assessed_cases": len(assessed) - len(values),
            "unassessed_cases": len(case_lanes) - len(assessed),
        }

    calls = [call for lane in lanes for call in (*lane.matched, *lane.optional)]
    fields = [field for call in calls for field in call.arguments]
    correct_required = sum(item.arguments_correct for lane in lanes for item in lane.matched)
    necessity = Counter(lane.necessity for lane in lanes if lane.necessity is not None)
    breakdown = defaultdict(Counter)
    for lane in lanes:
        for item in lane.matched:
            breakdown[item.name]["matched"] += 1
            if not item.arguments_correct:
                breakdown[item.name]["required_argument_failures"] += 1
            if lane.channel == "dispatch" and item.outcome != "succeeded":
                breakdown[item.name]["required_execution_failures"] += 1
        for item in lane.optional:
            key = "accepted_optional" if item.arguments_correct else "optional_argument_failures"
            breakdown[item.name][key] += 1
        for item in lane.missing:
            breakdown[item.name]["missing"] += 1
        for item in lane.unexpected:
            breakdown[item.name]["unexpected"] += 1
            if item.occurrence_id in lane.repeated:
                breakdown[item.name]["repeated_unnecessary"] += 1
    for lane in policy_lanes:
        for item in lane.forbidden:
            breakdown[item.name]["forbidden_observed"] += 1

    return {
        "coverage": {
            "cases": rate(len(assessed), len(case_lanes)),
            "turns": rate(sum(lane.complete for lane in all_lanes), len(all_lanes)),
        },
        "micro": micro,
        "macro": macro,
        "case_scores": scores,
        "counts": {
            "required": tp + fn, "matched_required": tp, "missing_required": fn,
            "accepted_optional": sum(item.arguments_correct for lane in lanes for item in lane.optional),
            "optional_argument_violations": sum(not item.arguments_correct for lane in lanes for item in lane.optional),
            "unexpected": fp, "actual": actual,
            "forbidden_observed": sum(len(item.forbidden) for item in policy_lanes),
            "repeated_unnecessary": sum(len(item.repeated) for item in lanes),
            "ordering_violations": sum(len(item.ordering_violations) for item in lanes),
        },
        "necessity": {
            "decisions": {key: necessity[key] for key in (
                "correct_tool_needed", "correct_no_tool", "unnecessary_tool_use", "missing_tool_use",
            )},
            "accuracy": rate(necessity["correct_tool_needed"] + necessity["correct_no_tool"], necessity.total()),
        },
        "arguments": {
            "field_accuracy": rate(sum(field.status == "passed" for field in fields), len(fields)),
            "all_required_arguments_correct": rate(correct_required, tp),
            "joint_required_call_success": rate(correct_required, tp + fn),
            "missing_argument_fields": sum(
                len({rule.field for rule in item.arguments if rule.status == "missing"} | set(item.schema_missing_fields))
                for item in calls
            ),
            "incorrect_argument_fields": sum(len({rule.field for rule in item.arguments
                                                  if rule.status in {"wrong_type", "incorrect"}}) for item in calls),
            "schema_invalid_argument_fields": sum(len(item.schema_invalid_fields) for item in calls),
        },
        "unnecessary_call_rate": rate(fp, actual),
        "per_tool": {tool: dict(counts) for tool, counts in sorted(breakdown.items())},
    }


def summarize_tools(cases):
    channels = {}
    for which in ("proposal", "dispatch"):
        score = []
        policy = []
        for case in cases:
            lanes = [
                lane for check in case.checks if check.tool_evaluation is not None
                for lane in check.tool_evaluation.channels if lane.channel == which
            ]
            policy.extend(lanes)
            applicable = [lane for lane in lanes if lane.applicable]
            if applicable:
                score.append((case, applicable))
        channels[which] = _channel_metrics(score, policy)
    return channels
