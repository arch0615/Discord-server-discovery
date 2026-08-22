"use client";

import type { TooltipContentProps } from "recharts";

/**
 * Dark tooltip surface (design architecture.txt section 53).
 *
 * Values wear text tokens rather than the series colour; a small colour swatch
 * beside the label carries identity instead.
 */
type ChartTooltipProps = Partial<TooltipContentProps<number, string>> & {
  /** Appended after each value, e.g. "%" or " servers". */
  readonly valueSuffix?: string;
};

export function ChartTooltip({
  active,
  payload,
  label,
  valueSuffix = "",
}: ChartTooltipProps) {
  if (!active || !payload || payload.length === 0) {
    return null;
  }

  return (
    <div className="rounded-control border-border-strong bg-surface-elevated border px-3 py-2 shadow-lg">
      {label !== undefined ? (
        <p className="text-foreground-secondary mb-1 text-caption">{String(label)}</p>
      ) : null}
      {payload.map((entry, index) => (
        <div key={index} className="flex items-center gap-2">
          <span
            aria-hidden="true"
            className="size-2 shrink-0 rounded-[2px]"
            style={{ backgroundColor: entry.color }}
          />
          <span className="text-foreground text-table font-medium tabular-nums">
            {typeof entry.value === "number"
              ? entry.value.toLocaleString("en-US")
              : entry.value}
            {valueSuffix}
          </span>
          {entry.name && payload.length > 1 ? (
            <span className="text-foreground-muted text-caption">{entry.name}</span>
          ) : null}
        </div>
      ))}
    </div>
  );
}
