import { relevanceBand, relevanceLabel, relevanceTextClass } from "@/lib/relevance";
import { cn } from "@/lib/utils";

interface RelevanceBadgeProps {
  /** Final relevance score, 0-100. */
  readonly score: number;
  /** Hide the band word to save horizontal space in dense tables. */
  readonly compact?: boolean;
  readonly className?: string;
}

/**
 * Relevance score indicator (design architecture.txt section 6).
 *
 * Renders as a coloured dot, the numeric score, and the band label. Entire
 * table rows are deliberately never tinted by score — only this badge is.
 */
export function RelevanceBadge({ score, compact = false, className }: RelevanceBadgeProps) {
  const band = relevanceBand(score);
  const label = relevanceLabel(score);
  const rounded = Math.round(score);

  return (
    <span
      className={cn("inline-flex items-center gap-1.5 whitespace-nowrap", className)}
      title={`${rounded} / 100 — ${label} match`}
    >
      <span
        aria-hidden="true"
        className={cn("size-1.5 shrink-0 rounded-full", relevanceTextClass[band])}
        style={{ backgroundColor: "currentColor" }}
      />
      <span className={cn("text-table font-medium tabular-nums", relevanceTextClass[band])}>
        {rounded}
      </span>
      {compact ? null : (
        <span className="text-foreground-secondary text-badge">{label}</span>
      )}
    </span>
  );
}
