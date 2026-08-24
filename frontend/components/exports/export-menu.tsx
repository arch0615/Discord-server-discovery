"use client";

import { Check, Download, Loader2 } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useExportServers } from "@/lib/api/hooks";
import type { ExportFormat, ServerFilters } from "@/lib/api/types";

interface ExportMenuProps {
  /** The filter the operator is currently looking at. */
  readonly filters: ServerFilters;
  /** Ids ticked in the table, if any. */
  readonly selected?: readonly number[];
  readonly className?: string;
}

const FORMATS: ReadonlyArray<{
  format: ExportFormat;
  label: string;
  hint: string;
}> = [
  { format: "csv", label: "CSV", hint: "Opens in a spreadsheet" },
  { format: "json", label: "JSON", hint: "Keeps nulls and nesting" },
];

/**
 * Downloads the current selection or the current filter (use cases UC-34 to UC-37).
 *
 * Both scopes are offered in one menu because the operator's question is
 * "export what?" before it is "export how?" — and the count on each item
 * answers that question without them having to guess which rows are included.
 */
export function ExportMenu({
  filters,
  selected = [],
  className,
}: ExportMenuProps) {
  const exportServers = useExportServers();
  const [done, setDone] = useState<number | null>(null);

  // The confirmation is transient: it says the file was written, and nothing
  // more is true a few seconds later.
  useEffect(() => {
    if (done === null) return;
    const timer = setTimeout(() => setDone(null), 4000);
    return () => clearTimeout(timer);
  }, [done]);

  const hasSelection = selected.length > 0;

  const run = (format: ExportFormat, scope: "selection" | "filter") => {
    exportServers.mutate(
      {
        format,
        ...(scope === "selection" ? { ids: selected } : {}),
        filters,
      },
      { onSuccess: (download) => setDone(download.rows ?? 0) },
    );
  };

  return (
    <div className={className}>
      <div className="flex items-center gap-2">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="secondary" disabled={exportServers.isPending}>
              {exportServers.isPending ? (
                <Loader2 className="size-4 animate-spin" aria-hidden />
              ) : (
                <Download className="size-4" aria-hidden />
              )}
              Export
            </Button>
          </DropdownMenuTrigger>

          <DropdownMenuContent align="end" className="w-64">
            <DropdownMenuLabel>
              {hasSelection
                ? `Selection — ${selected.length} selected`
                : "Selection — none selected"}
            </DropdownMenuLabel>
            {FORMATS.map(({ format, label, hint }) => (
              <DropdownMenuItem
                key={`selection-${format}`}
                disabled={!hasSelection}
                onSelect={() => run(format, "selection")}
                className="flex-col items-start gap-0.5"
              >
                <span>{label}</span>
                <span className="text-muted-foreground text-xs">{hint}</span>
              </DropdownMenuItem>
            ))}

            <DropdownMenuSeparator />

            <DropdownMenuLabel>
              Everything matching the filters
            </DropdownMenuLabel>
            {FORMATS.map(({ format, label, hint }) => (
              <DropdownMenuItem
                key={`filter-${format}`}
                onSelect={() => run(format, "filter")}
                className="flex-col items-start gap-0.5"
              >
                <span>{label}</span>
                <span className="text-muted-foreground text-xs">{hint}</span>
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>

        {done !== null ? (
          <span
            className="text-success flex items-center gap-1 text-xs"
            role="status"
          >
            <Check className="size-3.5" aria-hidden />
            {done.toLocaleString()} {done === 1 ? "row" : "rows"} downloaded
          </span>
        ) : null}
      </div>

      {exportServers.isError ? (
        <p role="alert" className="text-danger mt-2 text-xs">
          {exportServers.error.message}
        </p>
      ) : null}
    </div>
  );
}
