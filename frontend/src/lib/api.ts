import type {
  ChatResponse,
  ProgressNotice,
  ProgressEvent,
} from "./types";

const BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ||
  "http://127.0.0.1:8000";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export async function getHistory(
  threadId: string,
  signal?: AbortSignal
): Promise<ChatResponse> {
  const response = await fetch(
    `${BASE_URL}/chat/${threadId}/history`,
    {
      method: "GET",
      credentials: "include",
      cache: "no-store",
      signal,
    }
  );

  if (!response.ok) {
    throw new ApiError(
      response.status,
      "Could not retrieve conversation"
    );
  }

  return response.json();
}

export async function streamAgent(
  path: string,
  body: object,
  onNotice: (notice: ProgressNotice) => void
): Promise<ChatResponse> {
  const response = await fetch(
    `${BASE_URL}${path}`,
    {
      method: "POST",

      credentials: "include",

      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },

      body: JSON.stringify(body),
    }
  );

  if (!response.ok || !response.body) {
    throw new ApiError(
      response.status,
      "Agent request failed"
    );
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();

  let buffer = "";
  let finalState: ChatResponse | null = null;

  function processEvent(raw: string) {
    let event = "message";
    const data: string[] = [];

    for (const line of raw.split(/\r?\n/)) {
      if (line.startsWith("event:")) {
        event = line.slice(6).trim();
      }

      if (line.startsWith("data:")) {
        data.push(
          line.slice(5).replace(/^ /, "")
        );
      }
    }

    if (!data.length) return;

    const payload = JSON.parse(data.join("\n"));

    switch (event) {
      case "started":
        onNotice({
          type: "started",
          data: payload,
        });
        break;

      case "progress":
        onNotice({
          type: "progress",
          data: payload as ProgressEvent,
        });
        break;

      case "state":
        finalState = payload as ChatResponse;
        break;

      case "error":
        throw new ApiError(
          payload.status_code,
          payload.detail
        );
    }
  }

  try {
    while (true) {
      const { done, value } = await reader.read();

      if (done) {
        buffer += decoder.decode();
        break;
      }

      buffer += decoder.decode(value, {
        stream: true,
      });

      while (true) {
        const boundary = buffer.match(/\r?\n\r?\n/);

        if (!boundary || boundary.index === undefined) {
          break;
        }

        const raw = buffer.slice(0, boundary.index);

        buffer = buffer.slice(
          boundary.index + boundary[0].length
        );

        processEvent(raw);
      }
    }

    if (!finalState) {
      throw new Error(
        "The stream ended before execution was confirmed."
      );
    }

    return finalState;
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}