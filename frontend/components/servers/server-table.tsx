"use client";

import {
  flexRender,
  getCoreRowModel,
  useReactTable,
  type ColumnFiltersState,
  type RowSelectionState,
  type SortingState,
  type VisibilityState,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ChevronsUpDown } from "lucide-react";
import { useMemo, useState } from "react";

import { ExportMenu } from "@/components/exports/export-menu";
import { ColumnVisibility } from "@/components/common/column-visibility";
import { DataTablePagination } from "@/components/common/data-table-pagination";
import { EmptyState } from "@/components/common/empty-state";
import { ErrorState } from "@/components/common/error-state";
import { LoadingRows } from "@/components/common/loading-state";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useServers } from "@/lib/api/hooks";
import type { DiscordServer, ServerFilters } from "@/lib/api/types";
import { cn } from "@/lib/utils";

import { serverColumns } from "./server-columns";
import { ServerFilterBar } from "./server-filter-bar";

const DEFAULT_HIDDEN: VisibilityState = {
  industry: false,
};

/**
 * The application's core data surface (design architecture.txt section 17).
 *
 * Sorting, filtering, and pagination are all server-side: the table receives
 * one page at a time and reports state changes upward as query parameters. The
 * client never holds the full result set, which is what makes a six-figure
 * dataset workable (use case UC-85).
 */
export function ServerTable() {
  const [filters, setFilters] = useState<ServerFilters>({
    page: 1,
    page_size: 50,
    sort: "relevance_score",
    order: "desc",
  });
  const [sorting, setSorting] = useState<SortingState>([
    { id: "relevance_score", desc: true },
  ]);
  const [columnVisibility, setColumnVisibility] =
    useState<VisibilityState>(DEFAULT_HIDDEN);
  const [columnFilters, setColumnFilters] = useState<ColumnFiltersState>([]);
  const [rowSelection, setRowSelection] = useState<RowSelectionState>({});

  const query = useServers(filters);
  const rows = useMemo<DiscordServer[]>(
    () => [...(query.data?.items ?? [])],
    [query.data],
  );

  // TanStack Table builds its instance imperatively and returns functions the
  // React Compiler cannot safely memoize. The compiler is not enabled on this
  // project, so the pattern is correct as written.
  // eslint-disable-next-line react-hooks/incompatible-library
  const table = useReactTable({
    data: rows,
    columns: serverColumns,
    getCoreRowModel: getCoreRowModel(),
    // Server-side: the table must not re-sort or re-paginate locally.
    manualSorting: true,
    manualPagination: true,
    manualFiltering: true,
    pageCount: query.data?.pages ?? 0,
    state: { sorting, columnVisibility, columnFilters, rowSelection },
    getRowId: (row) => String(row.id),
    onSortingChange: (updater) => {
      const next = typeof updater === "function" ? updater(sorting) : updater;
      setSorting(next);
      const first = next[0];
      setFilters((current) => ({
        ...current,
        page: 1,
        sort: first?.id ?? "relevance_score",
        order: first?.desc === false ? "asc" : "desc",
      }));
    },
    onColumnVisibilityChange: setColumnVisibility,
    onColumnFiltersChange: setColumnFilters,
    onRowSelectionChange: setRowSelection,
  });

  const selectedIds = useMemo(
    () => Object.keys(rowSelection).map(Number),
    [rowSelection],
  );
  const selectedCount = selectedIds.length;

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <ServerFilterBar
          filters={filters}
          onChange={(next) => {
            setFilters((current) => ({ ...current, ...next, page: 1 }));
            setRowSelection({});
          }}
        />
        <div className="flex items-center gap-2">
          <ExportMenu filters={filters} selected={selectedIds} />
          <ColumnVisibility table={table} />
        </div>
      </div>

      {query.isError ? (
        <ErrorState
          error={query.error}
          subject="servers"
          onRetry={() => void query.refetch()}
        />
      ) : query.isPending ? (
        <LoadingRows rows={8} />
      ) : rows.length === 0 ? (
        <EmptyState
          title="No servers found"
          description="Try changing your filters, lowering the minimum relevance score, selecting another occupation, or running a new discovery job."
        />
      ) : (
        <div className="rounded-card border-border overflow-x-auto border">
          <Table>
            <TableHeader className="bg-surface sticky top-0 z-10">
              {table.getHeaderGroups().map((headerGroup) => (
                <TableRow key={headerGroup.id} className="hover:bg-transparent">
                  {headerGroup.headers.map((header) => {
                    const sortable = header.column.getCanSort();
                    const direction = header.column.getIsSorted();

                    return (
                      <TableHead
                        key={header.id}
                        className="text-foreground-secondary h-9 text-caption font-medium"
                        aria-sort={
                          direction === "asc"
                            ? "ascending"
                            : direction === "desc"
                              ? "descending"
                              : undefined
                        }
                      >
                        {header.isPlaceholder ? null : sortable ? (
                          <button
                            type="button"
                            onClick={header.column.getToggleSortingHandler()}
                            className="hover:text-foreground flex items-center gap-1"
                          >
                            {flexRender(
                              header.column.columnDef.header,
                              header.getContext(),
                            )}
                            {direction === "asc" ? (
                              <ArrowUp className="size-3" />
                            ) : direction === "desc" ? (
                              <ArrowDown className="size-3" />
                            ) : (
                              <ChevronsUpDown className="size-3 opacity-40" />
                            )}
                          </button>
                        ) : (
                          flexRender(
                            header.column.columnDef.header,
                            header.getContext(),
                          )
                        )}
                      </TableHead>
                    );
                  })}
                </TableRow>
              ))}
            </TableHeader>

            <TableBody>
              {table.getRowModel().rows.map((row) => (
                <TableRow
                  key={row.id}
                  data-state={row.getIsSelected() ? "selected" : undefined}
                  className={cn(
                    "border-border-subtle hover:bg-surface-secondary h-13",
                    row.getIsSelected() && "bg-primary-selected",
                  )}
                >
                  {row.getVisibleCells().map((cell) => (
                    <TableCell key={cell.id} className="py-2">
                      {flexRender(
                        cell.column.columnDef.cell,
                        cell.getContext(),
                      )}
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}

      {query.data ? (
        <DataTablePagination
          page={query.data.page}
          pageSize={query.data.page_size}
          total={query.data.total}
          pages={query.data.pages}
          selectedCount={selectedCount}
          onPageChange={(page) =>
            setFilters((current) => ({ ...current, page }))
          }
          onPageSizeChange={(page_size) =>
            setFilters((current) => ({ ...current, page_size, page: 1 }))
          }
        />
      ) : null}
    </div>
  );
}
