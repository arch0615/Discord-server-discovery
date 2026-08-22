"use client";

import { usePathname } from "next/navigation";

import { allNavItems } from "@/lib/navigation";

import { UserMenu } from "./user-menu";

/**
 * Compact application header.
 *
 * Global search, the running-job indicator, notifications, and the user menu
 * are placeholders here; each is implemented by the phase that introduces its
 * backing data.
 */
export function Topbar() {
  const pathname = usePathname();
  const current = allNavItems.find(
    (item) => pathname === item.href || pathname.startsWith(`${item.href}/`),
  );

  return (
    <header className="bg-header border-border flex h-(--header-height) shrink-0 items-center justify-between border-b px-6">
      <nav aria-label="Breadcrumb">
        <span className="text-body font-medium">{current?.label ?? "Overview"}</span>
      </nav>

      <div className="flex items-center gap-3">
        <span className="text-foreground-muted text-table">Search…</span>
        <UserMenu />
      </div>
    </header>
  );
}
