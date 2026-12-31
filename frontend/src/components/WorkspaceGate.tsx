"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import Navigation from "@/components/Navigation";
import { useAuth } from "@/contexts/AuthProvider";

export default function WorkspaceGate({ children }: { children: React.ReactNode }) {
  const { status, user, refresh } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (status === "anonymous") router.replace("/login");
  }, [router, status]);

  if (status === "unavailable") {
    return (
      <main className="mx-auto max-w-xl p-6">
        <p role="alert">Could not verify your session.</p>
        <button className="underline" onClick={() => void refresh().catch(() => {})}>Retry</button>
      </main>
    );
  }

  if (!user) return <p role="status" className="p-6">Checking your session…</p>;

  return (
    <div key={user.id}>
      <Navigation />
      {children}
    </div>
  );
}
