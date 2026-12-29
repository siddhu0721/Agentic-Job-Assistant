"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const links = [
  { href: "/", label: "Agent Chat" },
  { href: "/jobs", label: "Job Discovery" },
  { href: "/applications", label: "Applications" },
  { href: "/alerts", label: "Alerts" },
  { href: "/profile", label: "Profile" },
];

export default function Navigation() {
  const pathname = usePathname();

  return (
    <nav className="flex gap-6 border-b px-6 py-4">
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
    </nav>
  );
}