import asyncio
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.schemas import ChatResponse
from api.streaming import (
    encode_sse,
    create_stream_response
)


def test_sse_format():

    event = encode_sse(
        "progress",
        {"completed": 5}
    )

    assert event.startswith("event: progress\n")
    assert event.endswith("\n\n")


def test_streaming_endpoint():

    app = FastAPI()

    def fake_operation(emit):

        emit("progress", {
            "stage": "discovery",
            "status": "finished"
        })

        return ChatResponse(
            thread_id=uuid4(),
            status="ready",
            messages=[]
        )

    with ThreadPoolExecutor(
        max_workers=1
    ) as executor:

        @app.get("/test-stream")
        def stream():

            return create_stream_response(
                executor,
                fake_operation
            )

        with TestClient(app) as client:

            response = client.get("/test-stream")

            assert response.status_code == 200

            assert response.headers[
                "content-type"
            ].startswith("text/event-stream")

            assert "event: progress\n" in response.text
            assert response.text.count("event: state\n") == 1


def test_disconnect_leaves_accepted_operation_running():
    started = Event()
    release = Event()
    finished = Event()

    def operation(emit):
        started.set()
        if not release.wait(5):
            raise RuntimeError("Test did not release operation")
        emit("progress", {"stage": "tool", "status": "finished"})
        finished.set()
        return ChatResponse(thread_id=uuid4(), status="ready", messages=[])

    with ThreadPoolExecutor(max_workers=1) as executor:
        async def disconnect():
            response = create_stream_response(executor, operation)
            assert await anext(response.body_iterator) == ": connected\n\n"
            assert await asyncio.to_thread(started.wait, 3)
            await response.body_iterator.aclose()

        try:
            asyncio.run(disconnect())
        finally:
            release.set()
        assert finished.wait(3)
