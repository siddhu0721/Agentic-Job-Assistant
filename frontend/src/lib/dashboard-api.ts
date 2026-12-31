import createClient from "openapi-fetch";
import type { paths } from "./generated-api";
import { API_URL, ApiError, apiFetch, responseError } from "./http";

const api = createClient<paths>({
  baseUrl: API_URL,
  fetch: apiFetch,
});

export type InventoryRecord =
  paths["/jobs"]["get"]["responses"][200]["content"]["application/json"][number];

export type DiscoveredJob = InventoryRecord["job"];

export type SearchRequest = NonNullable<
  paths["/jobs/search"]["post"]["requestBody"]
>["content"]["application/json"];

export type SearchResponse =
  paths["/jobs/search"]["post"]["responses"][200]["content"]["application/json"];

export type InventoryStatus =
  | "observed"
  | "missing"
  | "unavailable"
  | "all";


export async function getInventory(
  status: InventoryStatus = "all",
  signal?: AbortSignal
) {
  const { data, response } = await api.GET("/jobs", {
    params: {
      query: status === "all" ? {} : { status },
    },
    signal,
    cache: "no-store",
  });

  if (!response.ok || data === undefined) {
    throw new Error(
      `Failed to load jobs (${response.status})`
    );
  }

  return data;
}


export async function searchJobs(body: SearchRequest) {
  const { data, error, response } = await api.POST("/jobs/search", {
    body,
  });

  if (!response.ok || data === undefined) {
    throw new ApiError(
      response.status,
      typeof error?.detail === "string" ? error.detail : `Job search failed (${response.status})`
    );
  }

  return data;
}

export type ApplicationRecord =
  paths["/applications"]["get"]["responses"][200]["content"]["application/json"][number];

export type AlertItem =
  paths["/alerts"]["get"]["responses"][200]["content"]["application/json"][number];


export async function getApplications(signal?: AbortSignal) {
  const { data, response } = await api.GET("/applications", {
    signal,
    cache: "no-store",
  });

  if (!response.ok || data === undefined) {
    throw new Error(
      `Failed to load applications (${response.status})`
    );
  }

  return data;
}


export async function getAlerts(signal?: AbortSignal) {
  const { data, response } = await api.GET("/alerts", {
    signal,
    cache: "no-store",
  });

  if (!response.ok || data === undefined) {
    throw new Error(
      `Failed to load alerts (${response.status})`
    );
  }

  return data;
}


export async function markAlertRead(
  alertId: AlertItem["id"]
) {
  const { response } = await api.PATCH(
    "/alerts/{alert_id}/read",
    {
      params: {
        path: {
          alert_id: alertId,
        },
      },
    }
  );

  if (!response.ok) {
    throw new Error(
      `Failed to mark alert as read (${response.status})`
    );
  }
}

export type CandidateProfile =
  paths["/profile"]["put"]["responses"][200]["content"]["application/json"];

export type ProfileInput = NonNullable<
  paths["/profile"]["put"]["requestBody"]
>["content"]["application/json"];


export type JobPreferences =
  paths["/profile/preferences"]["put"]["responses"][200]["content"]["application/json"];

export type PreferencesInput = NonNullable<
  paths["/profile/preferences"]["put"]["requestBody"]
>["content"]["application/json"];

export async function getProfile(signal?: AbortSignal) {

  const { data, response } = await api.GET("/profile", {
    signal,
    cache: "no-store",
  });

  if (!response.ok || data === undefined) {
    throw new Error("Failed to load profile");
  }

  return data;
}


export async function saveProfile(profile: ProfileInput) {

  const { data, response } = await api.PUT("/profile", {
    body: profile,
  });

  if (!response.ok || data === undefined) {
    throw new Error(
      `Unable to save profile (${response.status})`
    );
  }

  return data;
}

export async function getPreferences(
  signal?: AbortSignal
) {

  const { data, response } = await api.GET(
    "/profile/preferences",
    {
      signal,
      cache: "no-store",
    }
  );

  if (!response.ok || data === undefined) {
    throw new Error("Failed to load preferences");
  }

  return data;
}


export async function savePreferences(
  preferences: PreferencesInput
) {

  const { data, response } = await api.PUT(
    "/profile/preferences",
    {
      body: preferences,
    }
  );

  if (!response.ok || data === undefined) {
    throw new Error(
      `Unable to save preferences (${response.status})`
    );
  }

  return data;
}

export async function parseResume(
  file: File
): Promise<CandidateProfile> {

  const formData = new FormData();

  formData.append("file", file);

  const response = await apiFetch(
    `${API_URL}/profile/parse-resume`,
    {
        method: "POST",
        body: formData,
    }
  );

  if (!response.ok) {
    throw await responseError(response, "Resume extraction failed.");
  }

  return await response.json() as CandidateProfile;
}

export async function getProfileSettings(
  signal?: AbortSignal
) {

  const [profile, preferences] = await Promise.all([
    getProfile(signal),
    getPreferences(signal),
  ]);

  return {
    profile,
    preferences,
  };
}
