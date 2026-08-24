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
import { useOccupations, useStartDiscovery } from "@/lib/api/hooks";

const SOURCES = [
  { value: "search_engine", label: "Search API", hint: "Paid and quota-limited" },
  { value: "reddit", label: "Reddit", hint: "Where invites are most often shared" },
  { value: "directory", label: "Discord directories", hint: "Public listing sites" },
  { value: "forum", label: "Forums", hint: "Community message boards" },
] as const;

const COUNTRIES = [
  "United States",
  "United Kingdom",
  "Canada",
  "Australia",
  "Ireland",
  "New Zealand",
] as const;

const LANGUAGES = ["English", "Spanish", "Portuguese", "French", "German"] as const;

const ANY = "__any__";

/** Discovery configuration (design architecture.txt section 27). */
export function DiscoveryForm() {
  const router = useRouter();
  const occupations = useOccupations(true);
  const start = useStartDiscovery();

  const [occupationId, setOccupationId] = useState("");
  const [country, setCountry] = useState<string>(ANY);
  const [language, setLanguage] = useState<string>(ANY);
  const [sources, setSources] = useState<string[]>(["search_engine"]);
  const [maxQueries, setMaxQueries] = useState("100");
  const [minRelevance, setMinRelevance] = useState("60");
  const [forceRefresh, setForceRefresh] = useState(false);

  const queries = Number(maxQueries);
  const relevance = Number(minRelevance);
  const valid =
    occupationId !== "" &&
    sources.length > 0 &&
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
            occupation_id: Number(occupationId),
            country: country === ANY ? undefined : country,
            language: language === ANY ? undefined : language,
            sources,
            max_queries: queries,
            min_relevance: relevance,
            force_refresh: forceRefresh,
          },
          {
            onSuccess: (job) => router.push(`/discovery/${job.id}`),
          },
        );
      }}
    >
      <Section
        title="Target"
        description="What this run is looking for."
      >
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <Field label="Occupation" htmlFor="occupation" required>
            <Select value={occupationId} onValueChange={setOccupationId}>
              <SelectTrigger id="occupation">
                <SelectValue placeholder="Select an occupation" />
              </SelectTrigger>
              <SelectContent>
                {(occupations.data ?? []).map((occupation) => (
                  <SelectItem key={occupation.id} value={String(occupation.id)}>
                    {occupation.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            {occupations.data?.length === 0 ? (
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
          {SOURCES.map((source) => (
            <label
              key={source.value}
              className="border-border hover:bg-surface-secondary flex cursor-pointer items-start gap-3 rounded-control border p-3"
            >
              <Checkbox
                checked={sources.includes(source.value)}
                onCheckedChange={(checked) =>
                  setSources((current) =>
                    checked
                      ? [...current, source.value]
                      : current.filter((entry) => entry !== source.value),
                  )
                }
                className="mt-0.5"
              />
              <span>
                <span className="block text-table font-medium">{source.label}</span>
                <span className="text-foreground-muted block text-caption">
                  {source.hint}
                </span>
              </span>
            </label>
          ))}
        </div>
        {sources.length === 0 ? (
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
        {required ? <span className="text-foreground-muted"> (required)</span> : null}
      </label>
      {children}
    </div>
  );
}
