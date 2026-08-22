"use client";

import { usePathname } from "next/navigation";

import { allNavItems } from "@/lib/navigation";

/**
 * Compact application header.
 *
 * Global search, running-job indicator, notifications, and the user menu are
 * placeholders here; each is implemented by the phase that introduces its
 * backing data.
 */
export function Topbar() {
  const pathname = usePathname();
  const current = allNavItems.find(
    (item) => pathname === item.href || pathname.startsWith(`${item.href}/`),
  );

  return (
    <header className="shell__header">
      <nav aria-label="Breadcrumb">
        <span style={{ fontSize: 14, fontWeight: 500 }}>
          {current?.label ?? "Overview"}
        </span>
      </nav>

      <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
        <span style={{ fontSize: 13, color: "#71717a" }}>Search…</span>
        <span style={{ fontSize: 13, color: "#71717a" }}>Admin</span>
      </div>
    </header>
  );
}
