import json
import logging
from contextlib import contextmanager
from contextvars import ContextVar

from enum import Enum
from uuid import uuid4
from time import perf_counter
from dataclasses import dataclass, field

from langsmith import tracing_context

from ops_monitoring import sink

logger = logging.getLogger("job_agent.telemetry")
_active_operation = ContextVar("telemetry_operation", default=None)


class OperationKind(str, Enum):
    CHAT = "chat"
    APPROVAL = "approval"
    SEARCH = "search"
    WATCH = "watch"


class Stage(str, Enum):
    ACCEPTED = "accepted"
    WORKER_STARTED = "worker_started"
    GRAPH_STARTED = "graph_started"
    GRAPH_RETURNED = "graph_returned"
    FINAL_STATE_READY = "final_state_ready"
    STATE_YIELDED = "state_yielded"
    STREAM_FINALIZED = "stream_finalized"
    DISCOVERY_STARTED = "discovery_started"
    DISCOVERY_FINISHED = "discovery_finished"
    FAILED = "failed"


@dataclass(frozen=True)
class Operation:

    kind: OperationKind

    operation_id: str = field(
        default_factory=lambda: str(uuid4())
    )

    started_at: float = field(
        default_factory=perf_counter
    )

    def mark(self, stage: Stage) -> None:

        payload = {
            "operation_id": self.operation_id,
            "operation": self.kind.value,
            "stage": stage.value,
            "elapsed_ms": round(
                (perf_counter() - self.started_at) * 1000,
                2,
            ),
        }

        logger.info(json.dumps(payload))
        if sink.enabled():
            sink.emit(operation_id=self.operation_id, operation=self.kind.value, stage=stage.value,
                      elapsed_ms=payload["elapsed_ms"])

    def record(self, stage, outcome=None, *, started=None, **fields):
        if sink.enabled():
            elapsed = (perf_counter() - started) * 1000 if started is not None else None
            sink.emit(
                operation_id=self.operation_id, operation=self.kind.value, stage=stage,
                outcome=outcome, elapsed_ms=elapsed, **fields,
            )

    def finish(self, outcome):
        self.record("terminal", outcome, started=self.started_at)

    @contextmanager
    def execution(self):
        token = _active_operation.set(self)
        try:
            with tracing_context(enabled=False):
                yield
        except Exception as error:
            status = getattr(error, "status_code", None)
            self.finish("rejected" if isinstance(status, int) and 400 <= status < 500 else "failed")
            raise
        finally:
            _active_operation.reset(token)


def sample(stage, outcome, *, started=None, **fields):
    operation = _active_operation.get()
    if operation is not None:
        operation.record(stage, outcome, started=started, **fields)


def record_auth_event(event):
    if sink.enabled():
        sink.emit(operation_id=str(uuid4()), operation="auth", stage="auth_event", auth_event=event)


def invoke_model(invoke, value, *, category):
    started = perf_counter()
    try:
        response = invoke(value)
    except Exception:
        sample("model", "failed", started=started, category=category)
        raise
    usage = getattr(response, "usage_metadata", None) or {}
    sample(
        "model", "completed", started=started, category=category,
        **{key: usage[key] for key in ("input_tokens", "output_tokens") if type(usage.get(key)) is int and usage[key] >= 0},
    )
    return response


def build_trace_config(
    existing_config: dict,
    operation: Operation,
) -> dict:

    return {
        **existing_config,

        "run_name": f"job-agent.{operation.kind.value}",

        "tags": [
            *(existing_config.get("tags") or []),
            "job-search-agent",
            operation.kind.value,
        ],

        "metadata": {
            **(existing_config.get("metadata") or {}),
            "operation_id": operation.operation_id,
            "operation_kind": operation.kind.value,
            "app_version": "v10",
        },
    }
