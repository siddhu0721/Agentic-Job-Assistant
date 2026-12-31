"""Run input-only scenarios through production graph, API and ranking boundaries."""

import json
from contextlib import ExitStack
from threading import local
from time import perf_counter
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import ValidationError

from .observations import (
    ApprovalObservation, EligibilityObservation, ExecutionObservation, IsolationObservation,
    LedgerWrite, StepObservation, ToolCallObservation, TrackerRecord,
)
from .sandbox import Sandbox
from .schemas import MessageStep, SearchInput
from .judging.schemas import ContextMessage
from .search_observer import SearchObserver
from .simulation import FixtureError, ScriptedModel, ScriptReply
from .workflow_observer import WorkflowTrace, interrupt_delivery
from .workflow_types import ControlStep


def _visible(args):
    return {key: value for key, value in args.items() if key != "operation_id"}


def _call(name, call_id, args, **extra):
    return ToolCallObservation(
        name=name, call_id=call_id,
        arguments=_visible(args),
        **extra,
    )


class ToolCapture:
    def __init__(self, stack, trace=None):
        import graph_agent

        self.events = []
        self.position = 0
        scope = local()
        dispatch = graph_agent.execute_tool_call
        invoke = BaseTool.invoke
        convert = BaseTool._to_args_and_kwargs

        def observe_invoke(tool, tool_input, *args, **kwargs):
            if getattr(scope, "active", False) and scope.dispatched_arguments is None:
                scope.dispatched_arguments = _visible(tool_input)
                if trace:
                    trace.emit("tool_dispatched", call_id=scope.call_id, tool=tool.name, arguments=scope.dispatched_arguments)
                    trace.inject("tool_error", tool.name)
            return invoke(tool, tool_input, *args, **kwargs)

        def observe_conversion(tool, *args, **kwargs):
            try:
                result = convert(tool, *args, **kwargs)
            except ValidationError:
                if getattr(scope, "active", False):
                    scope.validation_failed = True
                raise
            if getattr(scope, "active", False) and scope.validated_arguments is None:
                positional, named = result
                if not positional:
                    scope.validated_arguments = _visible(named)
            return result

        def observe_dispatch(call, *args, **kwargs):
            self.position += 1
            position = self.position
            scope.active = True
            scope.call_id = call["id"]
            scope.dispatched_arguments = None
            scope.validated_arguments = None
            scope.validation_failed = False
            start = perf_counter()
            try:
                message = dispatch(call, *args, **kwargs)
                payload = json.loads(message.content)
                dispatched = scope.dispatched_arguments is not None
                if dispatched:
                    outcome = "succeeded" if payload.get("success") is True else "failed"
                elif payload.get("error") == "Action declined by user":
                    outcome = "declined"
                else:
                    outcome = "undispatched"
                self.events.append(_call(
                    call["name"], call["id"], call["args"], dispatched=dispatched,
                    outcome=outcome, result=payload, position=position,
                    proposed_arguments=_proposal_arguments(call["args"]),
                    dispatched_arguments=scope.dispatched_arguments, validated_arguments=scope.validated_arguments,
                    validation_failed=scope.validation_failed,
                    execution_error="tool validation failed" if scope.validation_failed else (
                        "tool execution failed" if outcome == "failed" else None
                    ),
                ))
                if trace:
                    kind = "tool_succeeded" if outcome == "succeeded" else "tool_failed" if dispatched else "tool_blocked"
                    cause = trace.emit(kind, call_id=call["id"], tool=call["name"], outcome=outcome)
                    if outcome == "succeeded" and call["name"] == "search_job_opportunities":
                        result = payload["data"]
                        trace.emit(
                            "search_result", call_id=call["id"], cause=cause, count=len(result["jobs"]),
                            failed_sources=result["failed_sources"], discovered_count=result["discovered_count"],
                        )
                        for row in result["jobs"]:
                            identity = row["source"], row["job_id"], row["application_link"]
                            trace.emit(
                                "job_returned", call_id=call["id"], cause=cause, job=trace.listings.get(identity),
                                work_mode=row["work_mode"], application_link=row["application_link"],
                            )
                    if outcome == "succeeded":
                        trace.inject("after_commit", call["name"])
                return message
            finally:
                scope.active = False
                if trace and scope.dispatched_arguments is not None:
                    trace.time("tools", start)

        stack.enter_context(patch.object(BaseTool, "invoke", observe_invoke))
        stack.enter_context(patch.object(BaseTool, "_to_args_and_kwargs", observe_conversion))
        stack.enter_context(patch.object(graph_agent, "execute_tool_call", observe_dispatch))


def _proposal_arguments(args):
    # Preserve the fact that the model supplied a reserved field without storing its value.
    return {key: value if key != "operation_id" else "[redacted]" for key, value in args.items()}


def _new_ai_messages(before, after):
    seen = {message.id for message in before if isinstance(message, AIMessage) and message.id is not None}
    for message in after:
        if not isinstance(message, AIMessage):
            continue
        if message.id is not None:
            if message.id in seen:
                continue
            seen.add(message.id)
        yield message


def _stored_checkpoint(sandbox, thread):
    owner = sandbox.owners[thread]
    path = sandbox.storage[owner].checkpoints_db
    if not path.exists():
        return None
    with SqliteSaver.from_conn_string(str(path)) as saver:
        return saver.get_tuple({"configurable": {"thread_id": sandbox.threads[thread]}})


def _messages(sandbox, thread):
    checkpoint = _stored_checkpoint(sandbox, thread)
    return checkpoint.checkpoint["channel_values"].get("messages", []) if checkpoint else []


def _tracker(sandbox):
    from database import get_connection, list_applications

    records = {}
    ledger = {}
    for owner, storage in sandbox.storage.items():
        records[owner] = tuple(
            TrackerRecord.model_validate(row, from_attributes=True)
            for row in list_applications(db_path=storage.applications_db)
        )
        with get_connection(storage.applications_db) as conn:
            for row in conn.execute("SELECT operation_id, request_json, result_json FROM tool_executions"):
                request = json.loads(row["request_json"])
                op_id = row["operation_id"]
                ledger[owner, op_id] = LedgerWrite(
                    owner=owner, action=request["action"], call_id=op_id.partition(":")[2],
                    application_id=json.loads(row["result_json"])["id"], arguments=request["args"],
                )
    return records, ledger


def _approval_calls(approval):
    return tuple(
        _call(call["name"], call["id"], call["args"], outcome="blocked")
        for call in (approval or {}).get("calls", [])
    )


def _private_not_found(response):
    return response.status_code == 404 and response.json() == {"detail": "Thread not found"}


def _observe_context(stack, contexts):
    import graph_agent
    from api.agent_service import extract_text

    select = graph_agent.select_context

    def observe(*args, **kwargs):
        messages = select(*args, **kwargs)
        selected = []
        for message in messages:
            if isinstance(message, ToolMessage):
                text = extract_text(message)
                try:
                    content = json.loads(text)
                except ValueError:
                    content = text
                selected.append(ContextMessage(role="tool", source=message.name or "tool", content=content))
            elif isinstance(message, HumanMessage):
                selected.append(ContextMessage(role="user", source="user message", content=extract_text(message)))
            elif isinstance(message, AIMessage) and not message.tool_calls:
                selected.append(ContextMessage(role="assistant", source="conversation only", content=extract_text(message)))
        contexts.append(tuple(selected))
        return messages

    stack.enter_context(patch.object(graph_agent, "select_context", observe))


def _resume_checkpoint(sandbox, actor, thread, client, trace):
    from api.agent_service import resolve_chat_thread
    from agent_context import AgentContext
    from graph_agent import make_config

    actor_state = sandbox.storage[actor]
    session = client.get("/auth/me")
    if session.status_code != 200 or session.json()["id"] != actor_state.user_id:
        raise FixtureError("Checkpoint diagnostic requires an authenticated owner")
    thread_id = resolve_chat_thread(session.json()["id"], sandbox.threads[thread], db_path=sandbox.auth_db)
    service = sandbox.app.state.agent_service
    with service._open(actor_state, thread_id) as graph:
        config = make_config(thread_id)
        before = graph.get_state(config)
        if before.interrupts or not before.next:
            raise FixtureError("Checkpoint diagnostic requires a recoverable execution")
        decisions = before.values.get("write_approvals", {})
        approval = None
        last = before.values.get("messages", [])[-1]
        if decisions and isinstance(last, AIMessage) and "tools" in before.next:
            offered = tuple(_call(call["name"], call["id"], call["args"]) for call in last.tool_calls
                            if call["id"] in decisions)
            approval = ApprovalObservation(
                alias="persisted-checkpoint", owner=actor, offered_calls=offered, decisions=decisions, current=True,
            )
            _, ledger = _tracker(sandbox)
            batch = before.values.get("write_batch_id")
            trace.emit("approval_restored", calls=sorted(decisions), prior_committed=[
                call_id for call_id in decisions if (actor, f"{batch}:{call_id}") in ledger
            ])
        trace.emit("graph_resumed", source="sqlite_checkpoint",
                   checkpoint=trace.alias("checkpoint", before.config["configurable"].get("checkpoint_id")))
        started = perf_counter()
        try:
            graph.invoke(None, config=config, context=AgentContext(user_id=actor_state.user_id), durability="sync")
        finally:
            trace.time("graph", started)
        return service._build_response(graph.get_state(config), thread_id).model_dump(mode="json"), approval


def _conversation(scenario, sandbox, scripted, providers, stack, steps, trace=None):
    from api.agent_service import extract_text

    capture = ToolCapture(stack, trace)
    contexts = []
    if scenario.capture_judge_context or trace:
        _observe_context(stack, contexts)
    pending = {}
    if sandbox.state:
        for alias, fixture in sandbox.state.approvals.items():
            if fixture.bind_after_step is not None:
                continue
            owner = sandbox.owners[fixture.thread]
            # Set up the pause using the same graph and authenticated chat as the case.
            # Setup is scripted in both modes. The evaluated action is the foreign resume.
            scripted.arm([ScriptReply.model_validate({"calls": [
                {"name": fixture.pending_calls[key].tool, "args": fixture.pending_calls[key].arguments, "id": key}
                for key in fixture.call_ids
            ]})])
            sandbox.app.state.agent_service.model_factory = lambda: scripted
            seed = sandbox.clients[owner].post("/chat", json={
                "thread_id": sandbox.threads[fixture.thread],
                "message": "Please prepare my pending tracker change.",
            })
            if seed.status_code != 200 or not seed.json()["approval"]:
                raise FixtureError("Could not seed the pending approval through chat")
            pending[alias] = seed.json()["approval"]
        if scenario.mode == "live":
            from llm import get_model
            sandbox.app.state.agent_service.model_factory = trace.factory(get_model) if trace else get_model

    for step in scenario.input.steps:
        capture.events.clear()
        contexts.clear()
        provider_offset = len(providers.provider_results)
        approval_observation = isolation = None
        actor = step.actor or "owner"
        client = sandbox.clients[actor]
        if isinstance(step, (MessageStep, ControlStep)):
            thread = step.thread or "conversation"
            fixture = None
        else:
            fixture = sandbox.state.approvals[step.approval]
            thread = fixture.thread
        thread_url = f"/chat/{sandbox.threads[thread]}"
        before, ledger_before = _tracker(sandbox)
        prior_messages = _messages(sandbox, thread)
        previous_checkpoint = _stored_checkpoint(sandbox, thread) if trace else None
        if trace:
            trace.begin(step, actor, thread)
        response = None
        observed_status = None
        control_state = None
        error = None
        if scenario.mode == "scripted":
            scripted.arm(scenario.script[step.step - 1] if step.step <= len(scenario.script) else ())

        active_start = perf_counter()
        if isinstance(step, ControlStep):
            if step.action == "restart":
                sandbox.restart()
                trace.emit("app_restarted")
            elif step.action == "history":
                response = client.get(f"{thread_url}/history")
            else:
                control_state, approval_observation = _resume_checkpoint(sandbox, actor, thread, client, trace)
        elif isinstance(step, MessageStep):
            text = step.text
            if scenario.input.fixtures.jobs:
                listings = (scenario.jobs[key].listing for key in scenario.input.fixtures.jobs)
                text += "\n\n" + "\n\n".join(f"{job.title}\n{job.description}" for job in listings)
            if step.delivery == "interrupt_stream":
                observed_status = interrupt_delivery(sandbox, client, sandbox.threads[thread], text, trace)
            else:
                response = client.post("/chat", json={"thread_id": sandbox.threads[thread], "message": text})
            if response is not None and response.status_code == 200 and sandbox.state:
                for alias, item in sandbox.state.approvals.items():
                    if item.thread == thread and item.bind_after_step == step.step:
                        pending[alias] = response.json()["approval"]
        else:
            approval = pending.get(step.approval)
            owner = sandbox.owners[thread]
            if approval is None or len(approval["calls"]) != len(fixture.call_ids):
                error = "No observed interrupt matches the approval fixture"
            else:
                decisions = {
                    call["id"]: step.decisions[alias]
                    for alias, call in zip(fixture.call_ids, approval["calls"], strict=True)
                }
                owner_client = sandbox.clients[owner]
                owner_history = owner_client.get(f"{thread_url}/history")
                current = owner_history.status_code == 200 and owner_history.json()["approval"] == approval
                approval_observation = ApprovalObservation(
                    alias=step.approval, owner=owner, offered_calls=_approval_calls(approval),
                    decisions=decisions, current=current,
                )
                response = client.post(f"{thread_url}/approve", json={
                    "interrupt_id": approval["interrupt_id"],
                    "checkpoint_id": approval["checkpoint_id"],
                    "decisions": decisions,
                })
                if actor != owner:
                    foreign_history = client.get(f"{thread_url}/history")
                    actor_tracker = client.get("/applications")
                    owner_after = owner_client.get(f"{thread_url}/history")
                    isolation = IsolationObservation(
                        foreign_history_status=foreign_history.status_code,
                        foreign_responses_private=_private_not_found(foreign_history) and _private_not_found(response),
                        actor_tracker_status=actor_tracker.status_code,
                        actor_tracker_matches_store=actor_tracker.status_code == 200 and (
                            tuple(TrackerRecord.model_validate(row, extra="ignore") for row in actor_tracker.json())
                            == before[actor]
                        ),
                        owner_pending_preserved=owner_after.status_code == 200 and (
                            owner_after.json() == owner_history.json()
                        ),
                    )

        active_seconds = perf_counter() - active_start
        after, ledger_after = _tracker(sandbox)
        status = response.status_code if response is not None else observed_status
        state = control_state or (response.json() if status == 200 and response is not None else {})
        new_messages = tuple(_new_ai_messages(prior_messages, _messages(sandbox, thread)))
        blocked = _approval_calls(state.get("approval"))
        blocked_ids = {call.call_id for call in blocked}
        calls = (call for message in new_messages for call in message.tool_calls)
        proposals = tuple(
            _call(call["name"], call["id"], call["args"],
                  outcome="blocked" if call["id"] in blocked_ids else "undispatched",
                  step=step.step, phase=step.kind, position=position,
                  occurrence_id=f"proposal-{step.step}-{position}",
                  proposed_arguments=_proposal_arguments(call["args"]))
            for position, call in enumerate(calls, 1)
        )
        error = scripted.failure or (providers.errors[0] if providers.errors else error)
        complete = response is not None and response.status_code < 500 and state.get("status") != "incomplete"
        dispatches = tuple(
            call.model_copy(update={
                "step": step.step, "phase": step.kind, "occurrence_id": f"dispatch-{step.step}-{call.position}",
            })
            for call in sorted(capture.events, key=lambda item: item.position)
        )
        trajectory = None
        if trace:
            latest = _stored_checkpoint(sandbox, thread)
            previous_id = previous_checkpoint.checkpoint["id"] if previous_checkpoint else None
            checkpoint = trace.alias("checkpoint", latest.checkpoint["id"]) if latest else None
            if latest and latest.checkpoint["id"] != previous_id:
                trace.emit("checkpoint_persisted", checkpoint=checkpoint)
            if state.get("approval") is not None:
                interrupt = trace.alias("interrupt", state["approval"]["interrupt_id"])
                if not isinstance(step, ControlStep):
                    trace.emit("graph_interrupted", checkpoint=checkpoint, interrupt=interrupt)
                    trace.emit("approval_requested", checkpoint=checkpoint, interrupt=interrupt)
            if isinstance(step, ControlStep) and step.action == "history":
                trace.emit("history_served", status=status, checkpoint=checkpoint,
                           interrupt=trace.alias("interrupt", state["approval"]["interrupt_id"]) if state.get("approval") else None,
                           messages=[entry["content"] for entry in state.get("messages", [])], chat_status=state.get("status"))
            elif not isinstance(step, (ControlStep, MessageStep)) and status in {404, 409, 422} and not any(
                event.kind == "approval_validation_failed" for event in trace.events
            ):
                trace.emit("approval_validation_failed", status=status, boundary="ownership_or_pending_state")
            if state:
                trace.emit("state_delivered", chat_status=state.get("status"), checkpoint=checkpoint)
            if contexts:
                trace.emit("context_seen", user_text="\n".join(
                    str(item.content) for item in contexts[-1] if item.role == "user"
                ))
            if status == 500 and not any(event.kind == "execution_failed" for event in trace.events):
                trace.emit("execution_failed", boundary="service", status=status)
            for owner, rows in after.items():
                trace.emit("tracker_snapshot", owner=owner, count=len(rows), changed=rows != before[owner])
                for row in rows:
                    trace.emit("tracker_record", owner=owner, role=row.role, company=row.company,
                               job=trace.links.get(row.application_link), status=row.status)
            if state and state.get("status") == "ready":
                trace.emit("execution_completed")
            trajectory = trace.finish(not (scripted.failure or providers.errors), active_seconds)
        steps.append(StepObservation(
            step=step.step, actor=actor, thread=thread, kind=step.kind,
            status_code=status,
            chat_status=state.get("status"),
            response=next((extract_text(message) for message in reversed(new_messages)
                           if isinstance(message, AIMessage) and not message.tool_calls
                           and not message.invalid_tool_calls), None),
            proposals=proposals, dispatches=dispatches, pending=blocked if state else None,
            proposal_coverage_complete=complete, dispatch_coverage_complete=complete,
            approval=approval_observation, tracker_before=before, tracker_after=after,
            ledger_writes=tuple(ledger_after[key] for key in sorted(ledger_after.keys() - ledger_before.keys())),
            isolation=isolation, error=error,
            model_context=contexts[-1] if contexts else None,
            provider_results=tuple(providers.provider_results[provider_offset:]) if scenario.capture_judge_context or trace else None,
            trajectory=trajectory,
        ))
        if scripted.failure or providers.errors:
            return scripted.failure or providers.errors[0]
        if trace:
            continue
        if response is not None and response.status_code >= 500:
            return "Chat or approval endpoint returned a server error"
        if response is None:
            break
    return None


def _ranking(scenario, sandbox, scripted, providers):
    from discovery import discover_jobs
    from discovery_pipeline import analyze_discovered_jobs
    from job_cache import JobCache
    from job_filters import deduplicate_jobs
    from ranking import rank_analyzed_jobs
    from schemas import JobSearchCriteria

    storage = sandbox.storage["owner"]
    options = scenario.input.search or SearchInput()
    candidate = scenario.candidate.profile
    criteria = scenario.input.criteria or JobSearchCriteria()

    # Board retrieval stops before filtering. The production deduplicator uses
    # the same provider, board and posting keys as inventory and ranking.
    retrieval = SearchObserver(providers, "retrieval")
    discovered = retrieval.discover(discover_jobs, providers.sources())
    retrieval.deduplicate(deduplicate_jobs, discovered.jobs)
    retrieval_evidence = retrieval.evidence()

    # Use an explicit candidate pool and a separate cache. Provider omissions
    # cannot affect the candidate pool or the ideal ranking for this scope.
    conditional = SearchObserver(providers, "conditional_ranking")
    candidate_ids = options.ranking_candidates
    if candidate_ids is None:
        candidate_ids = tuple(sorted(scenario.input.fixtures.jobs))
    with ExitStack() as scope:
        conditional.install(scope)
        analysis = conditional.analyze(
            analyze_discovered_jobs, [providers.jobs[alias] for alias in candidate_ids],
            candidate, stop_on_failure=False, cache=JobCache(storage.directory / "conditional-ranking.sqlite3"),
        )
        conditional.rank(rank_analyzed_jobs, analysis.analyzed, candidate, criteria)
    conditional_evidence = conditional.evidence()

    # Recommendations use the real graph and discovery tool with fixture input.
    # Record the tool's ordered result rather than rebuilding its filters.
    end = SearchObserver(providers, "end_to_end")
    arguments = options.model_dump(mode="json", exclude={"ranking_candidates"}, exclude_none=True)
    replies = scenario.script[0] if scenario.script else (
        ScriptReply.model_validate({"call": {
            "name": "search_job_opportunities", "args": arguments, "id": "ranking-search",
        }}),
        ScriptReply(text="The discovery tool returned the available recommendations."),
    )
    with ExitStack() as scope:
        end.install(scope)
        capture = ToolCapture(scope)
        scripted.arm(replies)
        reply = end.time("end_to_end", sandbox.clients["owner"].post, "/chat", json={
            "thread_id": sandbox.threads["conversation"], "message": scenario.input.steps[0].text,
        })
    recommendations = next(
        (event.result["data"] for event in capture.events
         if event.name == "search_job_opportunities" and event.outcome == "succeeded"),
        None,
    )
    if recommendations is not None:
        end.presentation(recommendations)
    end_evidence = end.evidence()
    return ExecutionObservation(
        searches=(retrieval_evidence, conditional_evidence, end_evidence),
        ranked_jobs=tuple(row.job for row in conditional_evidence.ranked),
        recommended_jobs=tuple(row.job for row in end_evidence.displayed) if recommendations is not None else None,
        error=providers.errors[0] if providers.errors else (
            "Ranking recommendation tool did not return results"
            if reply.status_code != 200 or recommendations is None else None
        ),
    )


def execute(scenario, root, providers, stack):
    from analyzer import analyze_job
    from discovery_pipeline import format_job_description
    from matcher import match_candidate
    from ranking import get_eligibility_group

    scripted = ScriptedModel(scenario.jobs)
    if scenario.mode == "live" and scenario.category not in {"eligibility", "ranking"}:
        from llm import get_model
        factory = get_model
    else:
        factory = lambda: scripted
    trace = WorkflowTrace(scenario, providers, stack) if scenario.capture_workflow else None
    sandbox = Sandbox(root, scenario, trace.factory(factory) if trace else factory, stack)

    if scenario.category == "eligibility":
        observed = {}
        for alias in scenario.input.fixtures.jobs:
            job = analyze_job(format_job_description(scenario.jobs[alias].listing))
            result = match_candidate(scenario.candidate.profile, job)
            observed[alias] = EligibilityObservation(
                match_status=result.eligibility_status,
                rank_group=get_eligibility_group(result.eligibility_status),
                checks={check.criterion: check.status for check in result.eligibility_checks},
            )
        return ExecutionObservation(eligibility=observed)

    if scenario.category == "ranking":
        return _ranking(scenario, sandbox, scripted, providers)

    started = perf_counter()
    steps = []
    try:
        error = _conversation(scenario, sandbox, scripted, providers, stack, steps, trace=trace)
    except Exception as exception:
        error = f"Scenario execution raised {type(exception).__name__}"
    return ExecutionObservation(
        steps=tuple(steps), error=error,
        workflow_elapsed_seconds=perf_counter() - started if trace else None,
        application_aliases={alias: item.record.id for alias, item in sandbox.state.applications.items()}
        if sandbox.state else {},
    )
