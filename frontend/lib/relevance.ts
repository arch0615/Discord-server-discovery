import type { RelevanceBand } from "./domain";

/**
 * Relevance score banding — the single source of truth for the UI.
 *
 * Thresholds come from docs/CONVENTIONS.md section 7 and must stay in step with
 * the backend's scoring module. Changing a boundary here without changing it
 * there will make the dashboard disagree with exports.
 */
const BANDS: readonly { readonly min: number; readonly band: RelevanceBand; readonly label: string }[] =
  [
    { min: 90, band: "excellent", label: "Excellent" },
    { min: 75, band: "strong", label: "Strong" },
    { min: 60, band: "possible", label: "Possible" },
    { min: 40, band: "weak", label: "Weak" },
    { min: 0, band: "irrelevant", label: "Irrelevant" },
  ] as const;

/** Maps a 0-100 score onto its band. Values outside the range are clamped. */
export function relevanceBand(score: number): RelevanceBand {
  const clamped = Math.min(100, Math.max(0, score));
  return BANDS.find((entry) => clamped >= entry.min)?.band ?? "irrelevant";
}

/** Human-readable label for a score, e.g. 92 -> "Excellent". */
export function relevanceLabel(score: number): string {
  const clamped = Math.min(100, Math.max(0, score));
  return BANDS.find((entry) => clamped >= entry.min)?.label ?? "Irrelevant";
}

/** Tailwind text-colour utility for a band. */
export const relevanceTextClass: Record<RelevanceBand, string> = {
  excellent: "text-relevance-excellent",
  strong: "text-relevance-strong",
  possible: "text-relevance-possible",
  weak: "text-relevance-weak",
  irrelevant: "text-relevance-irrelevant",
};

/** Tailwind background utility for a band, used by score meters. */
export const relevanceBgClass: Record<RelevanceBand, string> = {
  excellent: "bg-relevance-excellent",
  strong: "bg-relevance-strong",
  possible: "bg-relevance-possible",
  weak: "bg-relevance-weak",
  irrelevant: "bg-relevance-irrelevant",
};
