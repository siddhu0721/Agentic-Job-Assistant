"""Read dedicated telemetry logs and calculate windowed operational metrics."""

import math
import re
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

from pydantic import ValidationError

from .events import TelemetryEvent
from .sink import FILE_PATTERN


STAGES = ("model", "tool", "provider", "state_preparation", "state_yielded")
COMPLETED = {"completed", "empty", "partial"}
MAX_LINE_BYTES = 16384


def read_events(directory):
    findings = Counter(files=0, records=0, duplicates=0, conflicting_event_ids=0, malformed=0, unreadable=0)
    seen, conflicts = {}, set()
    try:
        candidates = list(Path(directory).iterdir())
    except FileNotFoundError:
        return (), dict(findings)
    except OSError:
        findings["unreadable"] += 1
        return (), dict(findings)
    for file in candidates:
        if not re.fullmatch(FILE_PATTERN, file.name) or file.is_symlink():
            continue
        try:
            if not file.is_file():
                continue
            findings["files"] += 1
            with file.open("rb") as source:
                for raw in iter(lambda: source.readline(MAX_LINE_BYTES + 1), b""):
                    findings["records"] += 1
                    if len(raw) > MAX_LINE_BYTES:
                        findings["malformed"] += 1
                        while raw and not raw.endswith(b"\n"):
                            raw = source.readline(MAX_LINE_BYTES + 1)
                        continue
                    try:
                        if not raw.endswith(b"\n"):
                            raise ValueError("partial record")
                        event = TelemetryEvent.model_validate_json(raw)
                    except (ValidationError, ValueError):
                        findings["malformed"] += 1
                        continue
                    previous = seen.setdefault(event.event_id, event)
                    if previous is not event:
                        findings["duplicates"] += 1
                        if previous != event:
                            conflicts.add(event.event_id)
        except OSError:
            findings["unreadable"] += 1
    findings["conflicting_event_ids"] = len(conflicts)
    return tuple(event for identity, event in seen.items() if identity not in conflicts), dict(findings)


def distribution(values):
    ordered = sorted(values)
    count = len(ordered)
    return {
        "samples": count,
        "mean": sum(ordered) / count if count else None,
        **{f"p{factor}": ordered[math.ceil(count * factor / 100) - 1] if count else None
           for factor in (50, 90, 95, 99)},
        "max": ordered[-1] if count else None,
    }


def rate(numerator, denominator):
    return {"value": numerator / denominator if denominator else None,
            "numerator": numerator, "samples": denominator}


def _operations(events, since, until, grace_seconds):
    by_id = defaultdict(list)
    for event in events:
        by_id[event.operation_id].append(event)
    counts = Counter()
    latency = []
    disconnects = set()
    for operation_id, timeline in by_id.items():
        accepts = [event.at for event in timeline if event.stage == "accepted"]
        accepted = min(accepts, default=None)
        terminals = [event for event in timeline if event.stage == "terminal"]
        inside = [event for event in terminals if since <= event.at < until]
        accepted_now = accepted is not None and since <= accepted < until
        counts["accepted"] += accepted_now
        if any(event.stage == "client_disconnected" and since <= event.at < until for event in timeline):
            disconnects.add(operation_id)
        if len({event.outcome for event in terminals}) > 1:
            counts["conflicting_terminal"] += bool(accepted_now or inside)
            continue
        if not terminals and accepted_now:
            key = "recent_unresolved" if until - accepted < timedelta(seconds=grace_seconds) else "older_unresolved"
            counts[key] += 1
            continue
        if not terminals and accepted is not None and accepted < since and any(event.at >= since for event in timeline):
            counts["carry_in_unresolved"] += 1
        # Use the first confirmed terminal for duplicate notifications across window boundaries.
        terminal = min(terminals, key=lambda event: event.at, default=None)
        if terminal is None or not since <= terminal.at < until:
            continue
        counts[terminal.outcome] += 1
        counts["terminal"] += 1
        counts["carry_in_terminal"] += accepted is not None and accepted < since
        counts["terminal_without_accept"] += accepted is None
        counts["accepted_with_terminal"] += accepted_now
        if terminal.elapsed_ms is not None:
            latency.append(terminal.elapsed_ms)
    normal = sum(counts[outcome] for outcome in COMPLETED)
    failed = counts["failed"]
    return {
        "accepted": counts["accepted"], "terminal": counts["terminal"],
        "completed": normal, "failed": failed, "awaiting_approval": counts["awaiting_approval"],
        "outcomes": {name: counts[name] for name in
                     ("completed", "empty", "partial", "failed", "awaiting_approval", "rejected", "deferred",
                      "skipped", "incomplete")},
        "carry_in_terminal": counts["carry_in_terminal"], "terminal_without_accept": counts["terminal_without_accept"],
        "carry_in_unresolved": counts["carry_in_unresolved"],
        "recent_unresolved": counts["recent_unresolved"], "older_unresolved": counts["older_unresolved"],
        "conflicting_terminal": counts["conflicting_terminal"], "stream_disconnects": len(disconnects),
        "incomplete_or_unknown": sum(counts[key] for key in
                                     ("incomplete", "conflicting_terminal", "recent_unresolved", "older_unresolved",
                                      "carry_in_unresolved")),
        "completion_rate": rate(normal, normal + failed), "error_rate": rate(failed, normal + failed),
        "terminal_coverage": rate(counts["accepted_with_terminal"], counts["accepted"]),
        "latency_ms": distribution(latency),
    }


def _samples(events):
    stages = {stage: [event for event in events if event.stage == stage] for stage in (*STAGES, "cache")}
    models, providers, tools = (stages[name] for name in ("model", "provider", "tool"))
    token_usage = {}
    for field in ("input_tokens", "output_tokens"):
        values = [getattr(event, field) for event in models if getattr(event, field) is not None]
        token_usage[field] = {
            "total": sum(values) if values else None, "samples": len(values),
            "mean": sum(values) / len(values) if values else None,
            "invocations": len(models),
        }
    return {
        "auth_events": dict(sorted(Counter(event.auth_event for event in events if event.auth_event).items())),
        "model_invocations": len(models), "model_failures": sum(event.outcome == "failed" for event in models),
        "tool_dispatches": len(tools), "tool_failures": sum(event.outcome == "failed" for event in tools),
        "provider_calls": len(providers), "provider_empty": sum(event.outcome == "empty" for event in providers),
        "provider_failure_rate": rate(sum(event.outcome == "failed" for event in providers), len(providers)),
        "providers": {
            category: rate(sum(event.category == category and event.outcome == "failed" for event in providers),
                           sum(event.category == category for event in providers))
            for category in sorted({event.category for event in providers if event.category})
        },
        "cache_hit_rate": rate(sum(event.outcome == "hit" for event in stages["cache"]), len(stages["cache"])),
        "token_usage": token_usage,
        "stage_latency_ms": {
            stage: distribution(event.elapsed_ms for event in stages[stage] if event.elapsed_ms is not None)
            for stage in STAGES
        },
    }


def aggregate(events, *, since, until, operation=None, grace_seconds=300):
    """Join terminal events to starts from retained history, with [since, until) membership."""
    by_kind = defaultdict(list)
    in_window = defaultdict(list)
    health = []
    for event in events:
        if event.at >= until:
            continue
        if event.stage == "sink_health":
            if event.at >= since:
                health.append(event)
        elif operation is None or event.operation == operation:
            by_kind[event.operation].append(event)
            if event.at >= since:
                in_window[event.operation].append(event)
    all_retained = [event for rows in by_kind.values() for event in rows]
    all_recent = [event for rows in in_window.values() for event in rows]
    return {
        "since": since.isoformat(), "until": until.isoformat(), "operation_filter": operation,
        "events": len(all_recent), "retained_before_window": len(all_retained) - len(all_recent),
        "sink_health": {"events": len(health), "dropped": sum(event.dropped or 0 for event in health),
                        "write_errors": sum(event.write_errors or 0 for event in health)},
        "overall": {**_operations(all_retained, since, until, grace_seconds), **_samples(all_recent)},
        "by_operation": {
            kind: {**_operations(by_kind[kind], since, until, grace_seconds), **_samples(in_window[kind])}
            for kind in ((operation,) if operation else ("chat", "approval", "search", "watch", "auth"))
        },
    }
