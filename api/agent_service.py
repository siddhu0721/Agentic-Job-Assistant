from uuid import UUID, uuid4
from threading import Lock

from fastapi import HTTPException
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

from pydantic import ValidationError
from progress import ProgressEvent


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

    def __init__(self, graph_factory):

        self.graph_factory = graph_factory

        self._graph = None

        self._lock = Lock()

    def _get_graph(self):

        if self._graph is None:
            self._graph = self.graph_factory()

        return self._graph

    def _get_snapshot(self, graph, thread_id: UUID):

        return graph.get_state({
            "configurable": {
                "thread_id": str(thread_id)
            }
        })

    def _build_response(
        self,
        snapshot,
        thread_id: UUID
    ) -> ChatResponse:

        messages = serialize_messages(
            snapshot.values.get("messages", [])
        )

        approval = extract_approval(snapshot)

        if approval is not None:

            status = "awaiting_approval"

        elif snapshot.next or snapshot.interrupts:

            status = "incomplete"

        else:

            status = "ready"

        return ChatResponse(
            thread_id=thread_id,
            status=status,
            messages=messages,
            approval=approval
        )

    def chat(
        self,
        request: ChatRequest,
        *,
        emit=None
    ) -> ChatResponse:

        from graph_agent import run_turn

        thread_id = request.thread_id or uuid4()

        if emit is not None:

            emit(
                "started",
                {"thread_id": str(thread_id)}
            )

        with self._lock:

            graph = self._get_graph()

            snapshot = self._get_snapshot(
                graph,
                thread_id
            )

            if snapshot.interrupts or snapshot.next:

                raise HTTPException(
                    status_code=409,
                    detail="Previous execution is not complete"
                )

            if (
                request.thread_id is not None
                and not snapshot.values
            ):

                raise HTTPException(
                    status_code=404,
                    detail="Conversation not found"
                )

            self._execute(
                run_turn,
                graph,
                str(thread_id),
                request.message,
                emit=emit
            )

            snapshot = self._get_snapshot(
                graph,
                thread_id
            )

            return self._build_response(
                snapshot,
                thread_id
            )

    def history(
        self,
        thread_id: UUID
    ) -> ChatResponse:

        with self._lock:

            graph = self._get_graph()

            snapshot = self._get_snapshot(
                graph,
                thread_id
            )

            if not snapshot.values:

                raise HTTPException(
                    status_code=404,
                    detail="Conversation not found"
                )

            return self._build_response(
                snapshot,
                thread_id
            )

    def approve(
        self,
        thread_id: UUID,
        request: ApprovalRequest,
        *,
        emit=None
    ) -> ChatResponse:

        from graph_agent import resume_approval

        with self._lock:

            graph = self._get_graph()

            snapshot = self._get_snapshot(
                graph,
                thread_id
            )

            if not snapshot.values:

                raise HTTPException(
                    status_code=404,
                    detail="Conversation not found"
                )

            pending = extract_approval(
                snapshot
            )

            if pending is None:

                raise HTTPException(
                    status_code=409,
                    detail="No pending approval"
                )

            validate_approval(
                pending,
                request
            )

            self._execute(
                resume_approval,
                graph,
                str(thread_id),
                request.decisions,
                emit=emit
            )

            snapshot = self._get_snapshot(
                graph,
                thread_id
            )

            return self._build_response(
                snapshot,
                thread_id
            )

    def _execute(
        self,
        handler,
        *args,
        emit=None
    ):

        if emit is None:
            return handler(*args)

        for part in handler(
            *args,
            stream=True
        ):

            if part["type"] != "custom":
                continue

            try:

                event = ProgressEvent.model_validate(
                    part["data"]
                )

            except ValidationError:
                continue

            emit(
                "progress",
                event.model_dump(
                    exclude_none=True
                )
            )