import asyncio
import json
import logging

from threading import Event

from fastapi import HTTPException
from fastapi.responses import StreamingResponse


logger = logging.getLogger(__name__)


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
    operation
):

    async def event_source():

        loop = asyncio.get_running_loop()

        queue = asyncio.Queue()

        disconnected = Event()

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

            try:

                response = operation(emit)

                emit(
                    "state",
                    response.model_dump(
                        mode="json"
                    )
                )

            except HTTPException as e:

                emit("error", {
                    "status_code": e.status_code,
                    "detail": e.detail
                })

            except Exception as e:

                logger.error(
                    "Agent execution failed: %s",
                    type(e).__name__
                )

                emit("error", {
                    "status_code": 500,
                    "detail": "Agent execution failed"
                })

            finally:

                emit("__done__", {})

        executor.submit(worker)

        try:

            while True:

                try:

                    event, data = await asyncio.wait_for(
                        queue.get(),
                        timeout=15
                    )

                except asyncio.TimeoutError:

                    yield ": keepalive\n\n"
                    continue

                if event == "__done__":
                    break

                yield encode_sse(event, data)

        finally:

            disconnected.set()

    return StreamingResponse(

        event_source(),

        media_type="text/event-stream",

        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no"
        }
    )