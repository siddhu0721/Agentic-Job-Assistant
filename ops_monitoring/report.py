"""Report local telemetry without opening application databases."""

import argparse
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, ValidationError

from .events import OperationName
from .metrics import aggregate, read_events


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,63}$")
    metric: Literal[
        "error_rate", "p95_ms", "provider_failure_rate", "watch_failures",
        "mean_input_tokens", "mean_output_tokens", "telemetry_loss", "terminal_coverage",
    ]
    operation: OperationName | None = None
    stage: Literal["model", "tool", "provider", "state_preparation", "state_yielded"] | None = None
    window: str | None = None
    minimum_samples: int = Field(ge=1)
    threshold: FiniteFloat = Field(ge=0)
    severity: Literal["warning", "critical"]


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    rules: tuple[Rule, ...]


def duration(value):
    match = re.fullmatch(r"([1-9][0-9]{0,3})(m|h|d)", value)
    if not match:
        raise ValueError("Window must be a positive duration such as 30m, 1h or 24h")
    amount, unit = match.groups()
    return int(amount) * {"m": 60, "h": 3600, "d": 86400}[unit]


def _rule_metric(rule, window):
    scope = window["overall"]
    if rule.metric == "p95_ms":
        data = scope["stage_latency_ms"][rule.stage] if rule.stage else scope["latency_ms"]
        return data["p95"], data["samples"]
    if rule.metric == "watch_failures":
        return scope["failed"], scope["terminal"]
    if rule.metric == "telemetry_loss":
        health = window["sink_health"]
        return health["dropped"] + health["write_errors"], window["events"] + health["events"]
    if rule.metric.startswith("mean_"):
        data = scope["token_usage"][rule.metric.removeprefix("mean_")]
        return data["mean"], data["samples"]
    data = scope[rule.metric]
    return data["value"], data["samples"]


def make_report(events, parsing, *, window, until, operation=None, rules=(), grace_seconds=300):
    cached = {}

    def collect(seconds, kind):
        key = seconds, kind
        if key not in cached:
            cached[key] = aggregate(events, since=until - timedelta(seconds=seconds), until=until,
                                    operation=kind, grace_seconds=grace_seconds)
        return cached[key]

    result = collect(window, operation)
    findings = []
    for rule in rules:
        scope = "watch" if rule.metric == "watch_failures" else rule.operation
        if operation and scope and scope != operation:
            continue
        if rule.stage and rule.metric != "p95_ms":
            raise ValueError("Stage filters apply only to latency thresholds")
        if rule.metric in {"error_rate", "provider_failure_rate", "terminal_coverage"} and not 0 <= rule.threshold <= 1:
            raise ValueError("Rate thresholds must be between zero and one")
        seconds = duration(rule.window) if rule.window else window
        value, samples = _rule_metric(rule, collect(seconds, scope or operation))
        has_breach = value is not None and (value < rule.threshold if rule.metric == "terminal_coverage"
                                             else value > rule.threshold)
        status = ("insufficient_data" if value is None or samples < rule.minimum_samples else
                  rule.severity if has_breach else "healthy")
        findings.append({
            "id": rule.id, "status": status, "operation": scope or operation, "metric": rule.metric,
            "stage": rule.stage, "threshold": rule.threshold, "value": value, "samples": samples,
            "minimum_samples": rule.minimum_samples, "window_seconds": seconds,
        })
    if any(parsing.get(key, 0) for key in ("malformed", "unreadable", "conflicting_event_ids")):
        findings.append({"id": "telemetry-parse-coverage", "status": "warning", "detail": "Retained telemetry is incomplete"})
    present = {item["status"] for item in findings}
    status = next((value for value in ("critical", "warning", "insufficient_data") if value in present), None)
    if status is None:
        measured = result["events"] and result["overall"]["terminal"] and findings
        status = "healthy" if measured else "insufficient_data"
    return {**result, "status": status, "parsing": parsing, "threshold_findings": findings}


def terminal_summary(report):
    scope = report["overall"]
    latency = scope["latency_ms"]
    lines = [
        f"Local telemetry | {report['since']} to {report['until']} | {report['status']}",
        f"Accepted {scope['accepted']} | completed {scope['completed']} | failed {scope['failed']} | "
        f"awaiting approval {scope['awaiting_approval']} | incomplete or unknown {scope['incomplete_or_unknown']}",
        f"Terminal carry-in {scope['carry_in_terminal']} | terminal without start {scope['terminal_without_accept']} | "
        f"stream disconnects {scope['stream_disconnects']}",
        f"Error rate {scope['error_rate']['numerator']}/{scope['error_rate']['samples']} | "
        f"model attempts {scope['model_invocations']} | tool dispatches {scope['tool_dispatches']}",
        f"Latency P95 {latency['p95'] if latency['samples'] else 'unavailable'} ms (n={latency['samples']}) | "
        f"read {report['parsing']['files']} files, {report['parsing']['malformed']} malformed records",
    ]
    if scope["auth_events"]:
        lines.append("Authentication | " + " | ".join(f"{kind}: {count}" for kind, count in scope["auth_events"].items()))
    for finding in report["threshold_findings"]:
        lines.append(f"  {finding['id']} [{finding['status']}]"
                     + (f" {finding['value']} (n={finding['samples']})" if "samples" in finding else ""))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=os.getenv("JOB_AGENT_TELEMETRY_DIR"))
    parser.add_argument("--window", default="1h")
    parser.add_argument("--operation", choices=("chat", "approval", "search", "watch", "auth"))
    parser.add_argument("--thresholds", type=Path)
    parser.add_argument("--grace-seconds", type=int, default=300)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--fail-on", choices=("warning", "critical", "insufficient_data"))
    args = parser.parse_args(argv)
    try:
        if args.directory is None or args.grace_seconds < 0:
            raise ValueError("Set JOB_AGENT_TELEMETRY_DIR or --directory and use a nonnegative grace")
        rules = Rules.model_validate_json(args.thresholds.read_bytes()).rules if args.thresholds else ()
        if len({rule.id for rule in rules}) != len(rules):
            raise ValueError("Threshold IDs must be unique")
        window = duration(args.window)
        events, parsing = read_events(args.directory)
        report = make_report(events, parsing, window=window, until=datetime.now(timezone.utc),
                             operation=args.operation, rules=rules, grace_seconds=args.grace_seconds)
    except (ValueError, ValidationError, OSError):
        parser.exit(2, "Invalid monitoring directory, window, grace or threshold configuration.\n")
    print(json.dumps(report, indent=2) if args.json else terminal_summary(report))
    return int(args.fail_on == report["status"] or args.fail_on == "warning" and report["status"] == "critical")


if __name__ == "__main__":
    raise SystemExit(main())
