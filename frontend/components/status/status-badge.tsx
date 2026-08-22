import { cn } from "@/lib/utils";

/** Visual tone of a status badge, mapped to the semantic status tokens. */
export type StatusTone = "success" | "warning" | "danger" | "info" | "neutral";

const TONE_CLASS: Record<StatusTone, string> = {
  success: "bg-success-soft text-success",
  warning: "bg-warning-soft text-warning",
  danger: "bg-danger-soft text-danger-foreground",
  info: "bg-info-soft text-info",
  neutral: "bg-surface-elevated text-foreground-secondary",
};

const DOT_CLASS: Record<StatusTone, string> = {
  success: "bg-success",
  warning: "bg-warning",
  danger: "bg-danger",
  info: "bg-info",
  neutral: "bg-foreground-muted",
};

interface StatusBadgeProps {
  readonly tone: StatusTone;
  /** Always rendered. Status is never communicated by colour alone. */
  readonly label: string;
  /** Set false for badges that are purely textual, such as a language tag. */
  readonly dot?: boolean;
  readonly className?: string;
}

/**
 * Compact status badge (design architecture.txt section 42).
 *
 * The coloured dot is decorative — the label carries the meaning, satisfying
 * the accessibility rule in section 51 that colour is never the only signal.
 */
export function StatusBadge({ tone, label, dot = true, className }: StatusBadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex h-6 items-center gap-1.5 rounded-control px-2",
        "text-badge font-medium whitespace-nowrap",
        TONE_CLASS[tone],
        className,
      )}
    >
      {dot ? (
        <span
          aria-hidden="true"
          className={cn("size-1.5 shrink-0 rounded-full", DOT_CLASS[tone])}
        />
      ) : null}
      {label}
    </span>
  );
}
