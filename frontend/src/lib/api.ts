import type { ChatResponse, ProgressNotice } from "./types";
import { API_URL, ApiError, apiFetch, notifySessionExpired, responseError } from "./http";
import { readSse } from "./sse";

export { ApiError };

export async function getHistory(threadId: string, signal?: AbortSignal): Promise<ChatResponse> {
  const url = API_URL + "/chat/" + encodeURIComponent(threadId) + "/history";
  let response = await apiFetch(url, { signal });
  for (const delay of [150, 350]) {
    if (response.status !== 409) break;
    void response.body?.cancel().catch(() => {});
    await new Promise(resolve => setTimeout(resolve, delay));
    signal?.throwIfAborted();
    response = await apiFetch(url, { signal });
  }
  if (!response.ok) throw await responseError(response, "Could not retrieve conversation.");
  return response.json();
}

export async function streamAgent(
  path: string,
  body: object,
  onNotice: (notice: ProgressNotice) => void,
  signal?: AbortSignal,
): Promise<ChatResponse> {
  const response = await apiFetch(API_URL + path, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify(body),
    signal,
  });

  if (!response.ok) throw await responseError(response, "Agent request failed.");
  if (!response.body || !response.headers.get("content-type")?.startsWith("text/event-stream")) {
    throw new Error("The server did not return a chat event stream.");
  }

  for await (const { event, data } of readSse(response.body)) {
    const payload = JSON.parse(data);
    switch (event) {
      case "started":
      case "progress":
        onNotice({ type: event, data: payload });
        break;
      case "state":
        return payload as ChatResponse;
      case "error":
        if (payload.status_code === 401 && !signal?.aborted) notifySessionExpired();
        throw new ApiError(payload.status_code, payload.detail);
    }
  }

  throw new Error("The stream ended before execution was confirmed.");
}
