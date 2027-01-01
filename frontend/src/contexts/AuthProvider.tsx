"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import type { components } from "@/lib/generated-api";
import { API_URL, ApiError, apiFetch, onSessionChanged, responseError, setRequestOwner } from "@/lib/http";

type User = components["schemas"]["UserPublic"];
type Credentials = components["schemas"]["AuthCredentials"];
type Session = { status: "loading" | "anonymous" | "ready" | "unavailable"; user: User | null };

interface AuthContextValue extends Session {
  refresh: () => Promise<User | null>;
  signIn: (credentials: Credentials, register: boolean) => Promise<void>;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);
const SESSION_EVENT = "job-assistant-session-changed";

async function me(signal: AbortSignal): Promise<User | null> {
  const response = await apiFetch(API_URL + "/auth/me", { signal }, false);
  if (response.status === 401) return null;
  if (!response.ok) throw await responseError(response, "Could not verify your session.");
  return response.json();
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session>({ status: "loading", user: null });
  const activeCheck = useRef<AbortController | null>(null);
  const channel = useRef<BroadcastChannel | null>(null);
  const mutating = useRef(false);

  const refreshSession = useCallback(async (hideWorkspace = false) => {
    activeCheck.current?.abort();
    const check = new AbortController();
    activeCheck.current = check;
    if (hideWorkspace) {
      setRequestOwner(null);
      setSession({ status: "loading", user: null });
    }

    try {
      const user = await me(check.signal);
      if (!check.signal.aborted) {
        setRequestOwner(user?.id ?? null);
        setSession({ status: user ? "ready" : "anonymous", user });
      }
      return user;
    } catch (error) {
      if (check.signal.aborted) return null;
      setRequestOwner(null);
      setSession({ status: "unavailable", user: null });
      throw error;
    }
  }, []);

  useEffect(() => {
    let mounted = true;
    queueMicrotask(() => {
      if (mounted) void refreshSession().catch(() => {});
    });
    const recheck = (hideWorkspace = false) => {
      if (!mutating.current) void refreshSession(hideWorkspace).catch(() => {});
    };
    const unsubscribe = onSessionChanged(() => recheck(true));
    const onFocus = () => recheck();
    const onStorage = (event: StorageEvent) => {
      if (event.key === SESSION_EVENT) recheck(true);
    };
    if (typeof BroadcastChannel !== "undefined") {
      const authChannel = new BroadcastChannel(SESSION_EVENT);
      authChannel.onmessage = () => recheck(true);
      channel.current = authChannel;
    }
    window.addEventListener("storage", onStorage);
    window.addEventListener("focus", onFocus);
    return () => {
      mounted = false;
      activeCheck.current?.abort();
      unsubscribe();
      channel.current?.close();
      channel.current = null;
      window.removeEventListener("storage", onStorage);
      window.removeEventListener("focus", onFocus);
    };
  }, [refreshSession]);

  function announceChange() {
    if (channel.current) channel.current.postMessage("changed");
    else localStorage.setItem(SESSION_EVENT, String(Date.now()));
  }

  async function signIn(credentials: Credentials, register: boolean) {
    mutating.current = true;
    activeCheck.current?.abort();
    try {
      const options = {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(credentials),
      };
      if (register) {
        const response = await apiFetch(API_URL + "/auth/register", options, false);
        if (!response.ok) throw await responseError(response, "Registration failed.");
      }
      const response = await apiFetch(API_URL + "/auth/login", options, false);
      if (!response.ok) {
        const error = await responseError(response, "Sign-in failed.");
        if (register && error.status === 429) {
          throw new ApiError(429, `Your account was created. ${error.message} Then use Sign in.`, error.retryAfterSeconds);
        }
        throw error;
      }
      announceChange();
      if (!await refreshSession()) {
        throw new ApiError(401, "The session cookie was not accepted. Check the API origin and cookie settings.");
      }
    } finally {
      mutating.current = false;
    }
  }

  async function signOut() {
    mutating.current = true;
    activeCheck.current?.abort();
    try {
      const response = await apiFetch(API_URL + "/auth/logout", { method: "POST" });
      if (!response.ok) throw await responseError(response, "Sign-out could not be confirmed.");
      setRequestOwner(null);
      setSession({ status: "anonymous", user: null });
      announceChange();
    } catch (error) {
      // Hide the workspace while resolving whether the server received the request.
      await refreshSession(true).catch(() => {});
      throw error;
    } finally {
      mutating.current = false;
    }
  }

  return (
    <AuthContext.Provider value={{ ...session, refresh: refreshSession, signIn, signOut }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth requires AuthProvider");
  return context;
}
