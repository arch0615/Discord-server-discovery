/**
 * Sidebar navigation structure.
 *
 * Mirrors the grouping defined in `design architecture.txt` section 9. Icons are
 * referenced by their Lucide name and resolved by the sidebar component, so this
 * module stays free of JSX and can be imported from server components.
 */

export type NavIcon =
  | "LayoutDashboard"
  | "Server"
  | "Search"
  | "Users"
  | "Tags"
  | "SearchCode"
  | "Globe"
  | "Download"
  | "ScrollText"
  | "Settings";

export interface NavItem {
  /** Route the item links to. */
  readonly href: string;
  /** Label rendered in the sidebar. */
  readonly label: string;
  /** Lucide icon name resolved by the sidebar component. */
  readonly icon: NavIcon;
}

export interface NavSection {
  /** Muted uppercase heading shown above the group. */
  readonly title: string;
  readonly items: readonly NavItem[];
}

export const navigation: readonly NavSection[] = [
  {
    title: "Main",
    items: [
      { href: "/dashboard", label: "Dashboard", icon: "LayoutDashboard" },
      { href: "/servers", label: "Servers", icon: "Server" },
      { href: "/discovery", label: "Discovery", icon: "Search" },
    ],
  },
  {
    title: "Research",
    items: [
      { href: "/occupations", label: "Occupations", icon: "Users" },
      { href: "/keywords", label: "Keywords", icon: "Tags" },
      { href: "/queries", label: "Queries", icon: "SearchCode" },
      { href: "/sources", label: "Sources", icon: "Globe" },
    ],
  },
  {
    title: "Data",
    items: [
      { href: "/exports", label: "Exports", icon: "Download" },
      { href: "/logs", label: "Logs", icon: "ScrollText" },
    ],
  },
  {
    title: "System",
    items: [{ href: "/settings", label: "Settings", icon: "Settings" }],
  },
] as const;

/**
 * Returns true when `href` is the active route for `pathname`.
 *
 * `/servers` stays active while viewing `/servers/123`, but `/` never matches
 * everything.
 */
export function isActiveRoute(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}

/** Flat list of every navigable route, used for breadcrumbs and tests. */
export const allNavItems: readonly NavItem[] = navigation.flatMap(
  (section) => section.items,
);
