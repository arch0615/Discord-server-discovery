"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { env } from "@/lib/env";
import { isActiveRoute, navigation } from "@/lib/navigation";

/**
 * Persistent desktop sidebar.
 *
 * Icons are intentionally absent at this stage — the Lucide icon set arrives
 * with the component library in a later phase, at which point each item renders
 * its `icon` name alongside the label.
 */
export function Sidebar() {
  const pathname = usePathname();

  return (
    <aside className="shell__sidebar">
      <div className="sidebar__brand">{env.appName}</div>

      <nav className="sidebar__nav" aria-label="Main navigation">
        {navigation.map((section) => (
          <div className="sidebar__section" key={section.title}>
            <h2 className="sidebar__section-title">{section.title}</h2>
            <ul>
              {section.items.map((item) => {
                const active = isActiveRoute(pathname, item.href);

                return (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      className={
                        active
                          ? "sidebar__link sidebar__link--active"
                          : "sidebar__link"
                      }
                      aria-current={active ? "page" : undefined}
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
