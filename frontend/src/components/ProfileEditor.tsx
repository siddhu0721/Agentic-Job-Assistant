"use client";

import { useState } from "react";

import {
  parseResume,
  saveProfile,
  type CandidateProfile,
  type ProfileInput,
} from "@/lib/dashboard-api";


interface ProfileEditorProps {
  initialProfile: CandidateProfile | null;
}


export default function ProfileEditor({
  initialProfile,
}: ProfileEditorProps) {

  const initialText = initialProfile
    ? JSON.stringify(initialProfile, null, 2)
    : "";

  const [savedProfile, setSavedProfile] =
    useState(initialText);

  const [draft, setDraft] = useState(initialText);

  const [file, setFile] = useState<File | null>(null);

  const [action, setAction] =
    useState<"uploading" | "saving" | null>(null);

  const [error, setError] = useState("");

  const [message, setMessage] = useState("");

  const hasChanges = draft !== savedProfile;


  async function handleUpload() {

    if (!file || action) return;

    if (file.size > 5 * 1024 * 1024) {
      setError("PDF must be smaller than 5 MB");
      return;
    }

    if (!file.name.toLowerCase().endsWith(".pdf")) {
      setError("Only PDF resumes are supported");
      return;
    }

    if (
      hasChanges &&
      !window.confirm("Replace the unsaved profile draft?")
    ) {
      return;
    }

    setAction("uploading");
    setError("");
    setMessage("");

    try {
      const extracted = await parseResume(file);

      setDraft(
        JSON.stringify(extracted, null, 2)
      );

      setMessage(
        "Profile extracted. Review it before saving."
      );

    } catch (error) {

      setError(
        error instanceof Error
          ? error.message
          : "Resume extraction failed"
      );

    } finally {
      setAction(null);
    }
  }


  async function handleSave() {

    if (action) return;

    setError("");
    setMessage("");
    setAction("saving");

    try {
      const parsed: unknown = JSON.parse(draft);

      if (
        !parsed ||
        typeof parsed !== "object" ||
        Array.isArray(parsed)
      ) {
        throw new Error("Profile must be a JSON object");
      }

      const updated = await saveProfile(
        parsed as ProfileInput
      );

      const formatted = JSON.stringify(
        updated,
        null,
        2
      );

      setDraft(formatted);
      setSavedProfile(formatted);

      setMessage("Profile saved successfully.");

    } catch (error) {

      setError(
        error instanceof Error
          ? error.message
          : "Unable to save profile"
      );

    } finally {
      setAction(null);
    }
  }


  return (
    <section className="border rounded-xl p-5 space-y-5">

      <h2 className="text-xl font-semibold">
        Candidate Profile
      </h2>

      <div className="space-y-2">

        <label htmlFor="resume">
          Upload your resume
        </label>

        <input
          id="resume"
          type="file"
          accept=".pdf,application/pdf"
          disabled={action !== null}
          onChange={(event) => {
            setFile(event.target.files?.[0] ?? null);
            setError("");
            setMessage("");
          }}
          className="block border rounded p-2 w-full"
        />

        <p className="text-sm opacity-70">
          PDF only. Maximum 5 MB.
          Resume information is processed using Gemini.
        </p>

        <button
          onClick={handleUpload}
          disabled={!file || action !== null}
          className="bg-blue-600 text-white rounded px-4 py-2
                     disabled:opacity-50"
        >
          {action === "uploading"
            ? "Extracting profile..."
            : "Extract Profile"}
        </button>

      </div>

      <div>

        <div className="flex justify-between mb-2">
          <label htmlFor="profile-draft">
            Review extracted profile
          </label>

          {hasChanges && (
            <span className="text-yellow-600 text-sm">
              Unsaved changes
            </span>
          )}
        </div>

        <textarea
          id="profile-draft"
          value={draft}
          disabled={action !== null}
          onChange={(event) => {
            setDraft(event.target.value);
            setMessage("");
          }}
          rows={18}
          placeholder="Upload your resume to extract your profile"
          className="border rounded p-3 w-full font-mono text-sm"
        />

      </div>

      <div className="flex gap-3">

        <button
          onClick={handleSave}
          disabled={
            action !== null ||
            !draft.trim() ||
            !hasChanges
          }
          className="bg-green-600 text-white rounded px-4 py-2
                     disabled:opacity-50"
        >
          {action === "saving" ? "Saving..." : "Save Profile"}
        </button>

        <button
          onClick={() => {
            setDraft(savedProfile);
            setMessage("");
            setError("");
          }}
          disabled={!hasChanges || action !== null}
          className="border rounded px-4 py-2"
        >
          Discard Changes
        </button>

      </div>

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