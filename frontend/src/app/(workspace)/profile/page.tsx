"use client";

import ProfileEditor from "@/components/ProfileEditor";

import PreferencesEditor from "@/components/PreferencesEditor";

import { getProfileSettings } from "@/lib/dashboard-api";

import { useResource } from "@/hooks/useResource";


export default function ProfilePage() {

  const {
    data,
    loading,
    error,
    refresh,
  } = useResource(getProfileSettings);


  if (loading) {
    return <p className="p-6">Loading profile settings...</p>;
  }

  if (error || !data) {
    return (
      <main className="p-6 space-y-3">

        <p role="alert">
          {error ?? "Profile settings unavailable"}
        </p>

        <button
          onClick={refresh}
          className="border rounded px-4 py-2"
        >
          Retry
        </button>

      </main>
    );
  }

  return (
    <main className="max-w-5xl mx-auto p-6 space-y-6">

      <h1 className="text-3xl font-bold">
        Profile Settings
      </h1>

      <ProfileEditor
        initialProfile={data.profile}
      />

      <PreferencesEditor
        initialPreferences={data.preferences}
      />

    </main>
  );
}