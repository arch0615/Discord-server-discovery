"use client";

import { Check, ChevronDown, X } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import { Skeleton } from "@/components/ui/skeleton";
import type { Occupation } from "@/lib/api/types";
import { cn } from "@/lib/utils";

interface OccupationPickerProps {
  readonly id?: string;
  readonly occupations: readonly Occupation[];
  readonly selected: readonly number[];
  readonly onChange: (next: number[]) => void;
  readonly loading?: boolean;
}

/**
 * Chooses one or more occupations for a discovery launch.
 *
 * A list of checkboxes rather than a multi-select combobox: there are thirteen
 * occupations and the number does not grow, so the whole set fits on screen and
 * the operator can see what they did not pick as easily as what they did.
 *
 * The count of selected occupations is stated rather than left to be inferred
 * from the ticks, because it multiplies how many runs a launch produces — and
 * that is a real cost in search quota.
 */
export function OccupationPicker({
  id,
  occupations,
  selected,
  onChange,
  loading = false,
}: OccupationPickerProps) {
  const [open, setOpen] = useState(false);
  const chosen = new Set(selected);

  const toggle = (occupationId: number) => {
    const next = new Set(chosen);
    if (next.has(occupationId)) {
      next.delete(occupationId);
    } else {
      next.add(occupationId);
    }
    // Kept in the order the list presents them, so the budget split — which
    // gives the remainder to the earliest — is predictable rather than
    // depending on the order they happened to be ticked.
    onChange(occupations.map((o) => o.id).filter((entry) => next.has(entry)));
  };

  if (loading) {
    return <Skeleton className="h-9 w-full" />;
  }

  const label =
    selected.length === 0
      ? "Select occupations"
      : selected.length === 1
        ? (occupations.find((o) => o.id === selected[0])?.name ?? "1 selected")
        : `${selected.length} occupations`;

  return (
    <div>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button
            id={id}
            type="button"
            variant="secondary"
            role="combobox"
            aria-expanded={open}
            className="w-full justify-between font-normal"
          >
            <span
              className={selected.length === 0 ? "text-foreground-muted" : ""}
            >
              {label}
            </span>
            <ChevronDown className="size-4 shrink-0 opacity-60" aria-hidden />
          </Button>
        </PopoverTrigger>

        <PopoverContent
          className="w-(--radix-popover-trigger-width) p-1"
          align="start"
        >
          <div
            className="max-h-72 overflow-y-auto"
            role="listbox"
            aria-multiselectable
          >
            {occupations.map((occupation) => {
              const isChosen = chosen.has(occupation.id);
              return (
                <button
                  key={occupation.id}
                  type="button"
                  role="option"
                  aria-selected={isChosen}
                  onClick={() => toggle(occupation.id)}
                  className={cn(
                    "flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-left text-table",
                    "hover:bg-surface-hover",
                    isChosen && "bg-primary-selected",
                  )}
                >
                  <span
                    className={cn(
                      "flex size-4 shrink-0 items-center justify-center rounded-[4px] border",
                      isChosen
                        ? "border-primary bg-primary text-white"
                        : "border-border-strong",
                    )}
                  >
                    {isChosen ? <Check className="size-3" aria-hidden /> : null}
                  </span>
                  <span className="flex-1">{occupation.name}</span>
                  <span className="text-foreground-muted text-caption">
                    {occupation.category}
                  </span>
                </button>
              );
            })}
          </div>

          {occupations.length > 1 ? (
            <div className="border-border-subtle mt-1 flex justify-between border-t px-2 pt-1.5">
              <button
                type="button"
                className="text-primary text-caption hover:underline"
                onClick={() => onChange(occupations.map((o) => o.id))}
              >
                Select all
              </button>
              <button
                type="button"
                className="text-foreground-muted text-caption hover:underline"
                onClick={() => onChange([])}
              >
                Clear
              </button>
            </div>
          ) : null}
        </PopoverContent>
      </Popover>

      {/* The ticks live inside a closed popover, so what was chosen is
          restated here where it stays visible while the rest is filled in. */}
      {selected.length > 0 ? (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {occupations
            .filter((occupation) => chosen.has(occupation.id))
            .map((occupation) => (
              <Badge
                key={occupation.id}
                variant="secondary"
                className="gap-1 pr-1"
              >
                {occupation.name}
                <button
                  type="button"
                  aria-label={`Remove ${occupation.name}`}
                  onClick={() => toggle(occupation.id)}
                  className="hover:text-danger rounded-sm"
                >
                  <X className="size-3" aria-hidden />
                </button>
              </Badge>
            ))}
        </div>
      ) : null}
    </div>
  );
}
