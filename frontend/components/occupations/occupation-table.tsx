"use client";

import { MoreHorizontal, Pencil, Plus, Power, Search, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";

import { EmptyState } from "@/components/common/empty-state";
import { ErrorState } from "@/components/common/error-state";
import { LoadingRows } from "@/components/common/loading-state";
import { StatusBadge } from "@/components/status";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  useDeleteOccupation,
  useOccupations,
  useSetOccupationActive,
} from "@/lib/api/hooks";
import type { Occupation } from "@/lib/api/types";

import { OccupationDialog } from "./occupation-dialog";

/** Occupations admin table (design architecture.txt section 30). */
export function OccupationTable() {
  const [search, setSearch] = useState("");
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editing, setEditing] = useState<Occupation | undefined>();
  const [pendingDelete, setPendingDelete] = useState<Occupation | undefined>();

  const query = useOccupations();
  const setActive = useSetOccupationActive();
  const remove = useDeleteOccupation();

  const rows = useMemo(() => {
    const term = search.trim().toLowerCase();
    const all = query.data ?? [];
    if (!term) return all;
    return all.filter(
      (row) =>
        row.name.toLowerCase().includes(term) ||
        row.category.toLowerCase().includes(term),
    );
  }, [query.data, search]);

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="relative">
          <Search
            className="text-foreground-muted pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2"
            aria-hidden="true"
          />
          <Input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search occupations…"
            aria-label="Search occupations"
            className="h-9 w-64 pl-8"
          />
        </div>

        <Button
          size="sm"
          onClick={() => {
            setEditing(undefined);
            setDialogOpen(true);
          }}
        >
          <Plus />
          Add occupation
        </Button>
      </div>

      {query.isError ? (
        <ErrorState
          error={query.error}
          subject="occupations"
          onRetry={() => void query.refetch()}
        />
      ) : query.isPending ? (
        <LoadingRows rows={6} />
      ) : rows.length === 0 ? (
        <EmptyState
          title={search ? "No matching occupations" : "No occupations yet"}
          description={
            search
              ? "Try a different search term."
              : "Add an occupation to give the discovery engine a target."
          }
        />
      ) : (
        <div className="rounded-card border-border overflow-x-auto border">
          <Table>
            <TableHeader className="bg-surface">
              <TableRow className="hover:bg-transparent">
                <TableHead className="text-foreground-secondary h-9 text-caption font-medium">
                  Occupation
                </TableHead>
                <TableHead className="text-foreground-secondary h-9 text-caption font-medium">
                  Category
                </TableHead>
                <TableHead className="text-foreground-secondary h-9 text-caption font-medium">
                  Keywords
                </TableHead>
                <TableHead className="text-foreground-secondary h-9 text-caption font-medium">
                  Servers
                </TableHead>
                <TableHead className="text-foreground-secondary h-9 text-caption font-medium">
                  Avg. relevance
                </TableHead>
                <TableHead className="text-foreground-secondary h-9 text-caption font-medium">
                  Status
                </TableHead>
                <TableHead className="w-11">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>

            <TableBody>
              {rows.map((row) => (
                <TableRow
                  key={row.id}
                  className="border-border-subtle hover:bg-surface-secondary"
                >
                  <TableCell>
                    <p className="text-body font-medium">{row.name}</p>
                    {row.description ? (
                      <p className="text-foreground-muted max-w-md truncate text-badge">
                        {row.description}
                      </p>
                    ) : null}
                  </TableCell>
                  <TableCell className="text-table">{row.category}</TableCell>
                  <TableCell className="text-table tabular-nums">
                    {row.keyword_count.toLocaleString()}
                  </TableCell>
                  <TableCell className="text-table tabular-nums">
                    {row.server_count.toLocaleString()}
                  </TableCell>
                  <TableCell className="text-table tabular-nums">
                    {/* Null means nothing matched yet, which is not the same as
                        an average of zero. */}
                    {row.average_relevance === null
                      ? "—"
                      : Math.round(row.average_relevance)}
                  </TableCell>
                  <TableCell>
                    <StatusBadge
                      tone={row.active ? "success" : "neutral"}
                      label={row.active ? "Active" : "Inactive"}
                    />
                  </TableCell>
                  <TableCell>
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          aria-label={`Actions for ${row.name}`}
                        >
                          <MoreHorizontal />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end" className="w-52">
                        <DropdownMenuItem
                          onSelect={() => {
                            setEditing(row);
                            setDialogOpen(true);
                          }}
                        >
                          <Pencil />
                          Edit
                        </DropdownMenuItem>
                        <DropdownMenuItem
                          onSelect={() =>
                            setActive.mutate({ id: row.id, active: !row.active })
                          }
                        >
                          <Power />
                          {row.active ? "Deactivate" : "Activate"}
                        </DropdownMenuItem>
                        <DropdownMenuSeparator />
                        <DropdownMenuItem
                          variant="destructive"
                          onSelect={() => setPendingDelete(row)}
                        >
                          <Trash2 />
                          Delete
                        </DropdownMenuItem>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}

      <OccupationDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        occupation={editing}
      />

      <AlertDialog
        open={pendingDelete !== undefined}
        onOpenChange={(open) => !open && setPendingDelete(undefined)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete {pendingDelete?.name}?</AlertDialogTitle>
            <AlertDialogDescription>
              This removes the occupation and its {pendingDelete?.keyword_count ?? 0}{" "}
              keywords permanently. Communities already discovered are kept.
              <br />
              <br />
              To stop using an occupation without losing its configuration,
              deactivate it instead.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                if (pendingDelete) {
                  remove.mutate(pendingDelete.id);
                  setPendingDelete(undefined);
                }
              }}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
