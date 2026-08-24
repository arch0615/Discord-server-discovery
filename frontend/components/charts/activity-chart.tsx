"use client";

import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { ErrorState } from "@/components/common/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useDiscoveryActivity } from "@/lib/api/hooks";

import { chartAxisProps, chartGridProps, ChartPanel } from "./chart-shell";
import { ChartTooltip } from "./chart-tooltip";

/**
 * Servers discovered per day (change over time).
 *
 * One series, so it takes categorical slot 1 and needs no legend — the panel
 * title names what is plotted. A crosshair and tooltip are present by default:
 * an on-screen chart is an interactive surface.
 */
export function DiscoveryActivityChart({
  days = 30,
  className,
}: {
  readonly days?: number;
  readonly className?: string;
}) {
  const query = useDiscoveryActivity(days);

  return (
    <ChartPanel
      title="Discovery activity"
      subtitle={`Servers discovered per day, last ${days} days`}
      className={className}
    >
      {query.isError ? (
        <ErrorState
          error={query.error}
          subject="discovery activity"
          onRetry={() => void query.refetch()}
        />
      ) : query.isPending ? (
        <Skeleton className="h-56 w-full" />
      ) : (
        <ResponsiveContainer width="100%" height={224}>
          <AreaChart
            data={[...query.data]}
            margin={{ top: 4, right: 8, bottom: 0, left: -18 }}
          >
            <defs>
              <linearGradient id="activity-fill" x1="0" y1="0" x2="0" y2="1">
                <stop
                  offset="0%"
                  stopColor="var(--color-chart-1)"
                  stopOpacity={0.28}
                />
                <stop
                  offset="100%"
                  stopColor="var(--color-chart-1)"
                  stopOpacity={0}
                />
              </linearGradient>
            </defs>

            <CartesianGrid {...chartGridProps} />
            <XAxis
              dataKey="date"
              {...chartAxisProps}
              tickFormatter={(value: string) =>
                new Date(value).toLocaleDateString("en-US", {
                  month: "short",
                  day: "numeric",
                })
              }
              minTickGap={24}
            />
            <YAxis {...chartAxisProps} width={48} allowDecimals={false} />
            <Tooltip
              content={<ChartTooltip />}
              cursor={{ stroke: "var(--color-border-strong)", strokeWidth: 1 }}
            />
            <Area
              // Straight segments, not a spline. These are whole communities
              // counted per day, and monotone interpolation draws a smooth
              // curve through them — inventing fractional counts between days
              // and, on a 0-1-0 pattern, dipping below zero. It also turns a
              // sparse series into what looks like a periodic wave.
              type="linear"
              dataKey="value"
              name="Servers"
              stroke="var(--color-chart-1)"
              strokeWidth={2}
              fill="url(#activity-fill)"
              activeDot={{
                r: 4,
                strokeWidth: 2,
                stroke: "var(--color-surface)",
              }}
              dot={false}
            />
          </AreaChart>
        </ResponsiveContainer>
      )}
    </ChartPanel>
  );
}
