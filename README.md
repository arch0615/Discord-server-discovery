# Discord Workforce Discovery Platform

A discovery and research platform that finds, validates, classifies, and organizes
**publicly advertised** Discord communities related to specific frontline occupations
(retail, warehouse/logistics, manufacturing, healthcare support, hospitality).

Instead of manually searching Google, Reddit, forums, and Discord directories, an
administrator defines a target — occupation, country, language — and the system
generates search queries, searches public sources, extracts Discord invites,
validates them, removes duplicates, classifies the communities, ranks them by
relevance, and presents them in a single dashboard.

> **Scope boundary.** This system operates *only* on publicly accessible community
> information. It does not access private servers, private channels, member data, or
> messages, and it does not circumvent authentication, permissions, or anti-abuse
> mechanisms. See [Operating principles](#operating-principles).

---

## Status

All thirty phases of [`work schedule.txt`](docs/spec/work%20schedule.txt) are built:
frontend, backend, the discovery pipeline, its sources, export, observability,
tests, containers, the reverse proxy, CI, deployment, and hardening.
[`docs/CONVENTIONS.md`](docs/CONVENTIONS.md) records the decisions that were not
settled by the specification, and why.

| Layer | State |
|-------|-------|
| Frontend (Next.js, TanStack Query, Recharts) | Built — 48 component tests |
| Backend (FastAPI, SQLAlchemy, Alembic) | Built — 911 tests |
| Discovery pipeline (Celery, eight queues) | Built |
| Sources (Brave, Reddit, two directories) | Built — see [`docs/SOURCES.md`](docs/SOURCES.md) |
| End-to-end (Playwright) | Built — 15 tests over the whole workflow |
| Containers, proxy, CI, deployment | Built — see [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) |

What is **not** done: the Docker images and the Nginx configuration have never
been built or started, because the environment this was developed in has no
Docker. Everything about them that can be checked without it is checked, in CI
and by tests — the compose files parse, the Dockerfile paths exist, the queue
names match the code, the Nginx template passes `nginx -t` after substitution —
but the first real `docker compose up` will be the first real one.

---

## Architecture

```
                            ┌──────────────┐
                            │    Nginx     │
                            └──────┬───────┘
                     /             │            /api/
            ┌──────────────┐       │       ┌──────────────┐
            │   Next.js    │◀──────┴──────▶│   FastAPI    │
            │   frontend   │                │   backend    │
            └──────────────┘                └──────┬───────┘
                                                   │
                                  ┌────────────────┼────────────────┐
                                  ▼                                 ▼
                          ┌──────────────┐                  ┌──────────────┐
                          │  PostgreSQL  │                  │    Redis     │
                          └──────────────┘                  └──────┬───────┘
                                                                    │
                                                          ┌─────────▼─────────┐
                                                          │  Celery workers   │
                                                          │  + Celery Beat    │
                                                          └─────────┬─────────┘
                                                                    │
   ┌────────────────────────────────────────────────────────────────┘
   ▼
Discovery pipeline
   query generator → search providers → page crawler → invite extractor
   → invite validator → deduplication → keyword scoring → AI classification
   → language/country inference → PostgreSQL → dashboard
```

### Repository layout

| Path | Contents |
|------|----------|
| `frontend/` | Next.js + React + TypeScript + Tailwind + shadcn/ui dashboard |
| `backend/` | FastAPI application: `api/`, `core/`, `models/`, `schemas/`, `services/`, `repositories/` |
| `workers/` | Celery workers: `discovery/`, `crawler/`, `discord/`, `classification/`, `maintenance/` |
| `sources/` | Pluggable discovery source adapters (search engines, Reddit, directories, websites) |
| `classification/` | Keyword scoring, AI classification, language and country detection |
| `migrations/` | Alembic database migrations |
| `tests/` | Pytest suites for backend, sources, classification, and end-to-end flows |
| `nginx/`, `docker/` | Deployment configuration |
| `docs/` | Development conventions and architecture decisions |
| `scripts/` | Local development helper scripts |

The four Python packages (`backend`, `workers`, `sources`, `classification`) live at the
repository root and share a single virtual environment and `pyproject.toml`, so a worker
can import `backend.core.config` without duplicating configuration.

---

## Requirements

| Tool | Version | Notes |
|------|---------|-------|
| Python | 3.12+ | Managed with [`uv`](https://docs.astral.sh/uv/) |
| Node.js | 20+ | 24.x used in development |
| PostgreSQL | 16+ | Primary datastore |
| Redis | 7+ | Celery broker and cache (introduced in Phase 15) |
| Docker | 24+ | Optional for local dev; required for the production deployment (Phase 26) |

---

## Getting started

```bash
# 1. Clone and enter the repository
git clone <repository-url> discord-workforce-discovery
cd discord-workforce-discovery

# 2. Create your environment file
cp .env.example .env
#    Then edit .env — at minimum set POSTGRES_PASSWORD, DATABASE_URL and JWT_SECRET_KEY.
#    Generate a secret with: openssl rand -hex 32

# 3. Python toolchain
uv sync                      # creates .venv and installs backend dependencies

# 4. Frontend toolchain
cd frontend && npm install && cd ..
```

### Or with Docker

```bash
cp .env.example .env          # works with no API keys at all
docker compose up --build     # http://localhost:3000
```

Sources without credentials report themselves unconfigured on the Sources page
rather than failing, and a discovery run refuses to start with a readable
message instead of running and finding nothing.

### Running the frontend

```bash
cd frontend
cp ../.env.example .env.local      # then trim to the NEXT_PUBLIC_* values
npm run dev                        # http://localhost:3000
```

| Script | Purpose |
|--------|---------|
| `npm run dev` | Development server with hot reload |
| `npm run build` | Production build |
| `npm run start` | Serve a production build |
| `npm run lint` | ESLint |
| `npm run typecheck` | `tsc --noEmit` |
| `npm run test` | Component tests (Vitest, React Testing Library) |
| `npm run e2e` | End-to-end tests (Playwright, against a running stack) |

The frontend reads `NEXT_PUBLIC_API_BASE_URL` and `NEXT_PUBLIC_APP_NAME` from
`frontend/.env.local`. These are inlined into the browser bundle at build time,
so they must never hold a credential.

### Local database

The project ships a helper that runs PostgreSQL as the current user — no root
access and no changes to a system-wide PostgreSQL:

```bash
scripts/dev-db.sh init      # create the cluster plus dev and test databases
scripts/dev-db.sh start     # start it   (listens on 55432)
scripts/dev-db.sh stop      # stop it
scripts/dev-db.sh psql      # open a shell
scripts/dev-db.sh destroy   # remove the cluster and its data
```

The cluster lives in `./pgdata` (git-ignored) and uses port 55432 so it cannot
collide with a system PostgreSQL on 5432. Then point your `.env` at it:

```
DATABASE_URL=postgresql+asyncpg://discovery:devpassword@localhost:55432/discord_discovery
```

In production, set `DATABASE_URL` to a managed or containerised PostgreSQL and
this script is not involved.

### First account

There is no public sign-up — accounts exist only because an administrator made
one:

```bash
uv run python scripts/create_user.py --email you@example.com --role admin
```

The password is prompted for rather than passed as an argument, so it never
lands in shell history.

### Redis

Required for the worker queue, and for quotas and rate limits that must hold
across processes rather than per process:

```bash
sudo apt install redis-server      # or: docker run -p 6379:6379 redis:7
```

Point `REDIS_URL` at it. Without Redis the API still starts and readiness
reports it unavailable; background workers cannot run.

### Running workers

Each pipeline stage has its own queue, because the stages differ in kind: search
is paid and quota-limited, crawling is bandwidth-bound, and Discord validation
must stay near-serial since its limits are per-IP.

```bash
uv run celery -A workers.app worker -Q discovery.search    -c 2
uv run celery -A workers.app worker -Q discovery.crawl     -c 4
uv run celery -A workers.app worker -Q discord.validate    -c 1   # keep at 1
uv run celery -A workers.app worker -Q server.classify     -c 2
uv run celery -A workers.app worker -Q server.deduplicate,server.revalidate,maintenance -c 2

uv run celery -A workers.app beat                                  # scheduler
```

Raising the `discord.validate` concurrency multiplies the request rate against
Discord directly. It is the one number here that should not be tuned upward
without measuring.

### Running the backend

```bash
uv sync                                        # creates .venv, installs deps
uv run uvicorn backend.main:app --reload       # http://localhost:8000
```

| Command | Purpose |
|---------|---------|
| `uv run uvicorn backend.main:app --reload` | Development server |
| `uv run pytest` | Test suite |
| `uv run ruff check .` | Lint |
| `uv run ruff format .` | Format |
| `uv run mypy backend/` | Strict type check |
| `uv run alembic upgrade head` | Apply migrations |
| `uv run alembic downgrade -1` | Roll back one migration |
| `uv run alembic revision --autogenerate -m "..."` | Generate a migration from model changes |
| `uv run python scripts/create_user.py --email you@example.com` | Create an operator account |
| `uv run python scripts/seed.py` | Load reference data (idempotent) |
| `uv run python scripts/seed_demo.py` | Load fabricated sample communities, so a fresh install has something to look at |
| `uv run python scripts/seed_demo.py --clear` | Remove them again |
| `scripts/backup.sh` | Dump the database, restore the dump to verify it, prune old ones |
| `sudo scripts/provision.sh` | Prepare an Ubuntu host (Docker, firewall, service user) |

Migrations resolve their target database in this order: a URL set explicitly on
the Alembic config, then `ALEMBIC_DATABASE_URL`, then the application settings —
so an ordinary run can never migrate a different database than the service talks
to, while a deploy step or test harness can still target one deliberately.

Useful endpoints:

| Endpoint | Purpose |
|----------|---------|
| `GET /api/health` | Liveness — touches nothing external |
| `GET /api/health/ready` | Readiness — per-dependency state, 503 when unavailable |
| `POST /api/auth/login` | Sign in; sets httpOnly session cookies |
| `POST /api/auth/logout` | Clear the session |
| `GET /api/auth/me` | The signed-in account |
| `POST /api/auth/refresh` | Roll the session forward |
| `GET/POST /api/occupations` | List and create discovery targets |
| `PATCH/DELETE /api/occupations/{id}` | Update, deactivate, or remove one |
| `GET/POST /api/keywords` | List (filtered, paginated) and add keywords |
| `POST /api/keywords/bulk` | Paste many keywords at once |
| `PATCH/DELETE /api/keywords/{id}` | Update or remove a keyword |
| `GET /api/queries` | Stored queries ranked by measured effectiveness |
| `GET /api/queries/preview` | Dry-run generation — see what a job would search |
| `GET /api/servers` | Filtered, sorted, paginated communities |
| `GET /api/servers/{id}` | One community with invites, sources, and reasoning |
| `PATCH /api/servers/{id}` | Record an operator's review verdict |
| `POST /api/servers/bulk-review` | Apply one verdict to several |
| `POST /api/servers/{id}/revalidate` | Queue an immediate invite recheck |
| `/docs` | Interactive OpenAPI docs (disabled in production) |

Worker instructions are added as those phases land.

---

## Operating principles

These are product requirements, not aspirations. They constrain what the code is
allowed to do.

1. **Public sources only.** Only information reachable without authentication is
   collected — public search results, public pages, public directory listings, public
   invite metadata.
2. **No private access.** The system never joins servers automatically, reads private
   channels, collects messages, enumerates members, or guesses invite codes.
3. **No circumvention.** Authentication, permissions, rate limits, CAPTCHAs, and other
   anti-abuse mechanisms are respected, never evaded. A source that cannot be accessed
   within its own rules is dropped, not worked around.
4. **Community-level data only.** Stored records describe *communities*, not people. No
   table holds member identity, and no adapter has a code path that could produce it.
5. **Polite crawling.** `robots.txt` is honoured, requests are rate limited per domain
   with backoff and jitter, and the crawler identifies itself with a reachable contact.
6. **Official APIs preferred.** Where a source offers a supported API, it is used in
   preference to scraping.
7. **Quality over volume.** The objective is a well-classified set of genuinely relevant
   communities, not the largest possible count of Discord links.

---

## Specification documents

| Document | Contents |
|----------|----------|
| [`purpose and architecture.txt`](docs/spec/purpose%20and%20architecture.txt) | Product purpose, discovery engine, schema, API surface, phases |
| [`use case.txt`](docs/spec/use%20case.txt) | UC-01 … UC-100 detailed use cases and actor diagrams |
| [`design architecture.txt`](docs/spec/design%20architecture.txt) | Dark-mode design system, tokens, and per-page layouts |
| [`tech stack.txt`](docs/spec/tech%20stack.txt) | Technology selection and rationale |
| [`work schedule.txt`](docs/spec/work%20schedule.txt) | Phase-by-phase development and commit plan |

---

## License

Proprietary. All rights reserved.
