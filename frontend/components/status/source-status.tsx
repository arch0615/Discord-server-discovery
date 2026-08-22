import type { SourceStatus as SourceStatusValue } from "@/lib/domain";

import { StatusBadge, type StatusTone } from "./status-badge";

const PRESENTATION: Record<SourceStatusValue, { tone: StatusTone; label: string }> = {
  healthy: { tone: "success", label: "Healthy" },
  degraded: { tone: "warning", label: "Degraded" },
  rate_limited: { tone: "warning", label: "Rate Limited" },
  unavailable: { tone: "danger", label: "Unavailable" },
  disabled: { tone: "neutral", label: "Disabled" },
};

/** Renders the health of an external discovery source. */
export function SourceStatus({
  status,
  className,
}: {
  readonly status: SourceStatusValue;
  readonly className?: string;
}) {
  const { tone, label } = PRESENTATION[status];
  return <StatusBadge tone={tone} label={label} className={className} />;
}
