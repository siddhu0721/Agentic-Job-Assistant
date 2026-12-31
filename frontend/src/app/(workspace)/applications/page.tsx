"use client";

import { useState } from "react";
import Link from "next/link";

import { getApplications } from "@/lib/dashboard-api";
import { useResource } from "@/hooks/useResource";


const statuses = [
  "Interested",
  "Applied",
  "Interviewing",
  "Offer",
  "Rejected",
  "Withdrawn",
];


export default function ApplicationsPage() {
  const {
    data,
    loading,
    error,
    refresh,
  } = useResource(getApplications);

  const [statusFilter, setStatusFilter] = useState("all");
  const [query, setQuery] = useState("");

  const applications = data ?? [];

  const filteredApplications = applications.filter((app) => {
    const matchesStatus =
      statusFilter === "all" ||
      app.status === statusFilter;

    const searchableText =
      `${app.company} ${app.role}`.toLowerCase();

    const matchesQuery = searchableText.includes(
      query.toLowerCase().trim()
    );

    return matchesStatus && matchesQuery;
  });

  return (
    <main className="max-w-6xl mx-auto p-6 space-y-6">

      <div className="flex justify-between items-center">
        <h1 className="text-3xl font-bold">
          Application Tracker
        </h1>

        <button
          onClick={refresh}
          disabled={loading}
          className="border rounded px-4 py-2"
        >
          Refresh
        </button>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-3 gap-4">

        {statuses.map((status) => (
          <button
            key={status}
            onClick={() => setStatusFilter(status)}
            className="border rounded-xl p-4 text-left"
          >
            <p>{status}</p>

            <p className="text-2xl font-semibold">
              {applications.filter(
                (app) => app.status === status
              ).length}
            </p>
          </button>
        ))}

      </div>

      <div className="flex flex-wrap gap-3">

        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search company or role"
          className="border rounded p-2 flex-1"
        />

        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="border rounded p-2"
        >
          <option value="all">All statuses</option>

          {statuses.map((status) => (
            <option key={status} value={status}>
              {status}
            </option>
          ))}
        </select>

      </div>

      {loading ? (
        <p>Loading applications...</p>
      ) : error ? (
        <p role="alert" className="text-red-500">{error}</p>
      ) : filteredApplications.length === 0 ? (
        <p>No matching applications found.</p>
      ) : (
        <div className="overflow-x-auto">

          <table className="w-full text-left border-collapse">

            <thead>
              <tr className="border-b">
                <th className="p-3">Company</th>
                <th className="p-3">Role</th>
                <th className="p-3">Status</th>
              </tr>
            </thead>

            <tbody>

              {filteredApplications.map((app) => (
                <tr key={app.id} className="border-b">
                  <td className="p-3">{app.company}</td>
                  <td className="p-3">{app.role}</td>

                  <td className="p-3">
                    <span className="border rounded px-2 py-1">
                      {app.status}
                    </span>
                  </td>
                </tr>
              ))}

            </tbody>
          </table>

        </div>
      )}

      <Link href="/" className="text-blue-500 underline">
        Manage applications using the agent
      </Link>

    </main>
  );
}