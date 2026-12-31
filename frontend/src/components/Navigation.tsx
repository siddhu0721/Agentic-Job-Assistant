"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { useAuth } from "@/contexts/AuthProvider";

const links = [
  { href: "/", label: "Agent Chat" },
  { href: "/jobs", label: "Job Discovery" },
  { href: "/applications", label: "Applications" },
  { href: "/alerts", label: "Alerts" },
  { href: "/profile", label: "Profile" },
];

export default function Navigation() {
  const pathname = usePathname();
  const { signOut } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  return (
    <nav aria-label="Workspace" className="flex flex-wrap items-center gap-4 border-b px-6 py-4">
      {links.map((link) => (
        <Link
          key={link.href}
          href={link.href}
          className={
            pathname === link.href
              ? "font-semibold text-blue-500"
              : "opacity-70"
          }
        >
          {link.label}
        </Link>
      ))}
      <button type="button" className="ml-auto underline disabled:opacity-50"
        disabled={busy} onClick={async () => {
          setBusy(true);
          setError("");
          try {
            await signOut();
          } catch {
            setError("Sign-out could not be confirmed. Check your session and try again.");
          } finally {
            setBusy(false);
          }
        }}>
        {busy ? "Signing out…" : "Sign out"}
      </button>
      {error && <p className="w-full text-red-600" role="alert">{error}</p>}
    </nav>
  );
}
