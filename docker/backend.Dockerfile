# The FastAPI application and the Celery workers.
#
# One image for both. They share every dependency and every line of the
# application code; the only difference is the command, and two images that must
# be kept byte-identical is a class of bug worth designing out.
#
# Browser rendering is a build argument rather than a separate image, because a
# deployment that never enables it should not carry a few hundred megabytes of
# browser it will never start.

# ---------------------------------------------------------------------------
# Builder: resolve and install dependencies into a self-contained virtualenv.
# ---------------------------------------------------------------------------
FROM python:3.12-slim-bookworm AS builder

# uv from its own published image rather than pip-installed: it pins itself,
# and this is the same tool the project is developed with.
COPY --from=ghcr.io/astral-sh/uv:0.9.7 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Dependencies first, in their own layer. The lockfile changes far less often
# than the source, so an ordinary code change reuses this layer entirely.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev

# The application itself. --no-editable so the virtualenv holds a real copy
# rather than a path back to a source tree the runtime image will not have.
COPY backend ./backend
COPY workers ./workers
COPY sources ./sources
COPY classification ./classification
COPY migrations ./migrations
COPY alembic.ini ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable

# ---------------------------------------------------------------------------
# Runtime
# ---------------------------------------------------------------------------
FROM python:3.12-slim-bookworm AS runtime

ARG WITH_BROWSER=false

# curl is here for the health check and nothing else; the rest of the build
# toolchain stays in the builder stage.
RUN apt-get update \
    && apt-get install --no-install-recommends -y curl \
    && rm -rf /var/lib/apt/lists/*

# A named, unprivileged user. Running as root inside a container that reaches
# the open web is not a risk worth taking for the convenience.
RUN groupadd --system --gid 1001 app \
    && useradd --system --uid 1001 --gid app --create-home app

WORKDIR /app

COPY --from=builder --chown=app:app /app/.venv /app/.venv
COPY --chown=app:app backend ./backend
COPY --chown=app:app workers ./workers
COPY --chown=app:app sources ./sources
COPY --chown=app:app classification ./classification
COPY --chown=app:app migrations ./migrations
COPY --chown=app:app scripts ./scripts
COPY --chown=app:app alembic.ini ./

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Playwright's browser, only when asked for. Installed as the app user so the
# browser lands in a directory that user can actually read at runtime.
USER app
RUN if [ "$WITH_BROWSER" = "true" ]; then \
        /app/.venv/bin/python -m playwright install --with-deps chromium; \
    fi

EXPOSE 8000

# Liveness only: /api/health is deliberately dependency-free, so a database
# outage does not make the container look dead and get restarted into a
# crash loop while the database is what actually needs attention.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl --fail --silent http://localhost:8000/api/health || exit 1

# No --reload and no --workers: process count is the orchestrator's decision,
# and running several inside one container hides a crash from it.
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
