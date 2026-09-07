"use client";

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useSetJoinStatus } from "@/lib/api/hooks";
import type { DiscordServer } from "@/lib/api/types";
import type { JoinStatus } from "@/lib/domain";
import { cn } from "@/lib/utils";

/**
 * The operator's own progress with a community, set from the table.
 *
 * In the row rather than behind a dialog because it is used while reading down
 * a list: open a server's invite, decide, mark it, move on. Making that a
 * two-click detour through a detail view is the difference between a column
 * that gets kept up to date and one that does not.
 *
 * It is not a relevance verdict. "Bad" means the operator looked and it was
 * not worth their time; whether the community belongs in the research is the
 * separate review status, and a server can be plainly relevant and still a
 * dead room.
 */

const OPTIONS: ReadonlyArray<{
  readonly value: JoinStatus;
  readonly label: string;
  readonly hint: string;
}> = [
  { value: "none", label: "None", hint: "Not looked at yet" },
  { value: "join", label: "Join", hint: "Joined this server" },
  { value: "bad", label: "Bad", hint: "Looked, not worth it" },
];

/** Muted for the default so a worked-through list shows what is left. */
const TONE: Record<JoinStatus, string> = {
  none: "text-foreground-muted",
  join: "text-success",
  bad: "text-danger",
};

export function ServerJoinStatus({
  server,
}: {
  readonly server: DiscordServer;
}) {
  const setStatus = useSetJoinStatus();
  const current = server.join_status;

  return (
    <Select
      value={current}
      onValueChange={(value) =>
        setStatus.mutate({ id: server.id, status: value as JoinStatus })
      }
    >
      <SelectTrigger
        size="sm"
        className={cn("w-[5.5rem]", TONE[current])}
        aria-label={`My state for ${server.name}`}
        // The row is a link to the community. Without this, choosing a state
        // also navigates away from the list being worked through.
        onClick={(event) => event.stopPropagation()}
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent onClick={(event) => event.stopPropagation()}>
        {OPTIONS.map((option) => (
          <SelectItem
            key={option.value}
            value={option.value}
            title={option.hint}
          >
            <span className={TONE[option.value]}>{option.label}</span>
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
