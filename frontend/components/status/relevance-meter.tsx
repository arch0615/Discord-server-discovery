import { relevanceBand, relevanceBgClass, relevanceLabel } from "@/lib/relevance";
import { cn } from "@/lib/utils";

/**
 * Larger score visualisation for the server detail page
 * (design architecture.txt section 25).
 */
export function RelevanceMeter({
  score,
  className,
}: {
  readonly score: number;
  readonly className?: string;
}) {
  const clamped = Math.min(100, Math.max(0, score));
  const band = relevanceBand(clamped);

  return (
    <div className={className}>
      <div className="flex items-baseline gap-1.5">
        <span className="text-metric font-semibold tabular-nums">
          {Math.round(clamped)}
        </span>
        <span className="text-foreground-muted text-table">/ 100</span>
      </div>

      <div
        className="bg-surface-elevated mt-2 h-1.5 w-full overflow-hidden rounded-full"
        role="meter"
        aria-valuenow={Math.round(clamped)}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label="Relevance score"
      >
        <div
          className={cn("h-full rounded-full", relevanceBgClass[band])}
          style={{ width: `${clamped}%` }}
        />
      </div>

      <p className="text-foreground-secondary mt-1.5 text-table">
        {relevanceLabel(clamped)} match
      </p>
    </div>
  );
}
