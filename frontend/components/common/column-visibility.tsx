"use client";

import type { Table } from "@tanstack/react-table";
import { Columns3 } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

/** Human-readable labels for column ids that are not self-describing. */
const LABELS: Record<string, string> = {
  name: "Server",
  server_url: "Server URL",
  occupations: "Occupation",
  industry: "Industry",
  country: "Country",
  language: "Language",
  member_count: "Members",
  relevance_score: "Relevance",
  invite_status: "Invite",
  join_status: "My state",
  primary_source: "Source",
  first_discovered_at: "Discovered",
};

/**
 * Column visibility toggle. Columns marked `enableHiding: false` — the server
 * identity, relevance, and invite status — are never offered, so the table
 * cannot be reduced to something unreadable.
 */
export function ColumnVisibility<TData>({ table }: { readonly table: Table<TData> }) {
  const hideable = table.getAllColumns().filter((column) => column.getCanHide());

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="secondary" size="sm">
          <Columns3 />
          Columns
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-44">
        <DropdownMenuLabel>Visible columns</DropdownMenuLabel>
        <DropdownMenuSeparator />
        {hideable.map((column) => (
          <DropdownMenuCheckboxItem
            key={column.id}
            checked={column.getIsVisible()}
            onCheckedChange={(value) => column.toggleVisibility(Boolean(value))}
            onSelect={(event) => event.preventDefault()}
          >
            {LABELS[column.id] ?? column.id}
          </DropdownMenuCheckboxItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
