"use client";

import { useState } from "react";
import type { PendingApproval } from "@/lib/types";

interface Props {
  approval: PendingApproval;
  disabled: boolean;

  onSubmit: (
    decisions: Record<string, boolean>
  ) => void;
}

export default function ApprovalPanel({
  approval,
  disabled,
  onSubmit,
}: Props) {
  const [decisions, setDecisions] = useState<
    Record<string, boolean>
  >({});

  const complete = approval.calls.every(
    (call) => call.id in decisions
  );

  return (
    <section className="rounded-xl border border-amber-300 bg-amber-50 p-5 text-slate-900">
      <h2 className="font-semibold">
        Your approval is required
      </h2>

      <p className="mt-1 text-sm text-slate-600">
        Review each operation before allowing execution.
      </p>

      {approval.calls.map((call) => (
        <div
          key={call.id}
          className="mt-4 rounded-lg border bg-white p-4"
        >
          <h3 className="font-medium">
            {call.name}
          </h3>

          <pre className="mt-2 whitespace-pre-wrap break-words text-sm">
            {JSON.stringify(call.args, null, 2)}
          </pre>

          <div className="mt-3 flex gap-2">
            {[true, false].map((decision) => (
              <button
                key={String(decision)}
                type="button"
                disabled={disabled}
                aria-pressed={
                  decisions[call.id] === decision
                }
                onClick={() =>
                  setDecisions((previous) => ({
                    ...previous,
                    [call.id]: decision,
                  }))
                }
                className={`rounded-lg border px-4 py-2 text-sm ${
                  decisions[call.id] === decision
                    ? decision
                      ? "bg-green-700 text-white"
                      : "bg-red-700 text-white"
                    : "bg-white"
                }`}
              >
                {decision ? "Approve" : "Reject"}
              </button>
            ))}
          </div>
        </div>
      ))}

      <button
        disabled={disabled || !complete}
        onClick={() => onSubmit(decisions)}
        className="mt-4 w-full rounded-lg bg-slate-900 py-2.5 text-white disabled:opacity-40"
      >
        Submit decisions
      </button>
    </section>
  );
}