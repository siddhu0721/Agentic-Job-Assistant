"use client";

import { useEffect, useState } from "react";

import JobCard from "@/components/JobCard";

import {
  getInventory,
  searchJobs,
  type InventoryRecord,
  type InventoryStatus,
  type SearchResponse,
} from "@/lib/dashboard-api";

import {
  getPreferences,
  // Keep the existing imports
} from "@/lib/dashboard-api";


export default function JobsPage() {
  const [inventory, setInventory] =
    useState<InventoryRecord[] | null>(null);

  const [status, setStatus] =
    useState<InventoryStatus>("all");

  const [refreshCount, setRefreshCount] = useState(0);

  const [inventoryError, setInventoryError] =
    useState<string | null>(null);

  const [searchError, setSearchError] =
    useState<string | null>(null);

    const [excluded, setExcluded] = useState(
    "Senior, Staff, Principal, Director"
    );

    const [loadingPreferences, setLoadingPreferences] =
    useState(false);

  const [roles, setRoles] = useState(
    "Software Engineer, AI Engineer, Data Scientist"
  );

  const [locations, setLocations] = useState(
    "India, Remote"
  );

  const [searching, setSearching] = useState(false);

  const [results, setResults] =
    useState<SearchResponse | null>(null);


  useEffect(() => {
    const controller = new AbortController();

    getInventory(status, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setInventory(data);
          setInventoryError(null);
        }
      })
      .catch((error: Error) => {
        if (!controller.signal.aborted) {
          setInventoryError(error.message);
        }
      });

    return () => controller.abort();
  }, [status, refreshCount]);


  function refreshInventory() {
    setInventory(null);
    setInventoryError(null);
    setRefreshCount((previous) => previous + 1);
  }


  async function handleSearch() {
    if (searching) return;

    const parseKeywords = (value: string) =>
      value
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean);

    const roleKeywords = parseKeywords(roles);

    if (!roleKeywords.length) {
      setSearchError("Enter at least one role keyword.");
      return;
    }

    setSearching(true);
    setSearchError(null);
    setResults(null);

    try {
      const data = await searchJobs({
        criteria: {
          role_keywords: roleKeywords,
          preferred_locations: parseKeywords(locations),
          excluded_title_keywords: parseKeywords(excluded),
        },
        max_results: 10,
      });

      setResults(data);
      refreshInventory();

    } catch (error) {
      setSearchError(
        error instanceof Error
          ? error.message
          : "Search failed"
      );

    } finally {
      setSearching(false);
    }
  }

  async function loadSavedPreferences() {

  setLoadingPreferences(true);
  setSearchError(null);

  try {
    const preferences = await getPreferences();

    if (!preferences) {
      setSearchError(
        "No saved preferences. Configure them in Profile Settings."
      );
      return;
    }

    setRoles(
      preferences.role_keywords?.join(", ") ?? ""
    );

    setLocations(
      preferences.preferred_locations?.join(", ") ?? ""
    );

    setExcluded(
      preferences.excluded_title_keywords?.join(", ") ?? ""
    );

  } catch (error) {

    setSearchError(
      error instanceof Error
        ? error.message
        : "Failed to load preferences"
    );

  } finally {
    setLoadingPreferences(false);
  }
}


  return (
    <main className="max-w-6xl mx-auto p-6 space-y-8">

      <h1 className="text-3xl font-bold">
        Job Discovery
      </h1>

      <form
        className="border rounded-xl p-5 space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          void handleSearch();
        }}
      >
        <label className="block">
          Role keywords

          <input
            value={roles}
            onChange={(e) => setRoles(e.target.value)}
            className="block border rounded p-2 w-full"
          />
        </label>

        <label className="block">
            Excluded title keywords

            <input
                value={excluded}
                onChange={(e) => setExcluded(e.target.value)}
                className="block border rounded p-2 w-full"
            />
        </label>

        <label className="block">
          Preferred locations

          <input
            value={locations}
            onChange={(e) => setLocations(e.target.value)}
            className="block border rounded p-2 w-full"
          />
        </label>

        <button
            type="button"
            onClick={loadSavedPreferences}
            disabled={loadingPreferences || searching}
            className="border rounded px-4 py-2"
            >
            {loadingPreferences
                ? "Loading preferences..."
                : "Use Saved Preferences"}
        </button>

        <button
          type="submit"
          disabled={searching}
          className="bg-blue-600 text-white rounded px-4 py-2
                     disabled:opacity-50"
        >
          {searching ? "Discovering jobs..." : "Search Jobs"}
        </button>
      </form>

      {searchError && (
        <p role="alert" className="text-red-500">
          {searchError}
        </p>
      )}

      {results && (
        <section className="space-y-4">

          <h2 className="text-2xl font-semibold">
            Ranked Results
          </h2>

          <p>
            Discovered: {results.discovered_count}
            {" | "}
            Analysed: {results.analyzed_count}
          </p>

          {results.failed_sources?.length > 0 && (
            <p className="text-yellow-600">
              Some job sources could not be reached.
            </p>
          )}

          {results.jobs.length === 0 && (
            <p>No matching jobs found.</p>
          )}

          <div className="grid md:grid-cols-2 gap-4">

            {results.jobs.map((ranked) => {
              const job = ranked.item.source_job;

              return (
                <JobCard
                  key={`${job.source}:${job.board_token}:${job.source_job_id}`}
                  job={job}
                  eligibility={ranked.eligibility_group}
                  score={ranked.relevance_score}
                />
              );
            })}

          </div>
        </section>
      )}

      <section className="space-y-4">

        <h2 className="text-2xl font-semibold">
          Job Inventory
        </h2>

        <div className="flex gap-3">

          <select
            value={status}
            onChange={(e) => {
              setInventory(null);
              setInventoryError(null);
              setStatus(e.target.value as InventoryStatus);
            }}
            className="border rounded p-2"
          >
            <option value="all">All jobs</option>
            <option value="observed">Observed</option>
            <option value="missing">Missing</option>
            <option value="unavailable">Unavailable</option>
          </select>

          <button
            onClick={refreshInventory}
            className="border rounded px-3"
          >
            Refresh
          </button>

        </div>

        {inventoryError ? (
          <p role="alert">{inventoryError}</p>
        ) : inventory === null ? (
          <p>Loading inventory...</p>
        ) : inventory.length === 0 ? (
          <p>No jobs found in inventory.</p>
        ) : (
          <div className="grid md:grid-cols-2 gap-4">

            {inventory.map((record) => {
              const job = record.job;

              return (
                <JobCard
                  key={`${job.source}:${job.board_token}:${job.source_job_id}`}
                  job={job}
                  inventoryStatus={record.status}
                />
              );
            })}

          </div>
        )}

      </section>

    </main>
  );
}