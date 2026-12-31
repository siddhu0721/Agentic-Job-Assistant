import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from pydantic import ValidationError

from api.main import create_app
from conftest import sign_in
from observability import Operation, OperationKind, Stage
from ops_monitoring.events import TelemetryEvent
from ops_monitoring.metrics import aggregate, distribution, read_events
from ops_monitoring.report import Rule, main, make_report
from ops_monitoring.sink import TelemetrySink, writer_lifespan
from settings import FRONTEND_ORIGIN
from test_chat_api import FakeChatModel


NOW = datetime(2026, 12, 31, 10, tzinfo=timezone.utc)


def event(stage, identity=None, *, seconds=-10, operation="chat", **fields):
    return TelemetryEvent(
        stage=stage, operation_id=identity or uuid4(), operation=operation,
        at=NOW + timedelta(seconds=seconds), **fields,
    )


def test_strict_event_fields_drop_private_input_and_invalid_counts():
    with pytest.raises(ValidationError):
        event("terminal", outcome="completed", email="user@example.com")
    with pytest.raises(ValidationError):
        event("model", outcome="completed", input_tokens=True)
    with pytest.raises(ValidationError):
        event("terminal", outcome="successful_http_200")
    assert "operation_id" in event("accepted").model_dump_json()


def test_operation_window_terminal_states_duplicates_and_provider_samples():
    completed, pending, failed, unresolved, conflict, carry, carry_open = [uuid4() for _ in range(7)]
    timeline = [
        *(event("accepted", item) for item in (completed, pending, failed, unresolved, conflict)),
        event("accepted", carry, seconds=-1000),
        event("accepted", carry_open, seconds=-1000),
        event("graph_started", carry_open),
        event("terminal", carry, outcome="completed", elapsed_ms=1000),
        event("terminal", completed, outcome="completed", elapsed_ms=200),
        event("terminal", completed, outcome="completed", elapsed_ms=201, seconds=-9),
        event("terminal", pending, outcome="awaiting_approval"),
        event("terminal", failed, outcome="failed", elapsed_ms=20),
        event("client_disconnected", completed, outcome="disconnected"),
        event("terminal", conflict, outcome="completed"),
        event("terminal", conflict, outcome="failed"),
        event("state_yielded", unresolved, elapsed_ms=1),
        event("provider", completed, outcome="empty", category="lever"),
        event("provider", completed, outcome="failed", category="greenhouse"),
        event("cache", completed, outcome="hit"), event("cache", completed, outcome="miss"),
        event("model", completed, outcome="completed", category="agent_model"),
    ]
    report = aggregate(timeline, since=NOW - timedelta(seconds=600), until=NOW, grace_seconds=30)
    scope = report["overall"]
    assert scope["accepted"] == 5
    assert scope["completed"] == 2 and scope["failed"] == 1 and scope["carry_in_terminal"] == 1
    assert scope["awaiting_approval"] == 1 and scope["stream_disconnects"] == 1
    assert scope["incomplete_or_unknown"] == 3 and scope["recent_unresolved"] == scope["carry_in_unresolved"] == 1
    assert scope["conflicting_terminal"] == 1 and scope["terminal_coverage"]["samples"] == 5
    assert scope["error_rate"]["value"] == pytest.approx(1 / 3)
    assert scope["provider_failure_rate"]["value"] == 0.5
    assert scope["provider_empty"] == 1 and scope["cache_hit_rate"]["value"] == 0.5
    assert scope["token_usage"]["input_tokens"]["total"] is None
    assert scope["latency_ms"]["p95"] == 1000
    assert distribution([1, 2, 3, 4, 5]) == {"samples": 5, "mean": 3, "p50": 3, "p90": 5, "p95": 5, "p99": 5, "max": 5}


def test_rotated_files_malformed_and_duplicate_events(tmp_path):
    writer = TelemetrySink(tmp_path, "api", max_bytes=310, backups=3)
    identity = uuid4()
    first = event("accepted", identity)
    terminal = event("terminal", identity, outcome="completed", elapsed_ms=200)
    for item in (first, terminal, terminal):
        writer.offer(item)
    writer.close()
    assert len(list(tmp_path.glob("*.jsonl.*"))) >= 1
    with writer.path.open("ab") as output:
        output.write(b'{"sensitive_extra":"reject"}\n' + b"X" * 18000 + b"\n")
    (tmp_path / "user.sqlite3").write_text("never read", encoding="utf-8")
    events, parsing = read_events(tmp_path)
    assert len(events) == 2
    assert parsing["malformed"] == 2 and parsing["duplicates"] == 1
    assert parsing["files"] == len(list(tmp_path.glob("*.jsonl*")))


def test_threshold_minimum_samples_missing_telemetry_and_negative_control(tmp_path, capsys):
    identity = uuid4()
    records = [
        event("accepted", identity, operation="watch"),
        event("terminal", identity, operation="watch", outcome="failed", elapsed_ms=5000),
    ]
    rules = (
        Rule(id="watch-failure", metric="watch_failures", minimum_samples=1, threshold=0, severity="critical", window="24h"),
        Rule(id="token-check", metric="mean_output_tokens", minimum_samples=5, threshold=100, severity="warning"),
        Rule(id="latency", metric="p95_ms", minimum_samples=1, threshold=10, severity="warning"),
    )
    report = make_report(records, {}, window=3600, until=NOW, rules=rules)
    assert report["status"] == "critical"
    assert [item["status"] for item in report["threshold_findings"]] == ["critical", "insufficient_data", "warning"]
    assert report["threshold_findings"][0]["window_seconds"] == 86400
    empty = make_report([], {}, window=3600, until=NOW, rules=rules)
    assert empty["status"] == "insufficient_data"
    assert main(["--directory", str(tmp_path), "--json", "--fail-on", "insufficient_data"]) == 1
    assert json.loads(capsys.readouterr().out)["overall"]["error_rate"]["value"] is None


def test_real_stream_and_approval_emit_separate_operations_without_payloads(tmp_path):
    class Model(FakeChatModel):
        def invoke(self, messages):
            result = super().invoke(messages)
            return result.model_copy(update={"usage_metadata": {"input_tokens": 4, "output_tokens": 2, "total_tokens": 6}})

    data, telemetry = tmp_path / "store", tmp_path / "telemetry"
    app = create_app(data_dir=data, model_factory=Model, telemetry_dir=telemetry)
    with TestClient(app, base_url="https://testserver", headers={"Origin": FRONTEND_ORIGIN}) as client:
        sign_in(client, "pii-marker@example.com")
        pending = client.post("/chat", json={"message": "Track this job"}).json()
        assert pending["status"] == "awaiting_approval"
        approval = pending["approval"]
        result = client.post(f"/chat/{pending['thread_id']}/approve", json={
            "interrupt_id": approval["interrupt_id"], "checkpoint_id": approval["checkpoint_id"],
            "decisions": {"track-1": True},
        })
        assert result.status_code == 200 and result.json()["status"] == "ready"
        stream = client.post("/chat/stream", json={"message": "local-content-marker"})
        assert stream.status_code == 200 and "event: state" in stream.text
    events, parsing = read_events(telemetry)
    assert parsing["malformed"] == 0
    terminal = [(item.operation, item.outcome) for item in events if item.stage == "terminal"]
    assert terminal == [("chat", "awaiting_approval"), ("approval", "completed"), ("chat", "completed")]
    assert sum(item.stage == "tool" for item in events) == 1
    assert sum(item.stage == "model" and item.input_tokens == 4 for item in events) == 3
    assert any(item.stage == "state_yielded" for item in events)
    raw = "".join(path.read_text(encoding="utf-8") for path in telemetry.iterdir())
    assert all(value not in raw for value in ("pii-marker", "local-content-marker", "track-1", pending["thread_id"]))


def test_writer_failure_is_best_effort(tmp_path, caplog):
    path = tmp_path / "invalid-directory"
    path.write_text("cannot create a directory here", encoding="utf-8")
    app = create_app(data_dir=tmp_path / "store", model_factory=FakeChatModel, telemetry_dir=path)
    with TestClient(app, base_url="https://testserver", headers={"Origin": FRONTEND_ORIGIN}) as client:
        sign_in(client, "offline@example.com")
        assert client.post("/chat", json={"message": "hello"}).json()["status"] == "ready"
    assert "Local telemetry write failed" in caplog.text


def test_watch_terminal_classifies_errors_without_logging_payload(tmp_path):
    with writer_lifespan("watch", tmp_path, use_environment=False):
        operation = Operation(OperationKind.WATCH)
        operation.mark(Stage.ACCEPTED)
        with pytest.raises(RuntimeError):
            with operation.execution():
                raise RuntimeError("do-not-export-exception")
    events, parsing = read_events(tmp_path)
    assert parsing["files"] == 1
    assert [(item.stage, item.outcome) for item in events] == [("accepted", None), ("terminal", "failed")]
    assert "do-not-export-exception" not in next(tmp_path.iterdir()).read_text(encoding="utf-8")
