"use client";

import { Download, FileJson, FileSpreadsheet, Loader2 } from "lucide-react";
import { useState } from "react";

import { ErrorState } from "@/components/common/error-state";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  useExportColumns,
  useExportServers,
  useOccupations,
  useServers,
} from "@/lib/api/hooks";
import type { ExportFormat, ServerFilters } from "@/lib/api/types";
import type { ReviewStatus } from "@/lib/domain";

const ANY = "__any__";

const REVIEW_STATES: ReadonlyArray<{ value: ReviewStatus; label: string }> = [
  { value: "unreviewed", label: "Unreviewed" },
  { value: "relevant", label: "Relevant" },
  { value: "maybe", label: "Maybe" },
  { value: "irrelevant", label: "Irrelevant" },
  { value: "blocked", label: "Blocked" },
];

/**
 * Builds an export from scratch (use cases UC-34, UC-36).
 *
 * The table's own Export control covers "download what I am looking at". This
 * page covers the other case: an operator who wants a specific extract and is
 * not already on the server list. It shows the matching count before generating
 * anything, because the useful question before a download is how much of it
 * there is going to be.
 */
export function ExportBuilder() {
  const [filters, setFilters] = useState<ServerFilters>({ min_relevance: 60 });
  const [format, setFormat] = useState<ExportFormat>("csv");

  const columns = useExportColumns();
  const occupations = useOccupations();
  const exportServers = useExportServers();

  // page_size 1 because only the total is wanted; the rows are discarded.
  const preview = useServers({ ...filters, page: 1, page_size: 1 });
  const total = preview.data?.total;
  const limit = columns.data?.max_rows;
  const overLimit = total !== undefined && limit !== undefined && total > limit;

  const update = (next: Partial<ServerFilters>) =>
    setFilters((current) => ({ ...current, ...next }));

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>What to export</CardTitle>
          <CardDescription>
            The same filters as the server list. Everything discovered is stored
            regardless of score; this chooses what leaves the system.
          </CardDescription>
        </CardHeader>

        <CardContent className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <label className="space-y-1.5">
            <span className="text-sm font-medium">Occupation</span>
            <Select
              value={filters.occupation ?? ANY}
              onValueChange={(value) =>
                update({ occupation: value === ANY ? undefined : value })
              }
            >
              <SelectTrigger id="export-occupation" className="w-full">
                <SelectValue placeholder="Any occupation" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ANY}>Any occupation</SelectItem>
                {(occupations.data ?? []).map((occupation) => (
                  <SelectItem key={occupation.id} value={occupation.name}>
                    {occupation.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </label>

          <label className="space-y-1.5">
            <span className="text-sm font-medium">Review state</span>
            <Select
              value={filters.review_status ?? ANY}
              onValueChange={(value) =>
                update({
                  review_status:
                    value === ANY ? undefined : (value as ReviewStatus),
                })
              }
            >
              <SelectTrigger id="export-review" className="w-full">
                <SelectValue placeholder="Any state" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ANY}>Any state</SelectItem>
                {REVIEW_STATES.map(({ value, label }) => (
                  <SelectItem key={value} value={value}>
                    {label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </label>

          <label className="space-y-1.5" htmlFor="export-min-relevance">
            <span className="text-sm font-medium">Minimum relevance</span>
            <Input
              id="export-min-relevance"
              type="number"
              min={0}
              max={100}
              value={filters.min_relevance ?? ""}
              onChange={(event) =>
                update({
                  min_relevance:
                    event.target.value === ""
                      ? undefined
                      : Number(event.target.value),
                })
              }
            />
          </label>

          <label className="space-y-1.5" htmlFor="export-min-members">
            <span className="text-sm font-medium">Minimum members</span>
            <Input
              id="export-min-members"
              type="number"
              min={0}
              placeholder="Any size"
              value={filters.min_members ?? ""}
              onChange={(event) =>
                update({
                  min_members:
                    event.target.value === ""
                      ? undefined
                      : Number(event.target.value),
                })
              }
            />
            <span className="text-muted-foreground block text-xs">
              Excludes communities with no public count, rather than treating
              them as zero.
            </span>
          </label>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Format</CardTitle>
          <CardDescription>
            {columns.data
              ? `${columns.data.columns.length} columns per row.`
              : "Loading the column list…"}
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <FormatChoice
              format="csv"
              selected={format === "csv"}
              onSelect={setFormat}
              icon={<FileSpreadsheet className="size-4" aria-hidden />}
              title="CSV"
              hint="Opens in a spreadsheet. Unknown values are blank, never zero."
            />
            <FormatChoice
              format="json"
              selected={format === "json"}
              onSelect={setFormat}
              icon={<FileJson className="size-4" aria-hidden />}
              title="JSON"
              hint="Keeps nulls distinct from zeroes and carries a dated envelope."
            />
          </div>

          {columns.data ? (
            <details className="text-muted-foreground text-xs">
              <summary className="cursor-pointer">Columns included</summary>
              <p className="mt-2 leading-relaxed">
                {columns.data.columns.join(", ")}
              </p>
            </details>
          ) : null}
        </CardContent>
      </Card>

      {exportServers.isError ? (
        <ErrorState error={exportServers.error} subject="the export" />
      ) : null}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-muted-foreground text-sm" role="status">
          {preview.isPending
            ? "Counting matches…"
            : total === undefined
              ? "Could not count matches."
              : overLimit
                ? `${total.toLocaleString()} communities match — above the ${limit?.toLocaleString()} row limit. Narrow the filter.`
                : `${total.toLocaleString()} ${total === 1 ? "community" : "communities"} match.`}
        </p>

        <Button
          disabled={exportServers.isPending || total === 0 || overLimit}
          onClick={() => exportServers.mutate({ format, filters })}
        >
          {exportServers.isPending ? (
            <Loader2 className="size-4 animate-spin" aria-hidden />
          ) : (
            <Download className="size-4" aria-hidden />
          )}
          Download {format.toUpperCase()}
        </Button>
      </div>
    </div>
  );
}

interface FormatChoiceProps {
  readonly format: ExportFormat;
  readonly selected: boolean;
  readonly onSelect: (format: ExportFormat) => void;
  readonly icon: React.ReactNode;
  readonly title: string;
  readonly hint: string;
}

function FormatChoice({
  format,
  selected,
  onSelect,
  icon,
  title,
  hint,
}: FormatChoiceProps) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={() => onSelect(format)}
      className={`rounded-card border p-3 text-left transition ${
        selected
          ? "border-primary bg-primary/10"
          : "border-border hover:border-border-strong"
      }`}
    >
      <span className="flex items-center gap-2 text-sm font-medium">
        {icon}
        {title}
      </span>
      <span className="text-muted-foreground mt-1 block text-xs">{hint}</span>
    </button>
  );
}
