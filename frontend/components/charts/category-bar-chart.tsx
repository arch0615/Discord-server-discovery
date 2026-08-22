"use client";

import type { UseQueryResult } from "@tanstack/react-query";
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
import type { CategoryCount } from "@/lib/api/types";

import { chartAxisProps, chartGridProps, ChartPanel } from "./chart-shell";
import { ChartTooltip } from "./chart-tooltip";

interface CategoryBarChartProps {
  readonly title: string;
  readonly subtitle?: string;
  readonly query: UseQueryResult<readonly CategoryCount[]>;
  /** Bars beyond this are folded into a single "Other" bar. */
  readonly limit?: number;
  readonly height?: number;
  /** Per-bar colours for an ordered scale. Omit for nominal categories. */
  readonly colors?: readonly string[];
}

/**
 * Horizontal bars for a categorical breakdown.
 *
 * Nominal categories (occupations, sources, countries) are one series, so every
 * bar takes the same slot-1 hue: bar length already encodes magnitude, and
 * spending the identity channel to re-encode it would be wasted. An ordered
 * scale passes explicit `colors`.
 *
 * Categories past `limit` fold into "Other" rather than growing the palette.
 */
export function CategoryBarChart({
  title,
  subtitle,
  query,
  limit = 8,
  height = 224,
  colors,
}: CategoryBarChartProps) {
  const data = foldTail(query.data ?? [], limit);

  return (
    <ChartPanel title={title} subtitle={subtitle}>
      {query.isError ? (
        <ErrorState
          error={query.error}
          subject={title.toLowerCase()}
          onRetry={() => void query.refetch()}
        />
      ) : query.isPending ? (
        <Skeleton className="w-full" style={{ height }} />
      ) : data.length === 0 ? (
        <p className="text-foreground-muted py-10 text-center text-table">
          No data yet.
        </p>
      ) : (
        <ResponsiveContainer width="100%" height={height}>
          <BarChart
            data={data}
            layout="vertical"
            margin={{ top: 0, right: 36, bottom: 0, left: 4 }}
            barCategoryGap={6}
          >
            <CartesianGrid {...chartGridProps} horizontal={false} vertical />
            <XAxis type="number" hide allowDecimals={false} />
            <YAxis
              type="category"
              dataKey="label"
              {...chartAxisProps}
              width={120}
              interval={0}
            />
            <Tooltip
              content={<ChartTooltip />}
              cursor={{ fill: "var(--color-surface-hover)" }}
            />
            <Bar dataKey="value" name="Servers" radius={[0, 4, 4, 0]} maxBarSize={18}>
              {data.map((entry, index) => (
                <Cell
                  key={entry.label}
                  fill={colors?.[index] ?? "var(--color-chart-1)"}
                />
              ))}
              <LabelList
                dataKey="value"
                position="right"
                offset={8}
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

/**
 * Keeps the largest `limit` categories and sums the remainder into "Other",
 * so the chart never needs a ninth colour.
 */
function foldTail(
  data: readonly CategoryCount[],
  limit: number,
): readonly CategoryCount[] {
  if (data.length <= limit) {
    return [...data].sort((a, b) => b.value - a.value);
  }

  const sorted = [...data].sort((a, b) => b.value - a.value);
  const head = sorted.slice(0, limit - 1);
  const tail = sorted.slice(limit - 1);
  const otherTotal = tail.reduce((sum, entry) => sum + entry.value, 0);

  return [...head, { label: "Other", value: otherTotal }];
}

/** LabelList hands over a renderable value; format only when it is numeric. */
function formatCountLabel(value: unknown): string {
  return typeof value === "number" ? value.toLocaleString("en-US") : String(value ?? "");
}
