"use client";

import { ArrowRight, Square } from "lucide-react";
import Link from "next/link";

import { describeError, ErrorState } from "@/components/common/error-state";
import { LoadingRows } from "@/components/common/loading-state";
import { JobStatus } from "@/components/status";
import { Button } from "@/components/ui/button";
import { useDiscoveryJob, useStopDiscovery } from "@/lib/api/hooks";
import type { DiscoveryJob } from "@/lib/api/types";
import { formatDateTime, formatRelativeTime } from "@/lib/format";
import { cn } from "@/lib/utils";

/** Live job monitoring (design architecture.txt sections 28 and 29). */
export function JobProgress({ jobId }: { readonly jobId: number }) {
  const query = useDiscoveryJob(jobId);
  const stop = useStopDiscovery();

  if (query.isError) {
    return (
      <ErrorState
        error={query.error}
        subject="this job"
        onRetry={() => void query.refetch()}
      />
    );
  }

  if (query.isPending) {
    return <LoadingRows rows={5} />;
  }

  const job = query.data;

  return (
    <div className="space-y-4">
      <header className="rounded-card border-border bg-surface flex flex-wrap items-start justify-between gap-4 border p-5">
        <div>
          <div className="flex items-center gap-2.5">
            <h2 className="text-section font-semibold">Discovery #{job.id}</h2>
            <JobStatus status={job.status} />
          </div>
          <p className="text-foreground-secondary mt-1 text-table">
            {job.occupation_name ?? "Unknown occupation"}
            {job.country ? ` · ${job.country}` : ""}
            {job.language ? ` · ${job.language}` : ""}
          </p>
          <p className="text-foreground-muted mt-0.5 text-caption">
            Started {formatRelativeTime(job.started_at)}
            {job.completed_at
              ? ` · finished ${formatDateTime(job.completed_at)}`
              : ""}
          </p>
        </div>

        {!job.is_terminal ? (
          <Button
            variant="secondary"
            size="sm"
            disabled={stop.isPending}
            onClick={() => stop.mutate(job.id)}
          >
            <Square />
            {stop.isPending ? "Stopping…" : "Stop"}
          </Button>
        ) : null}
      </header>

      {stop.isError ? (
        <p
          role="alert"
          className="bg-danger-soft text-danger-foreground rounded-control px-3 py-2 text-table"
        >
          {describeError(stop.error)}
        </p>
      ) : null}

      <section className="rounded-card border-border bg-surface border p-5">
        <div className="mb-2 flex items-baseline justify-between gap-3">
          <h3 className="text-body font-semibold">Progress</h3>
          <span className="text-foreground-secondary text-table tabular-nums">
            {job.queries_processed} / {job.queries_total} queries
          </span>
        </div>

        <div
          className="bg-surface-elevated h-2 w-full overflow-hidden rounded-full"
          role="progressbar"
          aria-valuenow={Math.round(job.progress * 100)}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-label="Discovery progress"
        >
          <div
            className={cn(
              "h-full rounded-full transition-[width] duration-500",
              job.status === "failed" ? "bg-danger" : "bg-primary",
            )}
            style={{ width: `${Math.round(job.progress * 100)}%` }}
          />
        </div>

        {job.is_terminal ? null : (
          <p className="text-foreground-muted mt-2 text-caption">
            Results appear as they are found — there is no need to wait for the
            run to finish.
          </p>
        )}
      </section>

      <Pipeline job={job} />

      <section className="rounded-card border-border bg-surface border p-5">
        <h3 className="mb-3 text-body font-semibold">Configuration</h3>
        <dl className="grid grid-cols-2 gap-x-8 gap-y-2 sm:grid-cols-4">
          <Detail label="Sources">
            {job.sources.length > 0
              ? job.sources.map((s) => s.replace(/_/g, " ")).join(", ")
              : "—"}
          </Detail>
          <Detail label="Query budget">{job.queries_total}</Detail>
          <Detail label="Duplicates skipped">{job.duplicates_skipped}</Detail>
          <Detail label="Errors">
            <span className={job.errors > 0 ? "text-warning" : undefined}>
              {job.errors}
            </span>
          </Detail>
        </dl>
      </section>
    </div>
  );
}

/**
 * The funnel, stage by stage (design architecture.txt section 29,
 * use case UC-41).
 *
 * Shown as a sequence rather than a set of unrelated counters, because the
 * useful question is *where* the numbers collapse. A run that searched a
 * thousand pages and found two invites has a different problem from one that
 * found two hundred invites and classified none of them as relevant.
 */
function Pipeline({ job }: { readonly job: DiscoveryJob }) {
  const stages = [
    { label: "Queries", value: job.queries_processed },
    { label: "Results", value: job.search_results },
    { label: "Pages", value: job.pages_crawled },
    { label: "Invites", value: job.invites_found },
    { label: "Communities", value: job.unique_servers },
    { label: "Relevant", value: job.relevant_servers, highlight: true },
  ];

  return (
    <section className="rounded-card border-border bg-surface border p-5">
      <h3 className="mb-1 text-body font-semibold">Pipeline</h3>
      <p className="text-foreground-secondary mb-4 text-caption">
        Where the numbers narrow tells you which stage to look at.
      </p>

      <ol className="flex flex-wrap items-stretch gap-2">
        {stages.map((stage, index) => (
          <li key={stage.label} className="flex items-center gap-2">
            <div
              className={cn(
                "rounded-control border px-3 py-2 text-center",
                stage.highlight
                  ? "border-primary-border bg-primary-soft"
                  : "border-border bg-surface-secondary",
              )}
            >
              <p
                className={cn(
                  "text-body font-semibold tabular-nums",
                  stage.highlight && "text-primary-icon",
                )}
              >
                {stage.value.toLocaleString()}
              </p>
              <p className="text-foreground-muted text-badge">{stage.label}</p>
            </div>
            {index < stages.length - 1 ? (
              <ArrowRight
                className="text-foreground-muted size-3.5 shrink-0"
                aria-hidden="true"
              />
            ) : null}
          </li>
        ))}
      </ol>

      {job.is_terminal && job.unique_servers > 0 ? (
        <Button variant="secondary" size="sm" className="mt-4" asChild>
          <Link href={`/servers?min_relevance=${Math.round(0)}`}>
            View discovered communities
          </Link>
        </Button>
      ) : null}
    </section>
  );
}

function Detail({
  label,
  children,
}: {
  readonly label: string;
  readonly children: React.ReactNode;
}) {
  return (
    <div>
      <dt className="text-foreground-secondary text-caption">{label}</dt>
      <dd className="mt-0.5 text-table capitalize tabular-nums">{children}</dd>
    </div>
  );
}
