# Development Conventions

Rules that apply to every phase of this project. Derived from the "Important
Instructions" sections of [`work schedule.txt`](spec/work%20schedule.txt) and
[`purpose and architecture.txt`](spec/purpose%20and%20architecture.txt).

---

## 1. Incremental delivery

1. Complete only the phase currently in progress.
2. Do not implement future phases early.
3. Never remove or regress functionality delivered by an earlier phase.
4. A phase is finished only when it builds, lints, type-checks, and its tests pass.
5. Commit once per completed phase, using the message defined in the work schedule.

## 2. Commit format

Conventional Commits:

```
<type>(<scope>): <imperative summary>
```

| Type | Use for |
|------|---------|
| `feat` | New user-facing or system capability |
| `fix` | Bug fix |
| `perf` | Performance work |
| `security` | Hardening |
| `style` | Formatting or design-system work with no behaviour change |
| `refactor` | Restructuring with no behaviour change |
| `test` | Tests only |
| `build` | Build tooling, Docker, packaging |
| `ci` | CI pipelines |
| `ops` | Deployment and infrastructure |
| `chore` | Repository housekeeping |
| `docs` | Documentation only |

Scopes in use: `frontend`, `backend`, `database`, `auth`, `occupations`, `keywords`,
`discovery`, `crawler`, `discord`, `classification`, `ai`, `workers`, `infrastructure`,
`dashboard`, `export`, `sources`, `observability`, `docker`, `nginx`.

Each commit must represent a working unit of functionality, not merely a dependency
installation.

## 3. Code quality

**Python**

- Target Python 3.12. Full type annotations on every public function and method.
- `ruff` for linting and import ordering, `ruff format` for formatting.
- `mypy` in strict mode for `backend/`, `sources/`, and `classification/`.
- Pydantic models for all API input and output; no untyped `dict` crossing a boundary.
- Modules stay small and single-purpose. Prefer a new module over a growing one.

**TypeScript**

- `strict: true`. No `any` outside a documented, narrowly-scoped escape hatch.
- ESLint and Prettier enforced in CI.
- Components are typed with explicit prop interfaces.

**Both**

- Errors are handled explicitly. No bare `except:` and no silently swallowed rejections.
- Log at boundaries (request, task, external call) with structured context.

## 4. Configuration and secrets

- Never hardcode credentials, API keys, hostnames, or connection strings.
- All configuration is read from environment variables through a single typed settings
  object (`backend/core/config.py`).
- Every new environment variable is added to `.env.example` **in the same commit** that
  introduces it, with a comment explaining it.
- Secrets never reach the frontend bundle. Only `NEXT_PUBLIC_*` values are exposed to
  the browser, and none of them may be a credential.

## 5. Database

- Every schema change ships with an Alembic migration in the same commit.
- Migrations must be reversible; `downgrade()` is implemented and tested. A
  migration with an empty downgrade fails the test suite.
- There is exactly one Alembic head. Two heads mean a merge was skipped and
  upgrades become ambiguous; the test suite enforces this.
- After changing a model, run `alembic revision --autogenerate` and confirm the
  result is non-empty. The suite asserts that autogenerate finds nothing to do
  against a migrated database, so model drift fails CI rather than production.
- Indexes are added alongside the queries that need them.
- Money-like and count-like columns that may be unknown are **nullable**, and queries
  treat `NULL` as "unknown", never as zero. This is a hard rule for
  `discord_servers.member_count` and `online_count`.

## 6. Testing

- New functionality ships with tests in the same commit.
- The full suite runs before every commit.
- Required coverage areas: invite extraction, invite normalization, deduplication,
  keyword scoring, AI response parsing, query generation, country detection, language
  detection, pagination, and export.
- Tests must not make live network calls. External services are stubbed.

## 7. Scoring model (single source of truth)

The specification describes relevance scoring in two places with differing component
lists. This project resolves the ambiguity as follows, and this section is
authoritative:

| Field | Range | Meaning |
|-------|-------|---------|
| `keyword_score` | 0–100 | Deterministic pre-AI score from keyword, company, and context matching. Persisted. Gates AI spend. |

| `ai_relevance_score` | 0–100 | Score returned by the AI classifier. Persisted. `NULL` when AI was skipped. |
| `ai_confidence` | 0.0–1.0 | Classifier self-reported confidence. Persisted. `NULL` when AI was skipped. |
| `relevance_score` | 0–100 | Derived final score, computed from the three fields above by a single documented function. |

Rules:

- All three inputs are stored. The derived score can therefore be recomputed for the
  entire history whenever the formula changes.
- **Minimum relevance is a read-time filter, never a write-time gate.** Every discovered
  server is stored regardless of score. Thresholds only affect what is displayed or
  exported.

The keyword score also carries the terms that produced it. An operator who
disagrees with a 72 must be able to see which words caused it and fix the
keyword list, not the code.

Scoring counts negative evidence as well as positive. Occupation vocabulary is
ambiguous — "warehouse" is a map in several games, "server" is a waiter and a
machine — and scoring only positives fills the results with communities that
happen to share a noun.

Score bands, used consistently in the API and UI:

| Range | Label |
|-------|-------|
| 90–100 | Excellent |
| 75–89 | Strong |
| 60–74 | Possible |
| 40–59 | Weak |
| 0–39 | Irrelevant |

## 8. Deduplication

Merge priority:

1. Discord guild ID — authoritative, safe to merge automatically.
2. Invite code — exact match, safe to merge automatically.
3. Normalized invite URL — exact match, safe to merge automatically.
4. Server name and metadata similarity — **never merged automatically.** Flagged as a
   possible duplicate for human review.

Because guild ID is only available after an invite is validated, deduplication runs in
two passes: a cheap invite-code check before validation (to avoid revalidating known
invites), and a canonical guild merge after validation.

Every merge is reversible; the originating sources are always preserved.

## 9. External sources

- Check `robots.txt` before fetching, and cache the result per domain. This is
  enforced inside the page fetcher, so no crawl path can bypass it by
  forgetting. A missing robots.txt means allowed; an *unreadable* one (timeout,
  5xx) means declined — a site under strain told us nothing, and that is not
  permission.
- Never fetch a private, loopback, or link-local host, and re-check the
  destination after a redirect. Search results and page links are
  attacker-influenced input; without this a crafted result aims the crawler at
  internal services from inside the network.
- Apply a per-domain rate limit with exponential backoff and jitter.
- Send the crawler `User-Agent` from `CRAWLER_USER_AGENT`, including a contact URL.
- Discord invite validation uses its own dedicated, conservative rate limiter,
  independent of the crawler's, and every call queues behind a single key —
  Discord's limits are per-IP, so keying per invite would let a thousand lookups
  go out at once and defeat the mechanism.
- A 429 from Discord pauses *all* validation, not just the call that received
  it, and its `retry_after` is always honoured. When it cannot be parsed, back
  off conservatively: guessing short is how a temporary limit becomes a ban.
- Revalidation is tiered by invite state, never uniform. At ten thousand
  invites, a daily cycle is 10,000 requests a day and a fourteen-day cycle is
  714 — the difference between sustainable and blocked. `estimate_daily_requests()`
  exists so this is reasoned about rather than discovered in production.
- Discord being unreachable never marks an invite invalid. An outage says
  nothing about the invite, and marking it invalid deletes a working community
  from the results.
- One failing source never fails a discovery job. Adapters are isolated.
- A source that cannot be accessed within its own terms and anti-abuse rules is
  dropped, not worked around.

## 10. Frontend and authentication topology

The API is served under the same site as the frontend (`/` → Next.js, `/api/` →
FastAPI, routed by Nginx). This is load-bearing: the httpOnly session cookie only
works because both are same-site. Do not move the API to a separate subdomain without
redesigning authentication.

## 11. Design system

- Dark mode is the default and primary theme; it is not a later conversion.
- Colours come from semantic CSS variables. Raw hex values never appear in components.
- shadcn/ui is the base layer; application components are built on top of it rather than
  by modifying base components.
- Status is never communicated by colour alone — an icon or label always accompanies it.

## 12. Outbound requests

Anything sent to an external service — headers, redirect policy, timeouts —
must be stated **per request**, never left to a client's constructor defaults.
A caller may supply its own HTTP client for pooling or for a test, and behaviour
that lives only in `build_client` is silently dropped on every injected client.
This has already caused three bugs in this codebase: a missing API key, a
missing `User-Agent`, and redirects not being followed.

## 13. Definition of done for a phase

- [ ] Feature works end to end
- [ ] Types check (`mypy`, `tsc`)
- [ ] Lint passes (`ruff`, `eslint`)
- [ ] Tests written and passing
- [ ] Migration added if the schema changed
- [ ] `.env.example` updated if configuration changed
- [ ] `README.md` updated if setup changed
- [ ] No previously working functionality broken
- [ ] Committed with the scheduled message
