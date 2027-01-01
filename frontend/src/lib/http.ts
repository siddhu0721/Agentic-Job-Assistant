export const API_URL = (
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

export class ApiError extends Error {
  status: number;
  retryAfterSeconds?: number;

  constructor(status: number, message: string, retryAfterSeconds?: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

let owner: { id: string; controller: AbortController } | undefined;
let sessionChanged: (() => void) | undefined;

export function setRequestOwner(id: string | null) {
  if (owner?.id === id) return;
  owner?.controller.abort();
  owner = id ? { id, controller: new AbortController() } : undefined;
}

export function onSessionChanged(handler: () => void) {
  sessionChanged = handler;
  return () => {
    if (sessionChanged === handler) sessionChanged = undefined;
  };
}

export async function apiFetch(
  input: RequestInfo | URL,
  init?: RequestInit,
  authenticated = true,
): Promise<Response> {
  const current = owner;
  if (authenticated && !current) {
    throw new ApiError(401, "Sign in to continue.");
  }

  const request = new Request(input, init);
  const headers = new Headers(request.headers);
  if (authenticated && current) headers.set("X-Expected-User", current.id);

  const response = await fetch(request, {
    credentials: "include",
    cache: "no-store",
    headers,
    signal: authenticated && current
      ? AbortSignal.any([request.signal, current.controller.signal])
      : request.signal,
  });
  if (authenticated && response.status === 401 && current === owner) {
    sessionChanged?.();
  }
  return response;
}

export async function responseError(response: Response, fallback: string) {
  const payload = await response.json().catch(() => null);
  if (response.status === 429) {
    const header = response.headers.get("Retry-After") ?? "";
    const seconds = /^[0-9]+$/.test(header) ? Number(header) : NaN;
    if (Number.isSafeInteger(seconds) && seconds > 0) {
      const duration = seconds >= 60 ? `${Math.ceil(seconds / 60)} min` : `${seconds} sec`;
      return new ApiError(429, `Too many attempts. Try again in about ${duration}.`, seconds);
    }
    return new ApiError(429, "Too many attempts. Please wait before trying again.");
  }
  return new ApiError(
    response.status, typeof payload?.detail === "string" ? payload.detail : fallback
  );
}

export function notifySessionExpired() {
  sessionChanged?.();
}
