"use client";

import {
  CircleAlert,
  CircleCheck,
  CircleSlash,
  Clock,
  RefreshCw,
} from "lucide-react";

import { ErrorState } from "@/components/common/error-state";
import { LoadingRows } from "@/components/common/loading-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { useSourceAdapterHealth, useSources } from "@/lib/api/hooks";
import type { SourceStatus } from "@/lib/domain";

const STATUS: Record<
  SourceStatus,
  { label: string; tone: string; icon: typeof CircleCheck }
> = {
  healthy: { label: "Healthy", tone: "text-success", icon: CircleCheck },
  degraded: { label: "Degraded", tone: "text-warning", icon: CircleAlert },
  rate_limited: { label: "Rate limited", tone: "text-warning", icon: Clock },
  unavailable: { label: "Unavailable", tone: "text-danger", icon: CircleAlert },
  disabled: {
    label: "Not configured",
    tone: "text-muted-foreground",
    icon: CircleSlash,
  },
};

const SOURCE_LABELS: Record<string, string> = {
  search_engine: "Search API",
  reddit: "Reddit",
  directory: "Discord directories",
  forum: "Forums",
  website: "Websites",
  manual: "Manual entry",
};

/**
 * What each source is doing right now (use cases UC-47, UC-60).
 *
 * Health and availability are shown together because they answer different
 * questions an operator asks in the same breath: "can I use this source" is
 * configuration, "is it working" is live state, and a source can be perfectly
 * configured and still rate limited.
 */
export function SourceHealthPanel() {
  const catalogue = useSources();
  const health = useSourceAdapterHealth();

  const byName = new Map(
    (health.data ?? []).map((entry) => [entry.source_type, entry]),
  );

  if (catalogue.isError) {
    return (
      <ErrorState
        error={catalogue.error}
        subject="the source catalogue"
        onRetry={() => void catalogue.refetch()}
      />
    );
  }

  if (catalogue.isPending) {
    return <LoadingRows rows={4} />;
  }

  const searchable = catalogue.data.filter((source) => source.searchable);
  const planned = catalogue.data.filter((source) => !source.searchable);

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-muted-foreground text-sm">
          Each source runs independently. One failing never fails a discovery
          job — its results are simply missing from that run.
        </p>
        <Button
          variant="secondary"
          size="sm"
          disabled={health.isFetching}
          onClick={() => void health.refetch()}
        >
          <RefreshCw
            className={health.isFetching ? "size-4 animate-spin" : "size-4"}
            aria-hidden
          />
          Refresh
        </Button>
      </div>

      {health.isError ? (
        <ErrorState error={health.error} subject="source health" />
      ) : null}

      <div className="grid gap-3 md:grid-cols-2">
        {searchable.map((source) => {
          const live = byName.get(source.source_type);
          const status = live ? STATUS[live.status] : STATUS.disabled;
          const Icon = status.icon;

          return (
            <Card key={source.source_type}>
              <CardHeader>
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <CardTitle>
                      {SOURCE_LABELS[source.source_type] ?? source.name}
                    </CardTitle>
                    <CardDescription>{source.description}</CardDescription>
                  </div>
                  <span
                    className={`flex shrink-0 items-center gap-1.5 text-xs ${status.tone}`}
                  >
                    <Icon className="size-3.5" aria-hidden />
                    {status.label}
                  </span>
                </div>
              </CardHeader>

              <CardContent className="text-muted-foreground space-y-1 text-xs">
                <p>{live?.detail ?? source.reason ?? "No detail reported."}</p>
                <p>
                  Adapter <span className="font-mono">{source.name}</span>
                </p>
              </CardContent>
            </Card>
          );
        })}
      </div>

      {planned.length > 0 ? (
        <Card>
          <CardHeader>
            <CardTitle>Not yet available</CardTitle>
            <CardDescription>
              These sources exist in the data model — a community can be
              attributed to one — but nothing searches them yet.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-2">
            {planned.map((source) => (
              <Badge key={source.source_type} variant="secondary">
                {SOURCE_LABELS[source.source_type] ?? source.source_type}
              </Badge>
            ))}
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
