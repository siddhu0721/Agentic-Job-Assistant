import asyncio
import json
import logging
import traceback
from time import monotonic

from threading import Event

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from observability import Operation, Stage


logger = logging.getLogger(__name__)


class ObservedStreamingResponse(StreamingResponse):
    def __init__(self, content, *, trace_operation, **kwargs):
        super().__init__(content, **kwargs)
        self.trace_operation = trace_operation

    async def __call__(self, scope, receive, send):
        seen = False
        finalized = False

        def disconnected():
            nonlocal seen
            if not seen and not finalized and self.trace_operation is not None:
                seen = True
                self.trace_operation.record("client_disconnected", "disconnected")

        async def monitored_receive():
            message = await receive()
            if message["type"] == "http.disconnect":
                disconnected()
            return message

        async def monitored_send(message):
            nonlocal finalized
            try:
                await send(message)
                if message["type"] == "http.response.body" and not message.get("more_body", False):
                    finalized = True
            except OSError:
                disconnected()
                raise

        if self.trace_operation is None:
            return await super().__call__(scope, receive, send)
        return await super().__call__(scope, monitored_receive, monitored_send)


def encode_sse(event: str, data: dict) -> str:

    payload = json.dumps(
        data,
        ensure_ascii=False
    )

    return (
        f"event: {event}\n"
        f"data: {payload}\n\n"
    )


def create_stream_response(
    executor,
    operation,
    *,
    trace_operation: Operation | None = None
):

    async def event_source():

        loop = asyncio.get_running_loop()

        queue = asyncio.Queue()

        disconnected = Event()
        queued_at = monotonic()

        def emit(event, data):

            if disconnected.is_set():
                return

            try:

                loop.call_soon_threadsafe(
                    queue.put_nowait,
                    (event, data)
                )

            except RuntimeError:
                disconnected.set()

        def worker():
            begun_at = monotonic()

            if trace_operation is not None:
                trace_operation.mark(Stage.WORKER_STARTED)

            logger.debug("Stream worker started after %.3fs", begun_at - queued_at)

            try:

                response = operation(emit)

                emit(
                    "state",
                    response.model_dump(
                        mode="json"
                    )
                )

            except HTTPException as e:

                if trace_operation is not None:
                    trace_operation.mark(Stage.FAILED)

                emit("error", {
                    "status_code": e.status_code,
                    "detail": e.detail
                })

            except Exception as error:
                if trace_operation is not None:
                    trace_operation.mark(Stage.FAILED)

                logger.error(
                    "Agent execution failed (%s)\n%s",
                    type(error).__name__, "".join(traceback.format_tb(error.__traceback__)),
                )

                emit("error", {
                    "status_code": 500,
                    "detail": "Agent execution failed"
                })

            finally:
                logger.debug("Stream worker finished after %.3fs", monotonic() - begun_at)

        executor.submit(worker)

        try:
            yield ": connected\n\n"

            while True:

                try:

                    event, data = await asyncio.wait_for(
                        queue.get(),
                        timeout=15
                    )

                except asyncio.TimeoutError:

                    yield ": keepalive\n\n"
                    continue

                encoded_event = encode_sse(event, data)

                if event == "state" and trace_operation is not None:
                    trace_operation.mark(Stage.STATE_YIELDED)

                yield encoded_event

                if event in {"state", "error"}:
                    break

        finally:

            disconnected.set()

            if trace_operation is not None:
                trace_operation.mark(Stage.STREAM_FINALIZED)

    return ObservedStreamingResponse(

        event_source(),
        trace_operation=trace_operation,

        media_type="text/event-stream",

        headers={
            "Cache-Control": "no-store, no-transform",
            "X-Accel-Buffering": "no"
        }
    )
