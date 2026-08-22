"use client";

import { ListPlus, MoreHorizontal, Search, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";

import { DataTablePagination } from "@/components/common/data-table-pagination";
import { EmptyState } from "@/components/common/empty-state";
import { ErrorState } from "@/components/common/error-state";
import { LoadingRows } from "@/components/common/loading-state";
import { StatusBadge } from "@/components/status";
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
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  useDeleteKeyword,
  useKeywords,
  useOccupations,
  useUpdateKeyword,
  type KeywordFilters,
} from "@/lib/api/hooks";
import type { KeywordType } from "@/lib/api/types";
import { formatRelativeTime } from "@/lib/format";

import { KeywordBulkDialog } from "./keyword-bulk-dialog";
import { KEYWORD_TYPES, KeywordTypeBadge, keywordTypeLabel } from "./keyword-type-badge";

const ANY = "__any__";

/** Keywords admin table (design architecture.txt section 31). */
export function KeywordTable() {
  const [filters, setFilters] = useState<KeywordFilters>({ page: 1, page_size: 50 });
  const [search, setSearch] = useState("");
  const [bulkOpen, setBulkOpen] = useState(false);

  const query = useKeywords(filters);
  const occupations = useOccupations();
  const update = useUpdateKeyword();
  const remove = useDeleteKeyword();

  useEffect(() => {
    const timer = setTimeout(() => {
      if ((filters.search ?? "") !== search) {
        setFilters((current) => ({
          ...current,
          search: search || undefined,
          page: 1,
        }));
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [search, filters.search]);

  const hasFilters = Boolean(
    filters.search || filters.occupation_id || filters.keyword_type,
  );
  const rows = query.data?.items ?? [];

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search
              className="text-foreground-muted pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2"
              aria-hidden="true"
            />
            <Input
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search keywords…"
              aria-label="Search keywords"
              className="h-9 w-56 pl-8"
            />
          </div>

          <Select
            value={filters.occupation_id ? String(filters.occupation_id) : ANY}
            onValueChange={(value) =>
              setFilters((current) => ({
                ...current,
                occupation_id: value === ANY ? undefined : Number(value),
                page: 1,
              }))
            }
          >
            <SelectTrigger size="sm" className="w-48" aria-label="Filter by occupation">
              <SelectValue placeholder="Occupation" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ANY}>Any occupation</SelectItem>
              {(occupations.data ?? []).map((occupation) => (
                <SelectItem key={occupation.id} value={String(occupation.id)}>
                  {occupation.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          <Select
            value={filters.keyword_type ?? ANY}
            onValueChange={(value) =>
              setFilters((current) => ({
                ...current,
                keyword_type: value === ANY ? undefined : (value as KeywordType),
                page: 1,
              }))
            }
          >
            <SelectTrigger size="sm" className="w-36" aria-label="Filter by type">
              <SelectValue placeholder="Type" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ANY}>Any type</SelectItem>
              {KEYWORD_TYPES.map((type) => (
                <SelectItem key={type} value={type}>
                  {keywordTypeLabel(type)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          {hasFilters ? (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setSearch("");
                setFilters({ page: 1, page_size: filters.page_size });
              }}
            >
              <X />
              Reset
            </Button>
          ) : null}
        </div>

        <Button size="sm" onClick={() => setBulkOpen(true)}>
          <ListPlus />
          Bulk add
        </Button>
      </div>

      {query.isError ? (
        <ErrorState
          error={query.error}
          subject="keywords"
          onRetry={() => void query.refetch()}
        />
      ) : query.isPending ? (
        <LoadingRows rows={8} />
      ) : rows.length === 0 ? (
        <EmptyState
          title={hasFilters ? "No matching keywords" : "No keywords yet"}
          description={
            hasFilters
              ? "Try clearing a filter or searching for something else."
              : "Keywords turn an occupation into search queries. Add some to get started."
          }
          action={<Button onClick={() => setBulkOpen(true)}>Bulk add keywords</Button>}
        />
      ) : (
        <div className="rounded-card border-border overflow-x-auto border">
          <Table>
            <TableHeader className="bg-surface sticky top-0 z-10">
              <TableRow className="hover:bg-transparent">
                {["Keyword", "Occupation", "Type", "Priority", "Last used", "Status"].map(
                  (heading) => (
                    <TableHead
                      key={heading}
                      className="text-foreground-secondary h-9 text-caption font-medium"
                    >
                      {heading}
                    </TableHead>
                  ),
                )}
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
                  <TableCell className="font-mono text-table">{row.keyword}</TableCell>
                  <TableCell className="text-table">{row.occupation_name}</TableCell>
                  <TableCell>
                    <KeywordTypeBadge type={row.keyword_type} />
                  </TableCell>
                  <TableCell className="text-table tabular-nums">{row.priority}</TableCell>
                  <TableCell className="text-foreground-secondary text-table">
                    {/* Null means never used in a query yet. */}
                    {formatRelativeTime(row.last_used_at)}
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
                          aria-label={`Actions for ${row.keyword}`}
                        >
                          <MoreHorizontal />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end" className="w-48">
                        <DropdownMenuItem
                          onSelect={() =>
                            update.mutate({ id: row.id, active: !row.active })
                          }
                        >
                          {row.active ? "Deactivate" : "Activate"}
                        </DropdownMenuItem>
                        <DropdownMenuSeparator />
                        <DropdownMenuItem
                          variant="destructive"
                          onSelect={() => remove.mutate(row.id)}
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

      {query.data ? (
        <DataTablePagination
          page={query.data.page}
          pageSize={query.data.page_size}
          total={query.data.total}
          pages={query.data.pages}
          onPageChange={(page) => setFilters((current) => ({ ...current, page }))}
          onPageSizeChange={(page_size) =>
            setFilters((current) => ({ ...current, page_size, page: 1 }))
          }
        />
      ) : null}

      <KeywordBulkDialog
        open={bulkOpen}
        onOpenChange={setBulkOpen}
        defaultOccupationId={filters.occupation_id}
      />
    </div>
  );
}
