"use client";

import { useState } from "react";

import {
  savePreferences,
  type JobPreferences,
  type PreferencesInput,
} from "@/lib/dashboard-api";


interface PreferencesEditorProps {
  initialPreferences: JobPreferences | null;
}


export default function PreferencesEditor({
  initialPreferences,
}: PreferencesEditorProps) {

  const [stored, setStored] =
    useState(initialPreferences);

  const [roles, setRoles] = useState(
    initialPreferences?.role_keywords?.join(", ") ?? ""
  );

  const [locations, setLocations] = useState(
    initialPreferences?.preferred_locations?.join(", ") ?? ""
  );

  const [excluded, setExcluded] = useState(
    initialPreferences?.excluded_title_keywords?.join(", ") ?? ""
  );

  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");


  function parseKeywords(value: string) {
    return [...new Set(
      value
        .split(",")
        .map((keyword) => keyword.trim())
        .filter(Boolean)
    )];
  }


  async function handleSave() {

    if (saving) return;

    const roleKeywords = parseKeywords(roles);

    if (!roleKeywords.length) {
      setError("Enter at least one target role");
      return;
    }

    setSaving(true);
    setMessage("");
    setError("");

    try {

      const preferences: PreferencesInput = {
        ...(stored ?? {}),
        role_keywords: roleKeywords,
        preferred_locations: parseKeywords(locations),
        excluded_title_keywords: parseKeywords(excluded),
      };

      const data = await savePreferences(preferences);

      setStored(data);

      setRoles(data.role_keywords?.join(", ") ?? "");
      setLocations(data.preferred_locations?.join(", ") ?? "");
      setExcluded(
        data.excluded_title_keywords?.join(", ") ?? ""
      );

      setMessage("Preferences saved successfully.");

    } catch (error) {

      setError(
        error instanceof Error
          ? error.message
          : "Unable to save preferences"
      );

    } finally {
      setSaving(false);
    }
  }


  return (
    <section className="border rounded-xl p-5 space-y-4">

      <h2 className="text-xl font-semibold">
        Job Preferences
      </h2>

      <label className="block">
        Target roles

        <input
          value={roles}
          disabled={saving}
          onChange={(e) => {
            setRoles(e.target.value);
            setMessage("");
          }}
          placeholder="Software Engineer, AI Engineer"
          className="block border rounded p-2 w-full"
        />
      </label>

      <label className="block">
        Preferred locations

        <input
          value={locations}
          disabled={saving}
          onChange={(e) => {
            setLocations(e.target.value);
            setMessage("");
          }}
          placeholder="India, Remote, Bengaluru"
          className="block border rounded p-2 w-full"
        />
      </label>

      <label className="block">
        Excluded title keywords

        <input
          value={excluded}
          disabled={saving}
          onChange={(e) => {
            setExcluded(e.target.value);
            setMessage("");
          }}
          placeholder="Senior, Staff, Principal"
          className="block border rounded p-2 w-full"
        />
      </label>

      <p className="text-sm opacity-70">
        Separate multiple keywords using commas.
      </p>

      <button
        onClick={handleSave}
        disabled={saving}
        className="bg-blue-600 text-white rounded px-4 py-2
                   disabled:opacity-50"
      >
        {saving ? "Saving..." : "Save Preferences"}
      </button>

      {error && (
        <p role="alert" className="text-red-500">
          {error}
        </p>
      )}

      {message && (
        <p role="status" className="text-green-600">
          {message}
        </p>
      )}

    </section>
  );
}