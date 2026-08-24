"use client";

import Link from "next/link";

import { EmptyState } from "@/components/common/empty-state";
import { ErrorState } from "@/components/common/error-state";
import { LoadingRows } from "@/components/common/loading-state";
import { JobStatus } from "@/components/status";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useDiscoveryJobs } from "@/lib/api/hooks";
import { formatRelativeTime } from "@/lib/format";

/** Past runs, so they can be compared (use case UC-74). */
export function JobHistory() {
  const query = useDiscoveryJobs();

  if (query.isError) {
    return (
      <ErrorState
        error={query.error}
        subject="discovery history"
        onRetry={() => void query.refetch()}
      />
    );
  }

  if (query.isPending) {
    return <LoadingRows rows={6} />;
  }

  if (query.data.items.length === 0) {
    return (
      <EmptyState
        title="No discovery runs yet"
        description="Start one to begin finding communities."
        action={
          <Button asChild>
            <Link href="/discovery">Start discovery</Link>
          </Button>
        }
      />
    );
  }

  return (
    <div className="rounded-card border-border overflow-x-auto border">
      <Table>
        <TableHeader className="bg-surface">
          <TableRow className="hover:bg-transparent">
            {[
              "Job",
              "Occupation",
              "Status",
              "Queries",
              "Communities",
              "Relevant",
              "Errors",
              "Started",
            ].map((heading) => (
              <TableHead
                key={heading}
                className="text-foreground-secondary h-9 text-caption font-medium"
              >
                {heading}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>

        <TableBody>
          {query.data.items.map((job) => (
            <TableRow
              key={job.id}
              className="border-border-subtle hover:bg-surface-secondary"
            >
              <TableCell>
                <Link
                  href={`/discovery/${job.id}`}
                  className="hover:text-primary text-table font-medium"
                >
                  #{job.id}
                </Link>
              </TableCell>
              <TableCell className="text-table">
                {job.occupation_name ?? "—"}
              </TableCell>
              <TableCell>
                <JobStatus status={job.status} />
              </TableCell>
              <TableCell className="text-table tabular-nums">
                {job.queries_processed} / {job.queries_total}
              </TableCell>
              <TableCell className="text-table tabular-nums">
                {job.unique_servers}
              </TableCell>
              <TableCell className="text-table tabular-nums">
                {job.relevant_servers}
              </TableCell>
              <TableCell className="text-table tabular-nums">
                <span className={job.errors > 0 ? "text-warning" : undefined}>
                  {job.errors}
                </span>
              </TableCell>
              <TableCell className="text-foreground-secondary text-table whitespace-nowrap">
                {formatRelativeTime(job.started_at ?? job.completed_at)}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
