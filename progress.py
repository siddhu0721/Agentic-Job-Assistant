from typing import Literal

from pydantic import BaseModel, Field

from langgraph.config import get_stream_writer


class ProgressEvent(BaseModel):

    stage: Literal[
        "model",
        "tool",
        "discovery",
        "filtering",
        "analysis",
        "ranking",
        "web_verification"
    ]

    status: Literal[
        "started",
        "running",
        "finished",
        "failed"
    ]

    tool: str | None = Field(
        default=None,
        max_length=80
    )

    completed: int | None = None
    total: int | None = None


def emit_progress(
    stage: str,
    status: str,
    **kwargs
):

    event = ProgressEvent(
        stage=stage,
        status=status,
        **kwargs
    )

    try:
        writer = get_stream_writer()

    except RuntimeError:
        return

    writer(
        event.model_dump(
            exclude_none=True
        )
    )