"use client";

import { useState } from "react";

import {
  getAlerts,
  markAlertRead,
  type AlertItem,
} from "@/lib/dashboard-api";

import { useResource } from "@/hooks/useResource";


export default function AlertsPage() {
  const {
    data: alerts,
    loading,
    error,
    refresh,
  } = useResource(getAlerts);

  const [pendingId, setPendingId] =
    useState<AlertItem["id"] | null>(null);

  const [actionError, setActionError] =
    useState<string | null>(null);


  async function handleMarkRead(id: AlertItem["id"]) {
    if (pendingId !== null) return;

    setPendingId(id);
    setActionError(null);

    try {
      await markAlertRead(id);
      refresh();

    } catch (error) {
      setActionError(
        error instanceof Error
          ? error.message
          : "Failed to update alert"
      );

    } finally {
      setPendingId(null);
    }
  }


  return (
    <main className="max-w-4xl mx-auto p-6 space-y-6">

      <div className="flex justify-between items-center">

        <h1 className="text-3xl font-bold">
          Job Alerts
        </h1>

        <button
          onClick={refresh}
          disabled={loading || pendingId !== null}
          className="border rounded px-4 py-2"
        >
          Refresh
        </button>

      </div>

      <p>{alerts?.length ?? 0} unread alerts</p>

      {actionError && (
        <p role="alert" className="text-red-500">
          {actionError}
        </p>
      )}

      {loading ? (
        <p>Loading alerts...</p>

      ) : error ? (
        <p role="alert">{error}</p>

      ) : !alerts?.length ? (
        <p>You&apos;re all caught up!</p>

      ) : (
        <div className="space-y-4">

          {alerts.map((alert) => (
            <article
              key={alert.id}
              className="border rounded-xl p-4 space-y-3"
            >
              <div>
                <h2 className="text-lg font-semibold">
                  {alert.job.title}
                </h2>

                <p>{alert.job.company}</p>

                <p className="text-sm opacity-70">
                  {alert.created_at}
                </p>
              </div>

              <div className="flex justify-end">

                <button
                  onClick={() => handleMarkRead(alert.id)}
                  disabled={pendingId !== null || loading}
                  className="border rounded px-3 py-2
                             disabled:opacity-50"
                >
                  {pendingId === alert.id
                    ? "Updating..."
                    : "Mark as read"}
                </button>

              </div>

            </article>
          ))}

        </div>
      )}

    </main>
  );
}
