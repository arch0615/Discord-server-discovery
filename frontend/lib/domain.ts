/**
 * Domain vocabulary shared by the UI.
 *
 * These unions mirror the values the backend will persist. They live here so
 * presentational components can be built and tested before the API exists, and
 * so every status string in the interface comes from one place.
 */

/** Lifecycle of a single public Discord invite (use case UC-17). */
export type InviteStatus =
  | "valid"
  | "invalid"
  | "expired"
  | "unknown"
  | "unavailable";

/** Lifecycle of a discovery job (use case UC-40, UC-43). */
export type JobStatus =
  | "queued"
  | "running"
  | "completed"
  | "stopped"
  | "failed";

/** Health of an external discovery source (use case UC-60). */
export type SourceStatus =
  | "healthy"
  | "degraded"
  | "rate_limited"
  | "unavailable"
  | "disabled";

/** Operator's manual verdict on a server (use case UC-37 through UC-39). */
export type ReviewStatus = "unreviewed" | "relevant" | "maybe" | "irrelevant" | "blocked";

/**
 * What the operator has done about a server, as opposed to whether it belongs
 * in the research. Set from the table while working through a list.
 */
export type JoinStatus = "none" | "join" | "bad";

/** Relevance band derived from a 0-100 score (docs/CONVENTIONS.md section 7). */
export type RelevanceBand =
  | "excellent"
  | "strong"
  | "possible"
  | "weak"
  | "irrelevant";
