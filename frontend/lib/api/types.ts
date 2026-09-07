/**
 * API contract types.
 *
 * These describe the JSON the FastAPI backend returns. They are written against
 * the schema in the specification so the data layer, tables, and charts can be
 * built and type-checked before the backend exists — and so that when it does,
 * a mismatch surfaces as a compile error rather than a runtime surprise.
 *
 * Field names are snake_case to match the API payloads exactly. No renaming
 * happens in transit; that keeps one vocabulary across the stack.
 */

import type {
  InviteStatus,
  JobStatus,
  JoinStatus,
  RelevanceBand,
  ReviewStatus,
  SourceStatus,
} from "@/lib/domain";

/** Envelope returned by every list endpoint. */
export interface Page<T> {
  readonly items: readonly T[];
  readonly total: number;
  readonly page: number;
  readonly page_size: number;
  readonly pages: number;
}

/** Standard error body returned by the API for 4xx and 5xx responses. */
export interface ApiErrorBody {
  readonly detail: string;
  readonly code?: string;
}

export interface Occupation {
  readonly id: number;
  readonly name: string;
  readonly category: string;
  readonly description: string | null;
  readonly active: boolean;
  readonly keyword_count: number;
  readonly server_count: number;
  readonly average_relevance: number | null;
  readonly created_at: string;
}

export type KeywordType =
  | "primary"
  | "related"
  | "industry"
  | "company"
  | "community"
  | "geographic"
  | "discord";

export interface Keyword {
  readonly id: number;
  readonly occupation_id: number;
  readonly occupation_name: string;
  readonly keyword: string;
  readonly keyword_type: KeywordType;
  readonly priority: number;
  readonly active: boolean;
  readonly last_used_at: string | null;
  readonly created_at: string;
}

export interface DiscordInvite {
  readonly id: number;
  readonly invite_code: string;
  readonly invite_url: string;
  readonly status: InviteStatus;
  readonly first_seen_at: string;
  readonly last_checked_at: string | null;
}

export interface ServerSourceRef {
  readonly id: number;
  readonly source_type: string;
  readonly source_url: string;
  readonly source_title: string | null;
  readonly discovered_at: string;
}

/**
 * A discovered community.
 *
 * `member_count` and `online_count` are nullable and mean "not publicly
 * available" — never zero. Any filter or aggregate over them must treat null as
 * unknown (use case UC-31).
 */
export interface DiscordServer {
  readonly id: number;
  readonly guild_id: string | null;
  readonly name: string;
  readonly description: string | null;
  readonly icon_url: string | null;
  readonly member_count: number | null;
  readonly online_count: number | null;
  readonly language: string | null;
  readonly language_confidence: number | null;
  readonly country: string | null;
  readonly country_confidence: number | null;

  /** Deterministic pre-AI score. Always present. */
  readonly keyword_score: number;
  /** Classifier score. Null when the AI stage was skipped. */
  readonly ai_relevance_score: number | null;
  /** Classifier confidence 0-1. Null when the AI stage was skipped. */
  readonly ai_confidence: number | null;
  /** Derived final score used for ranking and filtering. */
  readonly relevance_score: number;
  /** Band derived from the final score, supplied so the UI never re-derives it. */
  readonly relevance_band: RelevanceBand;

  readonly review_status: ReviewStatus;
  /** The operator's own progress. "none" until they say otherwise. */
  readonly join_status: JoinStatus;
  readonly invite_status: InviteStatus;
  readonly primary_invite_url: string | null;
  /** Occupations this community was judged relevant to. Often empty. */
  readonly occupations: readonly string[];
  /** What decided `occupations`: "human", "ai", "keyword", or null if none. */
  readonly occupations_assigned_by: "human" | "ai" | "keyword" | null;
  /**
   * Occupations whose searches turned it up. Provenance rather than a
   * judgement, and never empty for a discovered community.
   */
  readonly found_for: readonly string[];
  readonly industry: string | null;
  readonly primary_source: string | null;

  readonly first_discovered_at: string;
  readonly last_seen_at: string;
  readonly last_validated_at: string | null;
}

export interface DiscordServerDetail extends DiscordServer {
  readonly invites: readonly DiscordInvite[];
  readonly sources: readonly ServerSourceRef[];
  /** The classifier's stated reason for its most recent verdict. */
  readonly classification_reason: string | null;
}

export interface DiscoveryJob {
  readonly id: number;
  readonly status: JobStatus;
  /** Completion fraction 0-1, derived server-side from queries processed. */
  readonly progress: number;
  /** True once the job will not change again, so polling can stop. */
  readonly is_terminal: boolean;
  readonly sources: readonly string[];
  readonly occupation_id: number | null;
  readonly occupation_name: string | null;
  readonly country: string | null;
  readonly language: string | null;
  readonly started_at: string | null;
  readonly completed_at: string | null;
  readonly queries_total: number;
  readonly queries_processed: number;
  readonly search_results: number;
  readonly pages_crawled: number;
  readonly invites_found: number;
  readonly unique_servers: number;
  readonly relevant_servers: number;
  readonly duplicates_skipped: number;
  readonly errors: number;
}

export interface SourceHealth {
  readonly id: number;
  readonly name: string;
  readonly source_type: string;
  readonly status: SourceStatus;
  readonly requests_today: number;
  readonly servers_found: number;
  readonly relevant_servers: number;
  readonly success_rate: number | null;
  readonly last_request_at: string | null;
  readonly retry_after: string | null;
}

export interface DashboardStats {
  readonly total_servers: number;
  readonly valid_invites: number;
  readonly expired_invites: number;
  readonly high_relevance_servers: number;
  readonly servers_found_today: number;
  readonly servers_found_this_week: number;
  readonly running_jobs: number;
  readonly failed_jobs: number;
  readonly countries: number;
  readonly languages: number;
}

/** One point in a time-series chart. */
export interface TimeSeriesPoint {
  readonly date: string;
  readonly value: number;
}

/** One slice of a categorical breakdown. */
export interface CategoryCount {
  readonly label: string;
  readonly value: number;
}

/** Filters accepted by GET /api/servers. */
export interface ServerFilters {
  readonly search?: string;
  readonly occupation?: string;
  readonly country?: string;
  readonly language?: string;
  readonly invite_status?: InviteStatus;
  readonly review_status?: ReviewStatus;
  readonly source?: string;
  readonly min_relevance?: number;
  readonly min_members?: number;
  readonly discovered_after?: string;
  readonly page?: number;
  readonly page_size?: number;
  readonly sort?: string;
  readonly order?: "asc" | "desc";
}

/** Wire formats an export can be delivered in. */
export type ExportFormat = "csv" | "json";

/** What an export contains and how large it may be. */
export interface ExportColumns {
  readonly columns: readonly string[];
  readonly max_rows: number;
}

/** One discovery source and whether a job can select it. */
export interface Source {
  readonly source_type: string;
  readonly name: string;
  readonly description: string;
  readonly searchable: boolean;
  readonly configured: boolean;
  readonly available: boolean;
  readonly reason: string | null;
}

/** One adapter's live operational state. */
export interface SourceAdapterHealth {
  readonly name: string;
  readonly source_type: string;
  readonly status: SourceStatus;
  readonly detail: string | null;
  readonly checked_at: string;
}
