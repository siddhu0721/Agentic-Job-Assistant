"""Worker-only observation and fault boundaries around the existing application."""

import asyncio
from collections import Counter
from contextlib import closing
from threading import Lock
from time import perf_counter
from unittest.mock import patch

from .workflow_types import Event, StepTrajectory


class WorkflowTrace:
    def __init__(self, scenario, providers, stack):
        self.case_id = scenario.case_id
        self.faults = Counter({(f.step, f.kind, f.tool): f.times for f in scenario.input.faults})
        self.identities = {}
        self.seq = 0
        self.step = 0
        self.lock = Lock()
        self.links = {str(job.application_link): alias for alias, job in providers.jobs.items()}
        self.listings = {
            (job.source, job.source_job_id, str(job.application_link)): alias
            for alias, job in providers.jobs.items()
        }
        self.install(providers, stack)

    def begin(self, step, actor, thread):
        self.step, self.phase, self.actor, self.thread = step.step, step.kind, actor, thread
        self.events = []
        self.durations = Counter()
        self.last_model_failed = False
        self.operation = None

    def alias(self, kind, raw):
        if raw is None:
            return None
        return self.identities.setdefault((kind, raw), f"{kind}-{len(self.identities) + 1}")

    def emit(self, kind, *, call_id=None, checkpoint=None, interrupt=None, cause=None, **data):
        if not self.step:
            return None
        with self.lock:
            self.seq += 1
            event = Event(
                id=f"event-{self.seq}", case_id=self.case_id, kind=kind, sequence=self.seq, step=self.step,
                actor=self.actor, thread=self.thread, phase=self.phase, operation=self.operation,
                call_id=call_id, checkpoint=checkpoint, interrupt=interrupt, caused_by=cause, data=data,
            )
            self.events.append(event)
        return event.id

    def time(self, stage, start):
        if self.step:
            self.durations[stage] += perf_counter() - start

    def inject(self, kind, tool=None):
        key = (self.step, kind, tool)
        if self.faults[key] > 0:
            self.faults[key] -= 1
            self.emit("fault_injected", fault=kind, tool=tool)
            if kind == "model_timeout":
                raise TimeoutError("Controlled model timeout")
            raise RuntimeError(f"Controlled {kind} failure")

    def finish(self, complete, active_seconds):
        result = StepTrajectory(
            events=tuple(self.events), complete=complete, active_seconds=active_seconds,
            stage_seconds=dict(self.durations),
        )
        self.step = 0
        return result

    def factory(self, factory):
        return lambda: ObservedModel(factory(), self)

    def install(self, providers, stack):
        import graph_agent
        import tools
        from api import agent_service
        from database import get_connection
        import discovery_tool
        from observability import Operation, Stage

        mark = Operation.mark
        def traced_mark(operation, stage):
            if self.step and operation.kind.value in {"chat", "approval"}:
                self.operation = self.alias("operation", operation.operation_id)
                if stage == Stage.ACCEPTED:
                    self.emit("request_accepted", request=operation.kind.value)
            return mark(operation, stage)

        validate = agent_service.validate_approval
        def traced_approval(pending, request):
            try:
                result = validate(pending, request)
            except Exception:
                self.emit("approval_validation_failed", boundary="request_binding")
                raise
            references = {
                "checkpoint": self.alias("checkpoint", pending.checkpoint_id),
                "interrupt": self.alias("interrupt", pending.interrupt_id),
            }
            validated = self.emit("approval_validated", **references)
            for call_id, accepted in request.decisions.items():
                self.emit("approval_accepted" if accepted else "approval_rejected",
                          call_id=call_id, cause=validated, **references)
            return result

        execute_graph = graph_agent.execute_graph
        def traced_graph(graph, graph_input, config, **kwargs):
            def failed(error):
                message = str(error)
                if type(error).__name__ == "GraphRecursionError" or message in {
                    "Model execution limit reached", "Tool execution limit reached",
                }:
                    self.emit("execution_limit", limit=message if type(error).__name__ != "GraphRecursionError" else "recursion")
                self.emit("execution_failed", error_type=type(error).__name__, boundary="graph")

            if isinstance(graph_input, graph_agent.Command):
                self.emit("graph_resumed", source="approval")
            start = perf_counter()
            if kwargs.get("stream"):
                def iterate():
                    try:
                        with closing(execute_graph(graph, graph_input, config, **kwargs)) as parts:
                            yield from parts
                    except Exception as error:
                        failed(error)
                        raise
                    finally:
                        self.time("graph", start)
                return iterate()
            try:
                return execute_graph(graph, graph_input, config, **kwargs)
            except Exception as error:
                failed(error)
                raise
            finally:
                self.time("graph", start)

        write = tools.execute_write_once
        def traced_write(action, args, operation_id=None, *, db_path):
            def existing():
                with get_connection(db_path) as connection:
                    return connection.execute(
                        "SELECT 1 FROM tool_executions WHERE operation_id = ?", (operation_id,),
                    ).fetchone() is not None
            previous = existing()
            result = write(action, args, operation_id, db_path=db_path)
            if operation_id and existing():
                self.emit(
                    "ledger_reused" if previous else "mutation_committed", action=action,
                    call_id=operation_id.partition(":")[2], ledger=self.alias("ledger", operation_id),
                    application_id=result["id"], job=self.links.get(result.get("application_link")),
                    company=result["company"], role=result["role"],
                )
            return result

        search = discovery_tool.search_jobs
        def traced_search(*args, **kwargs):
            self.emit("search_effective", **kwargs["criteria"].model_dump(mode="json"))
            start = perf_counter()
            try:
                return search(*args, **kwargs)
            finally:
                self.time("search", start)

        stack.enter_context(patch.object(Operation, "mark", traced_mark))
        stack.enter_context(patch.object(agent_service, "validate_approval", traced_approval))
        stack.enter_context(patch.object(graph_agent, "execute_graph", traced_graph))
        stack.enter_context(patch.object(tools, "execute_write_once", traced_write))
        stack.enter_context(patch.object(discovery_tool, "search_jobs", traced_search))
        providers.on_result = lambda result: self.emit("provider_outcome", **result.model_dump(mode="json"))


class ObservedModel:
    def __init__(self, model, trace):
        self.model, self.trace = model, trace

    def bind_tools(self, tools):
        return ObservedModel(self.model.bind_tools(tools), self.trace)

    def invoke(self, messages):
        trace = self.trace
        if not trace.step:
            return self.model.invoke(messages)
        if trace.last_model_failed:
            trace.emit("model_retry")
        invoked = trace.emit("model_invoked")
        start = perf_counter()
        try:
            trace.inject("model_timeout")
            trace.inject("model_error")
            response = self.model.invoke(messages)
        except Exception as error:
            trace.last_model_failed = True
            trace.emit("model_failed", cause=invoked, error_type=type(error).__name__)
            raise
        finally:
            trace.time("model", start)
        trace.last_model_failed = False
        usage = response.usage_metadata or {}
        finished = trace.emit("model_finished", cause=invoked, input_tokens=usage.get("input_tokens"),
                              output_tokens=usage.get("output_tokens"))
        for call in response.tool_calls:
            trace.emit("tool_proposed", call_id=call["id"], tool=call["name"], cause=finished,
                       arguments={key: value for key, value in call["args"].items() if key != "operation_id"})
        return response


def interrupt_delivery(sandbox, client, thread_id, message, trace):
    """Send a real authenticated ASGI stream request and drop its terminal SSE frame."""
    from starlette.requests import ClientDisconnect

    request = client.build_request("POST", "/chat/stream", json={"thread_id": thread_id, "message": message})
    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
        "method": "POST", "scheme": "https", "http_version": "1.1",
        "path": "/chat/stream", "raw_path": b"/chat/stream", "root_path": "", "query_string": b"",
        "headers": [(name.lower(), value) for name, value in request.headers.raw],
        "client": ("testclient", 50000), "server": ("evaluation.example.com", 443),
    }
    status = None
    dropped = False

    async def exchange():
        async def receive():
            return {"type": "http.request", "body": request.content, "more_body": False}

        async def send(frame):
            nonlocal status, dropped
            if frame["type"] == "http.response.start":
                status = frame["status"]
            elif frame.get("body", b"").startswith(b"event: state\n"):
                dropped = True
                trace.emit("stream_interrupted")
                raise OSError("Controlled interruption of terminal frame delivery")

        try:
            await sandbox.app(scope, receive, send)
        except ClientDisconnect:
            if not dropped:
                raise

    asyncio.run(exchange())
    if not dropped:
        trace.emit("execution_failed", boundary="stream", status=status)
    return status
