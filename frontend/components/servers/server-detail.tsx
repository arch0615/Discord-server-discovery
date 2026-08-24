"use client";

import {
  Ban,
  Check,
  CircleHelp,
  ExternalLink,
  RefreshCw,
  X,
} from "lucide-react";

import { describeError, ErrorState } from "@/components/common/error-state";
import { LoadingRows } from "@/components/common/loading-state";
import {
  ConfidenceBadge,
  InviteStatus,
  RelevanceMeter,
  StatusBadge,
} from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  useRevalidateServerDetail,
  useReviewServerDetail,
  useServerDetail,
} from "@/lib/api/hooks";
import type { DiscordServerDetail } from "@/lib/api/types";
import type { ReviewStatus } from "@/lib/domain";
import { formatDateTime, formatExactCount, formatOptional, formatRelativeTime } from "@/lib/format";

/** Server detail view (design architecture.txt section 23). */
export function ServerDetail({ serverId }: { readonly serverId: number }) {
  const query = useServerDetail(serverId);

  if (query.isError) {
    return (
      <ErrorState
        error={query.error}
        subject="this community"
        onRetry={() => void query.refetch()}
      />
    );
  }

  if (query.isPending) {
    return <LoadingRows rows={6} />;
  }

  const server = query.data;

  return (
    <div className="space-y-4">
      <ServerHeader server={server} />

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Panel title="Community information" className="xl:col-span-2">
          <dl className="grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2">
            <Field label="Description" span>
              {server.description ?? (
                <span className="text-foreground-muted">
                  No public description
                </span>
              )}
            </Field>
            <Field label="Industry">{formatOptional(server.industry)}</Field>
            <Field label="Country">
              {formatOptional(server.country)}
              {server.country_confidence !== null ? (
                <span className="text-foreground-muted ml-1.5 text-badge">
                  {Math.round(server.country_confidence * 100)}% confident
                </span>
              ) : null}
            </Field>
            <Field label="Language">
              {formatOptional(server.language)}
              {server.language_confidence !== null ? (
                <span className="text-foreground-muted ml-1.5 text-badge">
                  {Math.round(server.language_confidence * 100)}% confident
                </span>
              ) : null}
            </Field>
            <Field label="Members">
              {/* Null means not publicly available, never zero. */}
              {server.member_count === null ? (
                <span className="text-foreground-muted">
                  Not publicly available
                </span>
              ) : (
                <>
                  {formatExactCount(server.member_count)}
                  {server.online_count !== null ? (
                    <span className="text-foreground-muted ml-1.5 text-badge">
                      {formatExactCount(server.online_count)} online
                    </span>
                  ) : null}
                </>
              )}
            </Field>
            <Field label="Occupations" span>
              {server.occupations.length > 0 ? (
                <div className="flex flex-wrap gap-1">
                  {server.occupations.map((occupation) => (
                    <Badge key={occupation} variant="secondary" className="font-normal">
                      {occupation}
                    </Badge>
                  ))}
                </div>
              ) : (
                <span className="text-foreground-muted">None assigned</span>
              )}
            </Field>
            <Field label="First discovered">
              {formatDateTime(server.first_discovered_at)}
            </Field>
            <Field label="Last validated">
              {formatDateTime(server.last_validated_at)}
            </Field>
          </dl>
        </Panel>

        <Panel title="Relevance">
          <RelevanceMeter score={server.relevance_score} />

          <dl className="border-border mt-4 space-y-2.5 border-t pt-4">
            <ScoreRow
              label="Keyword score"
              hint="Deterministic, from matched terms"
              value={Math.round(server.keyword_score)}
            />
            <ScoreRow
              label="Classifier score"
              hint="Null when the AI stage was skipped"
              value={
                server.ai_relevance_score === null
                  ? null
                  : Math.round(server.ai_relevance_score)
              }
            />
            <div className="flex items-baseline justify-between gap-3">
              <span className="text-foreground-secondary text-table">
                Classifier confidence
              </span>
              <ConfidenceBadge confidence={server.ai_confidence} />
            </div>
          </dl>

          {server.classification_reason ? (
            <div className="border-border mt-4 border-t pt-4">
              <p className="text-foreground-secondary mb-1 text-caption">
                Why it scored this way
              </p>
              <p className="text-table">{server.classification_reason}</p>
            </div>
          ) : null}
        </Panel>
      </div>

      <Panel title="Invites">
        {server.invites.length === 0 ? (
          <p className="text-foreground-muted text-table">
            No invites recorded for this community.
          </p>
        ) : (
          <ul className="divide-border-subtle divide-y">
            {server.invites.map((invite) => (
              <li
                key={invite.id}
                className="flex flex-wrap items-center justify-between gap-3 py-2.5 first:pt-0 last:pb-0"
              >
                <div className="min-w-0">
                  <p className="truncate font-mono text-table">
                    {invite.invite_url.replace(/^https?:\/\//, "")}
                  </p>
                  <p className="text-foreground-muted text-badge">
                    First seen {formatRelativeTime(invite.first_seen_at)} · last
                    checked {formatRelativeTime(invite.last_checked_at)}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <InviteStatus status={invite.status} />
                  <Button variant="ghost" size="icon-sm" asChild>
                    <a
                      href={invite.invite_url}
                      target="_blank"
                      rel="noopener noreferrer nofollow"
                      aria-label={`Open ${invite.invite_code} in a new tab`}
                    >
                      <ExternalLink />
                    </a>
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Panel title={`Discovery sources (${server.sources.length})`}>
          {server.sources.length === 0 ? (
            <p className="text-foreground-muted text-table">
              No sources recorded.
            </p>
          ) : (
            <ul className="divide-border-subtle divide-y">
              {server.sources.map((source) => (
                <li key={source.id} className="py-2.5 first:pt-0 last:pb-0">
                  <div className="flex items-center gap-2">
                    <Badge variant="secondary" className="font-normal">
                      {source.source_type.replace(/_/g, " ")}
                    </Badge>
                    <span className="text-foreground-muted text-badge">
                      {formatRelativeTime(source.discovered_at)}
                    </span>
                  </div>
                  <a
                    href={source.source_url}
                    target="_blank"
                    rel="noopener noreferrer nofollow"
                    className="hover:text-primary mt-1 block truncate text-table"
                  >
                    {source.source_title ?? source.source_url}
                  </a>
                </li>
              ))}
            </ul>
          )}
        </Panel>

        <Panel title="Review">
          <ReviewActions server={server} />
        </Panel>
      </div>
    </div>
  );
}

function ServerHeader({ server }: { readonly server: DiscordServerDetail }) {
  const revalidate = useRevalidateServerDetail(server.id);

  return (
    <header className="rounded-card border-border bg-surface flex flex-wrap items-start justify-between gap-4 border p-5">
      <div className="flex min-w-0 items-start gap-3">
        {server.icon_url ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={server.icon_url}
            alt=""
            width={48}
            height={48}
            className="size-12 shrink-0 rounded-lg object-cover"
          />
        ) : (
          <span
            aria-hidden="true"
            className="bg-surface-elevated text-foreground-secondary flex size-12 shrink-0 items-center justify-center rounded-lg text-section font-medium"
          >
            {server.name.charAt(0).toUpperCase()}
          </span>
        )}

        <div className="min-w-0">
          <h2 className="truncate text-section font-semibold">{server.name}</h2>
          <div className="mt-1.5 flex flex-wrap items-center gap-2">
            <InviteStatus status={server.invite_status} />
            {server.industry ? (
              <Badge variant="secondary" className="font-normal">
                {server.industry}
              </Badge>
            ) : null}
            {server.review_status !== "unreviewed" ? (
              <StatusBadge
                tone={
                  server.review_status === "relevant"
                    ? "success"
                    : server.review_status === "blocked"
                      ? "danger"
                      : server.review_status === "maybe"
                        ? "warning"
                        : "neutral"
                }
                label={`Reviewed: ${server.review_status}`}
              />
            ) : null}
          </div>
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-2">
        {server.primary_invite_url ? (
          <Button variant="secondary" size="sm" asChild>
            {/* Opens the invite; never joins on the operator's behalf. */}
            <a
              href={server.primary_invite_url}
              target="_blank"
              rel="noopener noreferrer nofollow"
            >
              <ExternalLink />
              Open invite
            </a>
          </Button>
        ) : null}
        <Button
          variant="secondary"
          size="sm"
          onClick={() => revalidate.mutate()}
          disabled={revalidate.isPending}
        >
          <RefreshCw className={revalidate.isPending ? "animate-spin" : undefined} />
          {revalidate.isPending ? "Queueing…" : "Revalidate"}
        </Button>
      </div>
    </header>
  );
}

function ReviewActions({ server }: { readonly server: DiscordServerDetail }) {
  const review = useReviewServerDetail(server.id);

  const options: {
    status: ReviewStatus;
    label: string;
    icon: React.ReactNode;
    variant?: "default" | "secondary" | "danger";
  }[] = [
    { status: "relevant", label: "Relevant", icon: <Check /> },
    { status: "maybe", label: "Maybe", icon: <CircleHelp />, variant: "secondary" },
    { status: "irrelevant", label: "Irrelevant", icon: <X />, variant: "secondary" },
    { status: "blocked", label: "Block", icon: <Ban />, variant: "danger" },
  ];

  return (
    <div>
      <p className="text-foreground-secondary mb-3 text-table">
        Your verdict is recorded separately from the classifier&apos;s and does
        not overwrite it, so a disagreement stays visible.
      </p>

      <div className="flex flex-wrap gap-2">
        {options.map((option) => (
          <Button
            key={option.status}
            size="sm"
            variant={
              server.review_status === option.status
                ? "default"
                : (option.variant ?? "secondary")
            }
            disabled={review.isPending}
            onClick={() => review.mutate({ review_status: option.status })}
          >
            {option.icon}
            {option.label}
          </Button>
        ))}
      </div>

      {review.isError ? (
        <p
          role="alert"
          className="bg-danger-soft text-danger-foreground mt-3 rounded-control px-3 py-2 text-table"
        >
          {describeError(review.error)}
        </p>
      ) : null}

      {server.review_status === "blocked" ? (
        <p className="text-foreground-muted mt-3 text-caption">
          This community is on the blocklist and will be excluded from future
          discovery results, including if it is found again through another
          source.
        </p>
      ) : null}
    </div>
  );
}

function Panel({
  title,
  children,
  className,
}: {
  readonly title: string;
  readonly children: React.ReactNode;
  readonly className?: string;
}) {
  return (
    <section
      className={`rounded-card border-border bg-surface border p-5 ${className ?? ""}`}
    >
      <h3 className="mb-4 text-body font-semibold">{title}</h3>
      {children}
    </section>
  );
}

function Field({
  label,
  children,
  span = false,
}: {
  readonly label: string;
  readonly children: React.ReactNode;
  readonly span?: boolean;
}) {
  return (
    <div className={span ? "sm:col-span-2" : undefined}>
      <dt className="text-foreground-secondary text-caption">{label}</dt>
      <dd className="mt-0.5 text-table">{children}</dd>
    </div>
  );
}

function ScoreRow({
  label,
  hint,
  value,
}: {
  readonly label: string;
  readonly hint: string;
  readonly value: number | null;
}) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <span className="text-foreground-secondary text-table" title={hint}>
        {label}
      </span>
      <span className="text-table font-medium tabular-nums">
        {/* Null means the stage never ran, which is not the same as zero. */}
        {value === null ? (
          <span className="text-foreground-muted font-normal">Not classified</span>
        ) : (
          value
        )}
      </span>
    </div>
  );
}
