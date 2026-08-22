import { cn } from "@/lib/utils";

interface ChartPanelProps {
  readonly title: string;
  /** Names what the single series measures, so no legend box is needed. */
  readonly subtitle?: string;
  readonly action?: React.ReactNode;
  readonly children: React.ReactNode;
  readonly className?: string;
}

/**
 * Framing for a dashboard chart: title, optional subtitle, and a fixed-height
 * plot area. A single-series chart carries no legend — the title names the
 * series (see the accessibility rule on identity encoding).
 */
export function ChartPanel({
  title,
  subtitle,
  action,
  children,
  className,
}: ChartPanelProps) {
  return (
    <section
      className={cn("rounded-card border-border bg-surface border p-5", className)}
    >
      <header className="mb-4 flex items-start justify-between gap-3">
        <div>
          <h2 className="text-body font-semibold">{title}</h2>
          {subtitle ? (
            <p className="text-foreground-muted mt-0.5 text-caption">{subtitle}</p>
          ) : null}
        </div>
        {action}
      </header>
      {children}
    </section>
  );
}

/** Axis and grid styling shared by every chart, kept recessive on purpose. */
export const chartAxisProps = {
  stroke: "var(--color-chart-axis)",
  fontSize: 11,
  tickLine: false,
  axisLine: false,
} as const;

export const chartGridProps = {
  stroke: "var(--color-chart-grid)",
  strokeDasharray: "3 3",
  vertical: false,
} as const;
