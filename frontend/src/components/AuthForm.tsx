"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useAuth } from "@/contexts/AuthProvider";
import { AUTH_PASSWORD_MAX, REGISTRATION_PASSWORD_MIN, passwordLengthError } from "@/lib/auth-validation";

export default function AuthForm({ register = false }: { register?: boolean }) {
  const { status, signIn, refresh } = useAuth();
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (status === "ready") router.replace("/");
  }, [router, status]);

  return (
    <main className="mx-auto w-full max-w-md px-5 py-12">
      <h1 className="mb-6 text-2xl font-semibold">
        {register ? "Create an account" : "Sign in to Job Search Assistant"}
      </h1>
      <form className="space-y-4" onSubmit={async (event) => {
        event.preventDefault();
        const values = new FormData(event.currentTarget);
        const password = String(values.get("password") ?? "");
        const passwordError = passwordLengthError(password, register);
        if (passwordError) {
          setError(passwordError);
          return;
        }
        setBusy(true);
        setError("");
        try {
          await signIn({
            email: String(values.get("email")),
            password,
          }, register);
        } catch (cause) {
          setError(cause instanceof Error ? cause.message : "Could not sign in.");
        } finally {
          setBusy(false);
        }
      }}>
        <label className="block">
          Email
          <input className="mt-1 block w-full rounded border p-2"
            name="email" type="email" autoComplete="username" required />
        </label>
        <label className="block">
          Password
          <input className="mt-1 block w-full rounded border p-2"
            name="password" type="password" required
            autoComplete={register ? "new-password" : "current-password"} />
        </label>
        {register && <p className="text-sm">Use {REGISTRATION_PASSWORD_MIN} to {AUTH_PASSWORD_MAX} characters.</p>}
        {error && <p role="alert" className="text-red-600">{error}</p>}
        {status === "unavailable" && (
          <button type="button" className="underline" onClick={() => void refresh().catch(() => {})}>
            Retry session check
          </button>
        )}
        <button type="submit" className="block rounded bg-blue-700 px-4 py-2 text-white disabled:opacity-50"
          disabled={busy || status === "loading" || status === "ready"}>
          {busy ? "Please wait…" : register ? "Create account" : "Sign in"}
        </button>
        <Link className="underline" href={register ? "/login" : "/register"}>
          {register ? "Already registered? Sign in" : "Create an account"}
        </Link>
      </form>
    </main>
  );
}
