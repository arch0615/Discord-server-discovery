"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { env } from "@/lib/env";
import { isActiveRoute, navigation } from "@/lib/navigation";
import { cn } from "@/lib/utils";

/**
 * Persistent desktop sidebar.
 *
 * Hidden below the tablet breakpoint; drawer navigation for small screens is
 * added with the component library. Icons are intentionally absent at this
 * stage — the Lucide set arrives with the component library phase, at which
 * point each item renders its `icon` name alongside the label.
 */
export function Sidebar() {
  const pathname = usePathname();

  return (
    <aside className="bg-sidebar border-border hidden w-(--sidebar-width) shrink-0 flex-col border-r md:flex">
      <div className="border-border flex h-(--header-height) items-center border-b px-5 font-semibold">
        {env.appName}
      </div>

      <nav className="overflow-y-auto px-3 py-4" aria-label="Main navigation">
        {navigation.map((section) => (
          <div key={section.title} className="mt-5 first:mt-0">
            <h2 className="text-muted px-2 pb-1.5 text-badge font-medium tracking-wider uppercase">
              {section.title}
            </h2>
            <ul>
              {section.items.map((item) => {
                const active = isActiveRoute(pathname, item.href);

                return (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      aria-current={active ? "page" : undefined}
                      className={cn(
                        "block rounded-control border-l-2 border-transparent px-2.5 py-1.5",
                        "text-body transition-colors",
                        active
                          ? "border-l-primary bg-primary-soft text-foreground"
                          : "text-secondary hover:bg-surface-hover hover:text-foreground",
                      )}
                    >
                      {item.label}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>
    </aside>
  );
}
