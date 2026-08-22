"use client";

import { Search, X } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useOccupations } from "@/lib/api/hooks";
import type { ServerFilters } from "@/lib/api/types";

const ANY = "__any__";

const RELEVANCE_OPTIONS = [
  { value: ANY, label: "Any relevance" },
  { value: "90", label: "Excellent (90+)" },
  { value: "75", label: "Strong (75+)" },
  { value: "60", label: "Possible (60+)" },
  { value: "40", label: "Weak (40+)" },
] as const;

const INVITE_OPTIONS = [
  { value: ANY, label: "Any invite" },
  { value: "valid", label: "Valid" },
  { value: "expired", label: "Expired" },
  { value: "invalid", label: "Invalid" },
  { value: "unknown", label: "Unknown" },
] as const;

interface ServerFilterBarProps {
  readonly filters: ServerFilters;
  readonly onChange: (next: Partial<ServerFilters>) => void;
}

/**
 * Compact filter toolbar (design architecture.txt section 21).
 *
 * The free-text search is debounced so typing does not fire a request per
 * keystroke against a table backed by a large dataset.
 */
export function ServerFilterBar({ filters, onChange }: ServerFilterBarProps) {
  const [search, setSearch] = useState(filters.search ?? "");
  const occupations = useOccupations();

  useEffect(() => {
    const timer = setTimeout(() => {
      if ((filters.search ?? "") !== search) {
        onChange({ search: search || undefined });
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [search, filters.search, onChange]);

  const hasFilters = Boolean(
    filters.search ||
      filters.occupation ||
      filters.invite_status ||
      filters.min_relevance,
  );

  return (
    <div className="flex flex-wrap items-center gap-2">
      <div className="relative">
        <Search
          className="text-foreground-muted pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2"
          aria-hidden="true"
        />
        <Input
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search servers…"
          aria-label="Search servers"
          className="h-9 w-56 pl-8"
        />
      </div>

      <Select
        value={filters.occupation ?? ANY}
        onValueChange={(value) =>
          onChange({ occupation: value === ANY ? undefined : value })
        }
      >
        <SelectTrigger size="sm" className="w-44" aria-label="Filter by occupation">
          <SelectValue placeholder="Occupation" />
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

      <Select
        value={filters.min_relevance ? String(filters.min_relevance) : ANY}
        onValueChange={(value) =>
          onChange({ min_relevance: value === ANY ? undefined : Number(value) })
        }
      >
        <SelectTrigger size="sm" className="w-40" aria-label="Filter by relevance">
          <SelectValue placeholder="Relevance" />
        </SelectTrigger>
        <SelectContent>
          {RELEVANCE_OPTIONS.map((option) => (
            <SelectItem key={option.value} value={option.value}>
              {option.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>

      <Select
        value={filters.invite_status ?? ANY}
        onValueChange={(value) =>
          onChange({
            invite_status:
              value === ANY ? undefined : (value as ServerFilters["invite_status"]),
          })
        }
      >
        <SelectTrigger size="sm" className="w-36" aria-label="Filter by invite status">
          <SelectValue placeholder="Invite" />
        </SelectTrigger>
        <SelectContent>
          {INVITE_OPTIONS.map((option) => (
            <SelectItem key={option.value} value={option.value}>
              {option.label}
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
            onChange({
              search: undefined,
              occupation: undefined,
              invite_status: undefined,
              min_relevance: undefined,
            });
          }}
        >
          <X />
          Reset
        </Button>
      ) : null}
    </div>
  );
}
