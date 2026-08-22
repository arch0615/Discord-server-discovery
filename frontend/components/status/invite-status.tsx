import type { InviteStatus as InviteStatusValue } from "@/lib/domain";

import { StatusBadge, type StatusTone } from "./status-badge";

const PRESENTATION: Record<InviteStatusValue, { tone: StatusTone; label: string }> = {
  valid: { tone: "success", label: "Valid" },
  invalid: { tone: "danger", label: "Invalid" },
  expired: { tone: "warning", label: "Expired" },
  unknown: { tone: "neutral", label: "Unknown" },
  unavailable: { tone: "info", label: "Unavailable" },
};

/** Renders the current state of a public Discord invite. */
export function InviteStatus({
  status,
  className,
}: {
  readonly status: InviteStatusValue;
  readonly className?: string;
}) {
  const { tone, label } = PRESENTATION[status];
  return <StatusBadge tone={tone} label={label} className={className} />;
}
