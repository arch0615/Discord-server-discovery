"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { ErrorState } from "@/components/common/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useRelevanceDistribution } from "@/lib/api/hooks";

import { chartAxisProps, chartGridProps, ChartPanel } from "./chart-shell";
import { ChartTooltip } from "./chart-tooltip";

/**
 * How discovered servers distribute across the five relevance bands.
 *
 * This axis is ordered and carries reserved meaning, so it uses the product's
 * relevance status ramp rather than the categorical palette — the same colours
 * the score badges use in the table, so a reader who learns "green is
 * excellent" there reads it the same way here. Each bar is labelled with its
 * band name, so the bands are never distinguished by colour alone.
 *
 * All five ramp colours were checked against the chart surface and clear 3:1.
 *
 * Keyed by band name rather than by array position. A positional map silently
 * inverts the whole ramp if the API ever returns the bands in a different
 * order — which is exactly what happened when the endpoint began returning them
 * best-first, painting "Excellent" red and "Irrelevant" green.
 */
const BAND_COLORS: Record<string, string> = {
  excellent: "var(--color-relevance-excellent)",
  strong: "var(--color-relevance-strong)",
  possible: "var(--color-relevance-possible)",
  weak: "var(--color-relevance-weak)",
  irrelevant: "var(--color-relevance-irrelevant)",
};

/** The ramp colour for a band, whatever order the bands arrive in. */
export function bandColor(label: string): string {
  return BAND_COLORS[label.trim().toLowerCase()] ?? "var(--color-chart-1)";
}

export function RelevanceDistributionChart() {
  const query = useRelevanceDistribution();

  return (
    <ChartPanel
      title="Relevance distribution"
      subtitle="Servers per relevance band"
    >
      {query.isError ? (
        <ErrorState
          error={query.error}
          subject="the relevance distribution"
          onRetry={() => void query.refetch()}
        />
      ) : query.isPending ? (
        <Skeleton className="h-56 w-full" />
      ) : (
        <ResponsiveContainer width="100%" height={224}>
          <BarChart
            data={[...query.data]}
            // Left margin holds three-digit tick labels; a negative inset
            // clips them once counts pass 99.
            margin={{ top: 16, right: 8, bottom: 0, left: 0 }}
          >
            <CartesianGrid {...chartGridProps} />
            <XAxis dataKey="label" {...chartAxisProps} interval={0} />
            <YAxis {...chartAxisProps} width={48} allowDecimals={false} />
            <Tooltip
              content={<ChartTooltip />}
              cursor={{ fill: "var(--color-surface-hover)" }}
            />
            <Bar
              dataKey="value"
              name="Servers"
              radius={[4, 4, 0, 0]}
              maxBarSize={48}
            >
              {query.data.map((entry) => (
                <Cell key={entry.label} fill={bandColor(entry.label)} />
              ))}
              <LabelList
                dataKey="value"
                position="top"
                offset={6}
                className="fill-foreground-secondary"
                style={{ fontSize: 11 }}
                formatter={formatCountLabel}
              />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      )}
    </ChartPanel>
  );
}

/** LabelList hands over a renderable value; format only when it is numeric. */
function formatCountLabel(value: unknown): string {
  return typeof value === "number"
    ? value.toLocaleString("en-US")
    : String(value ?? "");
}
