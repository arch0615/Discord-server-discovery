import type { JobStatus as JobStatusValue } from "@/lib/domain";

import { StatusBadge, type StatusTone } from "./status-badge";

const PRESENTATION: Record<JobStatusValue, { tone: StatusTone; label: string }> = {
  queued: { tone: "neutral", label: "Queued" },
  running: { tone: "info", label: "Running" },
  completed: { tone: "success", label: "Completed" },
  stopped: { tone: "warning", label: "Stopped" },
  failed: { tone: "danger", label: "Failed" },
};

/** Renders the current state of a discovery job. */
export function JobStatus({
  status,
  className,
}: {
  readonly status: JobStatusValue;
  readonly className?: string;
}) {
  const { tone, label } = PRESENTATION[status];
  return <StatusBadge tone={tone} label={label} className={className} />;
}
