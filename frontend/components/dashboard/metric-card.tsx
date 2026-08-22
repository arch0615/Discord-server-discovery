import Link from "next/link";

import { cn } from "@/lib/utils";

interface MetricCardProps {
  readonly label: string;
  readonly value: number | null | undefined;
  /** Supporting line, e.g. "+186 this week". */
  readonly detail?: string;
  /** Makes the whole card a link to a pre-filtered view (use case UC-89, UC-90). */
  readonly href?: string;
  readonly tone?: "default" | "success" | "warning" | "danger";
  readonly className?: string;
}

const TONE_CLASS = {
  default: "text-foreground",
  success: "text-success",
  warning: "text-warning",
  danger: "text-danger",
} as const;

/**
 * Dashboard stat tile (design architecture.txt section 16).
 *
 * A single headline number needs no plot — the number is the visualisation.
 * Cards that map to a filtered server view are links, so the metric is a route
 * into the data rather than a dead end.
 */
export function MetricCard({
  label,
  value,
  detail,
  href,
  tone = "default",
  className,
}: MetricCardProps) {
  const body = (
    <>
      <p className="text-foreground-secondary text-caption">{label}</p>
      <p className={cn("mt-2 text-metric font-semibold tabular-nums", TONE_CLASS[tone])}>
        {value === null || value === undefined ? "—" : value.toLocaleString("en-US")}
      </p>
      {detail ? (
        <p className="text-foreground-muted mt-1 text-caption">{detail}</p>
      ) : null}
    </>
  );

  const classes = cn(
    "rounded-card border-border bg-surface block border p-5",
    href && "hover:bg-surface-secondary hover:border-border-strong transition-colors",
    className,
  );

  return href ? (
    <Link href={href} className={classes}>
      {body}
    </Link>
  ) : (
    <div className={classes}>{body}</div>
  );
}
