"use client";

import { ChatMarkdown } from "@/components/ChatMarkdown";

import {
  useState,
  useEffect,
  useRef,
  useCallback,
} from "react";

import ApprovalPanel from "@/components/ApprovalPanel";
import { useAuth } from "@/contexts/AuthProvider";

import {
  ApiError,
  getHistory,
  streamAgent,
} from "@/lib/api";

import type {
  ChatResponse,
  ProgressEvent,
} from "@/lib/types";

export default function Home() {
  const { user } = useAuth();
  const storageKey = `job-agent-thread-id:${user?.id}`;
  const [chat, setChat] =
    useState<ChatResponse | null>(null);

  const [threadId, setThreadId] =
    useState<string | null>(null);

  const [message, setMessage] = useState("");
  const [pending, setPending] = useState("");

  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [needsSync, setNeedsSync] = useState(false);

  const [error, setError] = useState("");

  const [progress, setProgress] =
    useState<ProgressEvent | null>(null);

  const activeRequest = useRef<AbortController | null>(null);

  useEffect(() => () => {
    activeRequest.current?.abort();
    activeRequest.current = null;
  }, []);

  const clearThread = useCallback(() => {
    localStorage.removeItem(storageKey);
    setChat(null);
    setThreadId(null);
    setPending("");
    setProgress(null);
    setNeedsSync(false);
  }, [storageKey]);

  const applyState = useCallback(
    (next: ChatResponse) => {
      setChat(next);
      setThreadId(next.thread_id);
      setPending("");
      setNeedsSync(false);

      localStorage.setItem(
        storageKey,
        next.thread_id
      );
    },
    [storageKey]
  );

  useEffect(() => {
    const controller = new AbortController();

    async function restore() {
      try {
        const saved = localStorage.getItem(storageKey);
        if (saved) {
          setThreadId(saved);

          const state = await getHistory(
            saved,
            controller.signal
          );

          if (!controller.signal.aborted) {
            applyState(state);
          }
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          if (err instanceof ApiError && err.status === 404) {
            clearThread();
            setError("Saved conversation was not found.");
          } else {
            setNeedsSync(true);
            setError(err instanceof ApiError && err.status === 409
              ? "The conversation is still running. Try recovering it shortly."
              : "Could not restore conversation.");
          }
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    }

    void restore();

    return () => controller.abort();
  }, [applyState, clearThread, storageKey]);

  async function execute(
    path: string,
    body: object,
    draft?: string
  ) {
    if (activeRequest.current) return;

    const controller = new AbortController();
    activeRequest.current = controller;
    setBusy(true);
    setError("");
    setProgress(null);
    let canRecover = threadId !== null;

    try {
      const state = await streamAgent(
        path,
        body,
        (notice) => {
          if (controller.signal.aborted) return;
          if (notice.type === "started") {
            const id = notice.data.thread_id;
            canRecover = true;

            setThreadId(id);

            localStorage.setItem(
              storageKey,
              id
            );
          } else {
            setProgress(notice.data);
          }
        },
        controller.signal,
      );

      if (activeRequest.current === controller) applyState(state);
    } catch (err) {
      if (activeRequest.current !== controller) return;
      const missingThread = err instanceof ApiError && err.status === 404;
      if (missingThread) {
        clearThread();
      } else {
        setNeedsSync(canRecover);
      }

      if (draft !== undefined && (missingThread || !canRecover)) {
        setPending("");
        setMessage(draft);
      }

      setError(
        controller.signal.aborted
          ? "Stopped waiting. Check conversation history before sending again."
          : err instanceof Error
          ? err.message
          : "Execution failed"
      );
    } finally {
      if (activeRequest.current === controller) {
        setBusy(false);
        activeRequest.current = null;
      }
    }
  }

  async function sendMessage() {
    if (
      !message.trim() ||
      activeRequest.current ||
      busy ||
      loading ||
      needsSync ||
      (chat && chat.status !== "ready")
    ) {
      return;
    }

    const text = message.trim();

    setPending(text);
    setMessage("");

    await execute("/chat/stream", {
      thread_id: threadId,
      message: text,
    }, text);
  }

  async function submitApproval(
    decisions: Record<string, boolean>
  ) {
    if (!chat?.approval || !threadId || needsSync) {
      return;
    }

    await execute(
      `/chat/${threadId}/approve/stream`,
      {
        interrupt_id: chat.approval.interrupt_id,

        checkpoint_id: chat.approval.checkpoint_id,

        decisions,
      }
    );
  }

  async function recoverHistory() {
    if (!threadId || activeRequest.current) return;

    const controller = new AbortController();
    activeRequest.current = controller;
    setBusy(true);
    setError("");

    try {
      const state = await getHistory(threadId, controller.signal);
      if (activeRequest.current === controller) applyState(state);
    } catch (err) {
      if (activeRequest.current !== controller) return;
      if (err instanceof ApiError && err.status === 404) {
        clearThread();
        if (pending) setMessage(pending);
        setError("Saved conversation was not found.");
      } else {
        setError(err instanceof Error ? err.message : "Conversation recovery failed.");
        setNeedsSync(true);
      }
    } finally {
      if (activeRequest.current === controller) {
        setBusy(false);
        activeRequest.current = null;
      }
    }
  }

  function newChat() {
    if (busy || loading) return;

    clearThread();
    setError("");
  }

  const canSend =
    !busy &&
    !loading &&
    !needsSync &&
    (!chat || chat.status === "ready");

  return (
    <main className="min-h-screen bg-slate-100 px-4 py-8 text-slate-900">

      <div className="mx-auto max-w-3xl">

        <header className="mb-6 flex items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold">
              Job Search Assistant
            </h1>

            <p className="text-sm text-slate-600">
              Discover and evaluate career opportunities.
            </p>
          </div>

          <button
            onClick={newChat}
            disabled={busy || loading}
            className="rounded-lg border bg-white px-4 py-2 text-sm disabled:opacity-40"
          >
            New chat
          </button>
        </header>

        <section className="min-h-[420px] space-y-4 rounded-2xl border bg-white p-5">

          {loading && (
            <p>Loading conversation...</p>
          )}

          {!loading && !chat?.messages.length && !pending && (
            <p className="text-slate-500">
              Ask me to discover jobs, evaluate opportunities,
              or manage your application tracker.
            </p>
          )}

          {chat?.messages.map((msg, index) => (
            <div
              key={msg.id || index}
              className={`flex ${
                msg.role === "user"
                  ? "justify-end"
                  : "justify-start"
              }`}
            >
              <div
                className={`max-w-[90%] whitespace-pre-wrap break-words rounded-xl p-4 ${
                  msg.role === "user"
                    ? "bg-blue-700 text-white"
                    : "bg-slate-100"
                }`}
              >
                {msg.role === "assistant" ? <ChatMarkdown content={msg.content} /> : msg.content}
              </div>
            </div>
          ))}

          {pending && (
            <div className="ml-auto max-w-[90%] rounded-xl bg-blue-700 p-4 text-white">
              {pending}
            </div>
          )}

          {busy && (
            <div
              role="status"
              className="rounded-xl border bg-blue-50 p-4"
            >
              <p className="font-medium">
                {progress
                  ? `${progress.stage}: ${progress.status}`
                  : "Agent is working..."}
              </p>
              <button type="button" className="mt-2 text-sm underline"
                onClick={() => activeRequest.current?.abort()}>
                Stop waiting
              </button>

              {progress?.total !== undefined &&
                progress.completed !== undefined && (
                  <p className="mt-1 text-sm">
                    {progress.completed} / {progress.total}
                  </p>
                )}
            </div>
          )}

          {chat?.approval && (
            <ApprovalPanel
              key={chat.approval.checkpoint_id}
              approval={chat.approval}
              disabled={busy || needsSync}
              onSubmit={submitApproval}
            />
          )}

          {error && (
            <div className="rounded-lg bg-red-50 p-4 text-red-800">
              {error}

              {threadId && (
                <button
                  onClick={recoverHistory}
                  disabled={busy}
                  className="ml-3 underline"
                >
                  Recover conversation
                </button>
              )}
            </div>
          )}

          {chat?.status === "incomplete" && (
            <p className="text-sm text-amber-700">
              Previous execution is incomplete.
              Start a new conversation or investigate the
              saved checkpoint.
            </p>
          )}

        </section>

        <form
          className="mt-4 flex gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            void sendMessage();
          }}
        >
          <textarea
            value={message}
            onChange={(event) =>
              setMessage(event.target.value)
            }
            placeholder="Ask about job opportunities..."
            disabled={!canSend}
            rows={2}
            className="flex-1 resize-y rounded-xl border bg-white p-3 outline-none focus:border-blue-600 disabled:opacity-50"
          />

          <button
            type="submit"
            disabled={!canSend || !message.trim()}
            className="rounded-xl bg-blue-700 px-6 font-medium text-white disabled:opacity-40"
          >
            Send
          </button>
        </form>

      </div>

    </main>
  );
}
