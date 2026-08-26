"use client";

import { Play } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { describeError } from "@/components/common/error-state";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { useOccupations, useSources, useStartDiscovery } from "@/lib/api/hooks";

import { OccupationPicker } from "./occupation-picker";

const SOURCE_LABELS: Record<string, string> = {
  search_engine: "Search API",
  reddit: "Reddit",
  directory: "Discord directories",
  forum: "Forums",
  website: "Websites",
  manual: "Manual entry",
};

const COUNTRIES = [
  "United States",
  "United Kingdom",
  "Canada",
  "Australia",
  "Ireland",
  "New Zealand",
] as const;

const LANGUAGES = [
  "English",
  "Spanish",
  "Portuguese",
  "French",
  "German",
] as const;

const ANY = "__any__";

/** Discovery configuration (design architecture.txt section 27). */
export function DiscoveryForm() {
  const router = useRouter();
  const occupations = useOccupations(true);
  const catalogue = useSources();
  const start = useStartDiscovery();

  const [occupationIds, setOccupationIds] = useState<number[]>([]);
  const [country, setCountry] = useState<string>(ANY);
  const [language, setLanguage] = useState<string>(ANY);
  const [sources, setSources] = useState<string[]>(["search_engine"]);
  const [maxQueries, setMaxQueries] = useState("100");
  const [minRelevance, setMinRelevance] = useState("60");
  const [forceRefresh, setForceRefresh] = useState(false);

  // Sources that can answer a query at all. A crawled-only source has no
  // place in a launch form, and an unconfigured one is shown but disabled so
  // the operator learns why rather than being refused after pressing start.
  const selectable = (catalogue.data ?? []).filter(
    (source) => source.searchable,
  );
  const available = selectable.filter((source) => source.available);

  // Drop a pre-selected source the deployment cannot actually run, so the
  // default selection never produces a launch that is refused.
  const chosen = sources.filter((entry) =>
    available.some((source) => source.source_type === entry),
  );

  const queries = Number(maxQueries);
  const relevance = Number(minRelevance);
  const valid =
    occupationIds.length > 0 &&
    chosen.length > 0 &&
    Number.isFinite(queries) &&
    queries >= 1 &&
    queries <= 500 &&
    Number.isFinite(relevance) &&
    relevance >= 0 &&
    relevance <= 100;

  return (
    <form
      className="container-form space-y-6"
      onSubmit={(event) => {
        event.preventDefault();
        start.mutate(
          {
            occupation_ids: occupationIds,
            country: country === ANY ? undefined : country,
            language: language === ANY ? undefined : language,
            sources: chosen,
            max_queries: queries,
            min_relevance: relevance,
            force_refresh: forceRefresh,
          },
          {
            onSuccess: (jobs) => {
              // One run goes straight to its own page; several go to the
              // history, which is the only screen that shows them together.
              router.push(
                jobs.length === 1
                  ? `/discovery/${jobs[0].id}`
                  : "/discovery/history",
              );
            },
          },
        );
      }}
    >
      <Section title="Target" description="What this run is looking for.">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <Field label="Occupations" htmlFor="occupation" required>
            <OccupationPicker
              id="occupation"
              occupations={occupations.data ?? []}
              selected={occupationIds}
              onChange={setOccupationIds}
              loading={occupations.isPending}
            />
            {occupations.data?.length === 0 && !occupations.isPending ? (
              <p className="text-foreground-muted mt-1 text-caption">
                No active occupations. Add one before running discovery.
              </p>
            ) : null}
          </Field>

          <Field label="Country" htmlFor="country">
            <Select value={country} onValueChange={setCountry}>
              <SelectTrigger id="country">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ANY}>Any country</SelectItem>
                {COUNTRIES.map((entry) => (
                  <SelectItem key={entry} value={entry}>
                    {entry}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>

          <Field label="Language" htmlFor="language">
            <Select value={language} onValueChange={setLanguage}>
              <SelectTrigger id="language">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ANY}>Any language</SelectItem>
                {LANGUAGES.map((entry) => (
                  <SelectItem key={entry} value={entry}>
                    {entry}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
        </div>
      </Section>

      <Section
        title="Sources"
        description="Each runs independently. One failing does not stop the others."
      >
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {selectable.map((source) => (
            <label
              key={source.source_type}
              aria-disabled={!source.available}
              className={
                source.available
                  ? "border-border hover:bg-surface-secondary flex cursor-pointer items-start gap-3 rounded-control border p-3"
                  : "border-border flex cursor-not-allowed items-start gap-3 rounded-control border p-3 opacity-60"
              }
            >
              <Checkbox
                checked={sources.includes(source.source_type)}
                disabled={!source.available}
                onCheckedChange={(checked) =>
                  setSources((current) =>
                    checked
                      ? [...current, source.source_type]
                      : current.filter((entry) => entry !== source.source_type),
                  )
                }
                className="mt-0.5"
              />
              <span>
                <span className="block text-table font-medium">
                  {SOURCE_LABELS[source.source_type] ?? source.name}
                </span>
                <span className="text-foreground-muted block text-caption">
                  {/* An unavailable source says why, rather than looking broken. */}
                  {source.reason ?? source.description}
                </span>
              </span>
            </label>
          ))}
        </div>
        {catalogue.isPending ? null : available.length === 0 ? (
          <p className="text-danger-foreground mt-2 text-caption">
            No source is configured, so a run would have nothing to search. Add
            credentials for at least one source.
          </p>
        ) : chosen.length === 0 ? (
          <p className="text-danger-foreground mt-2 text-caption">
            Select at least one source.
          </p>
        ) : null}
      </Section>

      <Section
        title="Limits"
        description="Search requests are paid and quota-limited, so a run is bounded."
      >
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Field label="Maximum queries" htmlFor="max-queries">
            <Input
              id="max-queries"
              type="number"
              min={1}
              max={500}
              value={maxQueries}
              onChange={(event) => setMaxQueries(event.target.value)}
            />
            <p className="text-foreground-muted mt-1 text-caption">
              Highest-priority queries run first, so a small budget is still
              spent on the most promising ones.
              {/* Stated because it is the opposite of what most forms do:
                  ticking more occupations does not spend more. */}
              {occupationIds.length > 1
                ? ` Shared across ${occupationIds.length} runs — about ${Math.floor(
                    (Number(maxQueries) || 0) / occupationIds.length,
                  )} queries each, not ${maxQueries} apiece.`
                : ""}
            </p>
          </Field>

          <Field label="Minimum relevance" htmlFor="min-relevance">
            <Input
              id="min-relevance"
              type="number"
              min={0}
              max={100}
              value={minRelevance}
              onChange={(event) => setMinRelevance(event.target.value)}
            />
            <p className="text-foreground-muted mt-1 text-caption">
              Everything discovered is stored regardless; this sets what counts
              as a find for this run.
            </p>
          </Field>
        </div>

        <label className="border-border mt-4 flex items-start gap-3 rounded-control border p-3">
          <Switch
            checked={forceRefresh}
            onCheckedChange={setForceRefresh}
            className="mt-0.5"
          />
          <span>
            <span className="block text-table font-medium">
              Re-run recent queries
            </span>
            <span className="text-foreground-muted block text-caption">
              Off by default. Queries executed in the last twelve hours are
              normally skipped, since re-asking them spends quota to rediscover
              the same pages.
            </span>
          </span>
        </label>
      </Section>

      {start.isError ? (
        <p
          role="alert"
          className="bg-danger-soft text-danger-foreground rounded-control px-3 py-2 text-table"
        >
          {describeError(start.error)}
        </p>
      ) : null}

      <div className="flex justify-end">
        <Button type="submit" disabled={!valid || start.isPending}>
          <Play />
          {start.isPending ? "Starting…" : "Start discovery"}
        </Button>
      </div>
    </form>
  );
}

function Section({
  title,
  description,
  children,
}: {
  readonly title: string;
  readonly description: string;
  readonly children: React.ReactNode;
}) {
  return (
    <section className="rounded-card border-border bg-surface border p-5">
      <h2 className="text-body font-semibold">{title}</h2>
      <p className="text-foreground-secondary mt-0.5 mb-4 text-caption">
        {description}
      </p>
      {children}
    </section>
  );
}

function Field({
  label,
  htmlFor,
  required = false,
  children,
}: {
  readonly label: string;
  readonly htmlFor: string;
  readonly required?: boolean;
  readonly children: React.ReactNode;
}) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={htmlFor} className="block text-table font-medium">
        {label}
        {required ? (
          <span className="text-foreground-muted"> (required)</span>
        ) : null}
      </label>
      {children}
    </div>
  );
}
