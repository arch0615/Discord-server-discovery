"use client";

import type { ColumnDef } from "@tanstack/react-table";
import { InviteStatus, RelevanceBadge } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import type { DiscordServer } from "@/lib/api/types";
import { formatCount, formatOptional, formatRelativeTime } from "@/lib/format";

import { ServerIdentity } from "./server-identity";
import { ServerRowActions } from "./server-row-actions";
import { ServerUrl } from "./server-url";

/**
 * Column definitions for the server table (design architecture.txt section 17).
 *
 * `meta.priority` encodes the hiding order from section 50 — lower numbers
 * survive longer as the viewport narrows. The responsive classes on each column
 * implement that priority directly.
 */
export const serverColumns: ColumnDef<DiscordServer>[] = [
  {
    id: "select",
    enableSorting: false,
    enableHiding: false,
    size: 36,
    header: ({ table }) => (
      <Checkbox
        checked={
          table.getIsAllPageRowsSelected() ||
          (table.getIsSomePageRowsSelected() && "indeterminate")
        }
        onCheckedChange={(value) => table.toggleAllPageRowsSelected(Boolean(value))}
        aria-label="Select all rows on this page"
      />
    ),
    cell: ({ row }) => (
      <Checkbox
        checked={row.getIsSelected()}
        onCheckedChange={(value) => row.toggleSelected(Boolean(value))}
        aria-label={`Select ${row.original.name}`}
      />
    ),
  },
  {
    accessorKey: "name",
    header: "Server",
    enableHiding: false,
    cell: ({ row }) => <ServerIdentity server={row.original} />,
  },
  {
    id: "server_url",
    accessorFn: (row) => row.primary_invite_url ?? "",
    header: "Server URL",
    // The API sorts by an allowlist that has no URL in it, and an unknown sort
    // silently falls back to relevance — a header that looked sortable would
    // reorder the table by something other than what it named.
    enableSorting: false,
    cell: ({ row }) => <ServerUrl server={row.original} />,
  },
  {
    id: "occupations",
    accessorFn: (row) => row.occupations.join(", "),
    header: "Occupation",
    enableSorting: false,
    cell: ({ row }) => {
      const [first, ...rest] = row.original.occupations;
      if (!first) {
        return <span className="text-foreground-muted">—</span>;
      }
      return (
        <div className="flex items-center gap-1">
          <Badge variant="secondary" className="font-normal">
            {first}
          </Badge>
          {rest.length > 0 ? (
            <span
              className="text-foreground-muted text-badge"
              title={rest.join(", ")}
            >
              +{rest.length}
            </span>
          ) : null}
        </div>
      );
    },
  },
  {
    accessorKey: "industry",
    header: "Industry",
    enableSorting: false,
    cell: ({ row }) => (
      <span className="text-foreground-secondary text-table">
        {formatOptional(row.original.industry)}
      </span>
    ),
  },
  {
    accessorKey: "country",
    header: "Country",
    cell: ({ row }) => (
      <span className="text-table">{formatOptional(row.original.country)}</span>
    ),
  },
  {
    accessorKey: "language",
    header: "Language",
    cell: ({ row }) => (
      <span className="text-table">{formatOptional(row.original.language)}</span>
    ),
  },
  {
    accessorKey: "member_count",
    header: "Members",
    cell: ({ row }) => (
      <span
        className="text-table tabular-nums"
        title={
          row.original.member_count === null
            ? "Member count not publicly available"
            : undefined
        }
      >
        {formatCount(row.original.member_count)}
      </span>
    ),
  },
  {
    accessorKey: "relevance_score",
    header: "Relevance",
    cell: ({ row }) => <RelevanceBadge score={row.original.relevance_score} />,
  },
  {
    accessorKey: "invite_status",
    header: "Invite",
    enableHiding: false,
    cell: ({ row }) => <InviteStatus status={row.original.invite_status} />,
  },
  {
    accessorKey: "primary_source",
    header: "Source",
    enableSorting: false,
    cell: ({ row }) => (
      <span className="text-foreground-secondary text-table">
        {formatOptional(row.original.primary_source)}
      </span>
    ),
  },
  {
    accessorKey: "first_discovered_at",
    header: "Discovered",
    cell: ({ row }) => (
      <span
        className="text-foreground-secondary text-table whitespace-nowrap"
        title={row.original.first_discovered_at}
      >
        {formatRelativeTime(row.original.first_discovered_at)}
      </span>
    ),
  },
  {
    id: "actions",
    enableSorting: false,
    enableHiding: false,
    size: 44,
    header: () => <span className="sr-only">Actions</span>,
    cell: ({ row }) => <ServerRowActions server={row.original} />,
  },
];

/**
 * Columns hidden by default below the desktop breakpoint, in the reverse of the
 * priority order from design architecture.txt section 50.
 */
export const lowPriorityColumns = [
  "first_discovered_at",
  "primary_source",
  "language",
  "member_count",
  "country",
  "industry",
] as const;
