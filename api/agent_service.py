from uuid import UUID
from contextlib import closing, contextmanager
from functools import partial
from sqlite3 import Error as SQLiteError
from time import perf_counter

from fastapi import HTTPException
from pydantic import ValidationError

from langchain_core.messages import (
    HumanMessage,
    AIMessage
)

from api.schemas import (
    ChatMessage,
    ChatResponse,
    ChatRequest,
    PendingApproval,
    PendingToolCall,
    ApprovalRequest
)

from progress import ProgressEvent

from thread_store import (
    resolve_thread,
    ThreadNotFoundError
)

from agent_context import AgentContext
from graph_agent import (
    ThreadConflictError, build_graph, make_config, open_thread_execution,
    resume_approval, run_turn,
)
from user_data_store import get_user_profile, get_user_preferences
from tools import create_tools
from observability import (
    Operation,
    OperationKind,
    Stage,
    sample,
)

def resolve_chat_thread(
    user_id: str,
    thread_id: str | None,
    *,
    db_path=None
) -> str:

    try:

        return resolve_thread(
            user_id=user_id,
            thread_id=thread_id,
            db_path=db_path
        )

    except ThreadNotFoundError as error:

        raise HTTPException(
            status_code=404,
            detail="Thread not found"
        ) from error


def extract_text(message) -> str:

    content = message.content

    if isinstance(content, str):
        return content

    parts = []

    for block in content:

        if isinstance(block, str):
            parts.append(block)

        elif (
            isinstance(block, dict)
            and block.get("type") == "text"
            and not block.get("thought")
            and isinstance(block.get("text"), str)
        ):
            parts.append(block["text"])

    return "\n".join(parts)


def serialize_messages(messages) -> list[ChatMessage]:

    result = []

    for message in messages:

        if isinstance(message, HumanMessage):
            role = "user"

        elif (
            isinstance(message, AIMessage)
            and not message.tool_calls
            and not message.invalid_tool_calls
        ):
            role = "assistant"

        else:
            continue

        content = extract_text(message)

        if not content:
            continue

        result.append(
            ChatMessage(
                id=message.id,
                role=role,
                content=content
            )
        )

    return result

def extract_approval(snapshot) -> PendingApproval | None:

    if len(snapshot.interrupts) != 1:
        return None

    interrupt = snapshot.interrupts[0]

    payload = interrupt.value

    if not isinstance(payload, dict):
        return None

    if payload.get("type") != "tool_approval":
        return None

    checkpoint_id = snapshot.config[
        "configurable"
    ].get("checkpoint_id")

    if not checkpoint_id:
        return None

    return PendingApproval(
        interrupt_id=interrupt.id,
        checkpoint_id=checkpoint_id,
        calls=[
            PendingToolCall.model_validate(call)
            for call in payload["calls"]
        ]
    )

def validate_approval(
    pending: PendingApproval,
    request: ApprovalRequest
):

    if (
        request.interrupt_id != pending.interrupt_id
        or request.checkpoint_id != pending.checkpoint_id
    ):

        raise HTTPException(
            status_code=409,
            detail="Approval request is no longer current"
        )

    expected_ids = {
        call.id for call in pending.calls
    }

    received_ids = set(request.decisions)

    if expected_ids != received_ids:

        raise HTTPException(
            status_code=422,
            detail="A decision is required for every pending tool call"
        )

class AgentService:
    def __init__(self, model_factory=None, *, auth_db_path=None):
        self.model_factory = model_factory
        self.auth_db_path = auth_db_path

    def _build_graph(self, storage, checkpointer, *, context=None):
        from llm import get_model

        tools = create_tools(
            db_path=storage.applications_db,
            profile_loader=(lambda: context.profile) if context is not None else lambda: get_user_profile(
                storage.user_id, db_path=self.auth_db_path
            ),
            preferences_loader=(lambda: context.preferences) if context is not None else lambda: get_user_preferences(
                storage.user_id, db_path=self.auth_db_path
            ),
            storage=storage,
        )
        model = (self.model_factory or get_model)()
        return build_graph(model.bind_tools(tools), tools, checkpointer=checkpointer)

    @contextmanager
    def _open(self, storage, thread_id, *, lock_timeout=0, context=None):
        try:
            with open_thread_execution(
                storage, thread_id, partial(self._build_graph, context=context), lock_timeout=lock_timeout
            ) as graph:
                yield graph
        except ThreadConflictError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    def _load_context(self, storage):
        started = perf_counter()
        try:
            context = AgentContext.load(storage.user_id, db_path=self.auth_db_path)
        except (SQLiteError, ValidationError) as error:
            sample("profile_context", "failed", started=started)
            raise HTTPException(status_code=503, detail="The saved profile could not be loaded.") from error
        sample("profile_context", "completed", started=started,
               profile_status=context.prompt_context()["profile_status"])
        return context

    def _build_response(self, snapshot, thread_id):
        messages = serialize_messages(snapshot.values.get("messages", []))
        approval = extract_approval(snapshot)
        if approval is not None:
            status = "awaiting_approval"
        elif snapshot.next or snapshot.interrupts:
            status = "incomplete"
        else:
            status = "ready"

        return ChatResponse(
            thread_id=UUID(thread_id),
            status=status,
            messages=messages,
            approval=approval,
        )

    def chat(
        self,
        request: ChatRequest,
        *,
        storage,
        emit=None,
        operation: Operation | None = None
    ) -> ChatResponse:

        if operation is None:
            operation = Operation(OperationKind.CHAT)
            operation.mark(Stage.ACCEPTED)
        with operation.execution():
            return self._chat(request, storage=storage, emit=emit, operation=operation)

    def _chat(self, request, *, storage, emit, operation):
        thread_id = resolve_chat_thread(
            storage.user_id,
            str(request.thread_id) if request.thread_id is not None else None,
            db_path=self.auth_db_path,
        )

        context = self._load_context(storage)
        with self._open(storage, thread_id, context=context) as graph:

            snapshot = graph.get_state(make_config(thread_id))

            if snapshot.next or snapshot.interrupts:
                raise HTTPException(
                    status_code=409,
                    detail="Previous execution is not complete"
                )

            self._execute(
                run_turn,
                graph,
                request.message,
                thread_id,
                thread_id=thread_id,
                context=context,
                emit=emit,
                operation=operation,
            )

            # Retrieve authoritative persisted state
            snapshot = graph.get_state(make_config(thread_id))
            return self._finish_response(snapshot, thread_id, operation)

    def history(self, thread_id: UUID, *, storage) -> ChatResponse:
        thread_id = resolve_chat_thread(
            storage.user_id, str(thread_id), db_path=self.auth_db_path,
        )
        # Concurrent read requests during browser hydration can contend briefly.
        with self._open(storage, thread_id, lock_timeout=0.5) as graph:
            snapshot = graph.get_state(make_config(thread_id))
            if not snapshot.values:
                raise HTTPException(status_code=404, detail="Chat history not found")
            return self._build_response(snapshot, thread_id)

    def approve(
        self, thread_id: UUID, request: ApprovalRequest, *, storage, emit=None,
        operation: Operation | None = None,
    ) -> ChatResponse:
        if operation is None:
            operation = Operation(OperationKind.APPROVAL)
            operation.mark(Stage.ACCEPTED)
        with operation.execution():
            return self._approve(thread_id, request, storage=storage, emit=emit, operation=operation)

    def _approve(self, thread_id, request, *, storage, emit, operation):
        thread_id = resolve_chat_thread(
            storage.user_id, str(thread_id), db_path=self.auth_db_path,
        )

        context = self._load_context(storage)
        with self._open(storage, thread_id, context=context) as graph:
            snapshot = graph.get_state(make_config(thread_id))
            pending = extract_approval(snapshot)
            if pending is None:
                raise HTTPException(status_code=409, detail="No pending approval")

            validate_approval(pending, request)
            self._execute(
                resume_approval, graph, thread_id, request.decisions,
                thread_id=thread_id, context=context, emit=emit,
                interrupt_id=pending.interrupt_id, operation=operation,
            )
            snapshot = graph.get_state(make_config(thread_id))
            return self._finish_response(snapshot, thread_id, operation)

    def _finish_response(self, snapshot, thread_id, operation):
        started = perf_counter()
        response = self._build_response(snapshot, thread_id)
        outcome = {"ready": "completed", "awaiting_approval": "awaiting_approval"}.get(response.status, "incomplete")
        operation.record("state_preparation", outcome, started=started)
        operation.mark(Stage.FINAL_STATE_READY)
        operation.finish(outcome)
        return response

    def _execute(
        self,
        handler,
        *args,
        thread_id,
        context,
        emit=None,
        operation: Operation | None = None,
        **kwargs
    ):

        if operation is not None:

            if emit is None:
                operation.mark(Stage.WORKER_STARTED)

            kwargs["operation"] = operation

        # Non-streaming execution
        if emit is None:

            if operation is not None:
                operation.mark(Stage.GRAPH_STARTED)

            result = handler(
                *args,
                context=context,
                **kwargs
            )

            if operation is not None:
                operation.mark(Stage.GRAPH_RETURNED)

            return result

        # Streaming execution
        if operation is not None:
            operation.mark(Stage.GRAPH_STARTED)

        parts = handler(
            *args,
            context=context,
            stream=True,
            **kwargs
        )

        emit("started", {"thread_id": thread_id})

        with closing(parts):
            for part in parts:

                if part["type"] != "custom":
                    continue

                try:
                    event = ProgressEvent.model_validate(part["data"])

                except ValidationError:
                    continue

                emit(
                    "progress",
                    event.model_dump(exclude_none=True)
                )

        if operation is not None:
            operation.mark(Stage.GRAPH_RETURNED)
