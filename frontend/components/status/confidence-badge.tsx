import { cn } from "@/lib/utils";

interface ConfidenceBadgeProps {
  /** Classifier confidence in the range 0.0 to 1.0, or null when AI was skipped. */
  readonly confidence: number | null;
  readonly className?: string;
}

/**
 * Classifier self-reported confidence.
 *
 * A null confidence means the AI stage was skipped for cost reasons, which is
 * shown explicitly rather than as zero — the distinction matters when auditing
 * why a server scored the way it did.
 */
export function ConfidenceBadge({ confidence, className }: ConfidenceBadgeProps) {
  if (confidence === null) {
    return (
      <span className={cn("text-foreground-muted text-table", className)}>
        Not classified
      </span>
    );
  }

  const percent = Math.round(Math.min(1, Math.max(0, confidence)) * 100);
  const tone =
    percent >= 80
      ? "text-success"
      : percent >= 60
        ? "text-warning"
        : "text-foreground-secondary";

  return (
    <span className={cn("text-table font-medium tabular-nums", tone, className)}>
      {percent}%
    </span>
  );
}
