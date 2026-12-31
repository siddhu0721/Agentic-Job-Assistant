import assert from "node:assert/strict";
import { test } from "node:test";
import { readSse } from "../src/lib/sse.ts";

const encoder = new TextEncoder();

test("first terminal event can be consumed before EOF, even when cancellation is pending", { timeout: 1500 }, async () => {
  let cancelled = false;
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(encoder.encode(": keepalive\n\nevent: state\ndata: {\"status\":\"ready\"}\n\n"));
    },
    cancel() {
      cancelled = true;
      return new Promise(() => {});
    },
  });
  let state;
  for await (const frame of readSse(body)) {
    if (frame.event === "state") {
      state = JSON.parse(frame.data);
      break;
    }
  }
  assert.deepEqual(state, { status: "ready" });
  assert.equal(cancelled, true);
});

test("handles split UTF-8, CRLF, keepalive, and multiple events", async () => {
  const bytes = encoder.encode(
    ": keepalive\r\n\r\nevent: progress\r\ndata: étape\r\n\r\nevent: state\ndata: ready\n\n"
  );
  const frames = [];
  const body = new ReadableStream({
    start(controller) {
      for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
      controller.close();
    },
  });
  for await (const frame of readSse(body)) frames.push(frame);
  assert.deepEqual(frames, [
    { event: "progress", data: "étape" },
    { event: "state", data: "ready" },
  ]);
});

test("a truncated final event does not confirm a completed turn", async () => {
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(encoder.encode("event: state\ndata: {\"status\":\"ready\"}"));
      controller.close();
    },
  });
  const frames = [];
  for await (const frame of readSse(body)) frames.push(frame);
  assert.deepEqual(frames, []);
});
