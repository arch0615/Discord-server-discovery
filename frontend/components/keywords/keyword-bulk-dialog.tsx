"use client";

import { useState } from "react";

import { describeError } from "@/components/common/error-state";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { useBulkCreateKeywords, useOccupations } from "@/lib/api/hooks";
import type { KeywordType } from "@/lib/api/types";

import { KEYWORD_TYPES, keywordTypeLabel } from "./keyword-type-badge";

const MAX_KEYWORDS = 500;

/** Paste a list of keywords, one per line (use case UC-07). */
export function KeywordBulkDialog({
  open,
  onOpenChange,
  defaultOccupationId,
}: {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly defaultOccupationId?: number;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        {open ? (
          <BulkForm
            key={defaultOccupationId ?? "none"}
            defaultOccupationId={defaultOccupationId}
            onDone={() => onOpenChange(false)}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}

function BulkForm({
  defaultOccupationId,
  onDone,
}: {
  readonly defaultOccupationId?: number;
  readonly onDone: () => void;
}) {
  const occupations = useOccupations();
  const [occupationId, setOccupationId] = useState<string>(
    defaultOccupationId ? String(defaultOccupationId) : "",
  );
  const [keywordType, setKeywordType] = useState<KeywordType>("related");
  const [priority, setPriority] = useState("5");
  const [text, setText] = useState("");
  const bulk = useBulkCreateKeywords();

  // Preview exactly what will be sent, so the operator sees the deduplication
  // before committing rather than being surprised by the result count.
  const parsed = Array.from(
    new Set(
      text
        .split("\n")
        .map((line) => line.trim().replace(/\s+/g, " ").toLowerCase())
        .filter(Boolean),
    ),
  );
  const overLimit = parsed.length > MAX_KEYWORDS;

  return (
    <>
      <DialogHeader>
        <DialogTitle>Bulk add keywords</DialogTitle>
        <DialogDescription>
          One keyword per line. Blank lines and duplicates are removed, and terms
          already stored for this occupation are skipped.
        </DialogDescription>
      </DialogHeader>

      <form
        id="bulk-keyword-form"
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          bulk.mutate(
            {
              occupation_id: Number(occupationId),
              keywords: parsed,
              keyword_type: keywordType,
              priority: Number(priority),
            },
            { onSuccess: onDone },
          );
        }}
      >
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="space-y-1.5 sm:col-span-1">
            <label htmlFor="bulk-occupation" className="block text-table font-medium">
              Occupation
            </label>
            <Select value={occupationId} onValueChange={setOccupationId}>
              <SelectTrigger id="bulk-occupation">
                <SelectValue placeholder="Select…" />
              </SelectTrigger>
              <SelectContent>
                {(occupations.data ?? []).map((occupation) => (
                  <SelectItem key={occupation.id} value={String(occupation.id)}>
                    {occupation.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="bulk-type" className="block text-table font-medium">
              Type
            </label>
            <Select
              value={keywordType}
              onValueChange={(value) => setKeywordType(value as KeywordType)}
            >
              <SelectTrigger id="bulk-type">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {KEYWORD_TYPES.map((type) => (
                  <SelectItem key={type} value={type}>
                    {keywordTypeLabel(type)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="bulk-priority" className="block text-table font-medium">
              Priority
            </label>
            <Select value={priority} onValueChange={setPriority}>
              <SelectTrigger id="bulk-priority">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {Array.from({ length: 10 }, (_, index) => index + 1).map((value) => (
                  <SelectItem key={value} value={String(value)}>
                    {value}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>

        <div className="space-y-1.5">
          <label htmlFor="bulk-text" className="block text-table font-medium">
            Keywords
          </label>
          <Textarea
            id="bulk-text"
            value={text}
            onChange={(event) => setText(event.target.value)}
            rows={9}
            placeholder={"warehouse worker\nfulfillment center\nforklift"}
            className="font-mono text-table"
          />
          <p
            className={
              overLimit
                ? "text-danger-foreground text-caption"
                : "text-foreground-muted text-caption"
            }
          >
            {parsed.length} unique keyword{parsed.length === 1 ? "" : "s"} to add
            {overLimit ? ` — the limit is ${MAX_KEYWORDS} per paste` : ""}
          </p>
        </div>

        {bulk.isError ? (
          <p
            role="alert"
            className="bg-danger-soft text-danger-foreground rounded-control px-3 py-2 text-table"
          >
            {describeError(bulk.error)}
          </p>
        ) : null}
      </form>

      <DialogFooter>
        <Button variant="secondary" onClick={onDone}>
          Cancel
        </Button>
        <Button
          type="submit"
          form="bulk-keyword-form"
          disabled={
            bulk.isPending || !occupationId || parsed.length === 0 || overLimit
          }
        >
          {bulk.isPending ? "Adding…" : `Add ${parsed.length || ""} keywords`}
        </Button>
      </DialogFooter>
    </>
  );
}
