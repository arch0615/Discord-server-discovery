/**
 * Display formatting helpers.
 *
 * All of these treat `null` as "not publicly available" and render it as an
 * em dash rather than a zero or an empty cell, so a missing member count is
 * never mistaken for a community with no members (use case UC-31).
 */

const EM_DASH = "—";

/** Compact member counts: 48231 -> "48.2K". */
export function formatCount(value: number | null | undefined): string {
  if (value === null || value === undefined) {
    return EM_DASH;
  }
  if (value < 1000) {
    return String(value);
  }
  if (value < 1_000_000) {
    const thousands = value / 1000;
    return `${thousands >= 100 ? Math.round(thousands) : thousands.toFixed(1)}K`;
  }
  return `${(value / 1_000_000).toFixed(1)}M`;
}

/** Exact counts with thousands separators, for detail pages and tooltips. */
export function formatExactCount(value: number | null | undefined): string {
  return value === null || value === undefined ? EM_DASH : value.toLocaleString("en-US");
}

/** Relative age: "2h ago", "3d ago". Falls back to a date beyond 30 days. */
export function formatRelativeTime(iso: string | null | undefined): string {
  if (!iso) {
    return EM_DASH;
  }

  const timestamp = Date.parse(iso);
  if (Number.isNaN(timestamp)) {
    return EM_DASH;
  }

  const seconds = Math.floor((Date.now() - timestamp) / 1000);

  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86_400) return `${Math.floor(seconds / 3600)}h ago`;

  const days = Math.floor(seconds / 86_400);
  if (days <= 30) return `${days}d ago`;

  return new Date(timestamp).toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

/** Absolute timestamp for tooltips and detail views. */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) {
    return EM_DASH;
  }
  const timestamp = Date.parse(iso);
  if (Number.isNaN(timestamp)) {
    return EM_DASH;
  }
  return new Date(timestamp).toLocaleString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Renders a possibly-absent string, e.g. an uninferred country. */
export function formatOptional(value: string | null | undefined): string {
  return value === null || value === undefined || value === "" ? EM_DASH : value;
}
