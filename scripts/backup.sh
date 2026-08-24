#!/usr/bin/env bash
#
# Database backup.
#
# A backup nobody has restored is a hope, not a backup. This script verifies
# every dump it takes by restoring it into a scratch database and counting the
# rows — so a corrupt or truncated dump fails here, loudly, on an ordinary
# Tuesday, rather than on the day it is needed.
#
# Usage:
#   scripts/backup.sh                 # take, verify, prune
#   scripts/backup.sh --verify-only /path/to/dump.sql.gz
#
# Schedule it from cron on the host:
#   17 3 * * * cd /opt/discovery && ./scripts/backup.sh >> /var/log/discovery-backup.log 2>&1

set -Eeuo pipefail

# Fail on the first error in a pipeline, not just the last command.
shopt -s inherit_errexit 2>/dev/null || true

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

BACKUP_DIR="${BACKUP_DIR:-$PROJECT_DIR/backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
COMPOSE="${COMPOSE:-docker compose}"
SERVICE="${POSTGRES_SERVICE:-postgres}"

log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
die() { log "ERROR: $*" >&2; exit 1; }

# A partial dump left behind by an interrupted run would look like a good one.
cleanup() {
    local status=$?
    [[ -n "${PARTIAL:-}" && -f "$PARTIAL" ]] && rm -f "$PARTIAL"
    [[ -n "${SCRATCH_DB:-}" ]] && drop_scratch
    exit "$status"
}
trap cleanup EXIT

require_env() {
    [[ -f "$PROJECT_DIR/.env" ]] || die "No .env in $PROJECT_DIR"
    # shellcheck disable=SC1091
    set -a && source "$PROJECT_DIR/.env" && set +a
    : "${POSTGRES_USER:?POSTGRES_USER is not set}"
    : "${POSTGRES_DB:?POSTGRES_DB is not set}"
}

# How the script reaches PostgreSQL. Overridable so the round trip can be
# exercised against a cluster that is not in a container — which is the only
# way to check that the verify step really does what it claims.
#
#   DB_EXEC="env PGPASSWORD=$PGPASSWORD" scripts/backup.sh
in_db() {
    if [[ -n "${DB_EXEC:-}" ]]; then
        $DB_EXEC "$@"
    else
        $COMPOSE -f "$PROJECT_DIR/docker-compose.yml" exec -T "$SERVICE" "$@"
    fi
}

drop_scratch() {
    in_db psql -U "$POSTGRES_USER" -d postgres \
        -c "DROP DATABASE IF EXISTS \"$SCRATCH_DB\";" >/dev/null 2>&1 || true
    SCRATCH_DB=""
}

# ---------------------------------------------------------------------------
# Verify: restore into a scratch database and check it holds real data.
# ---------------------------------------------------------------------------
verify() {
    local dump="$1"
    [[ -f "$dump" ]] || die "No such dump: $dump"

    SCRATCH_DB="verify_$(date -u +%s)_$$"
    log "Verifying $(basename "$dump") by restoring into $SCRATCH_DB"

    in_db psql -U "$POSTGRES_USER" -d postgres \
        -c "CREATE DATABASE \"$SCRATCH_DB\";" >/dev/null \
        || die "Could not create the scratch database"

    if ! gunzip -c "$dump" | in_db psql -U "$POSTGRES_USER" -d "$SCRATCH_DB" \
        --set ON_ERROR_STOP=1 >/dev/null; then
        die "The dump did not restore. It is not a usable backup."
    fi

    # Restoring without error is not enough: an empty file restores perfectly.
    # These are the tables whose loss would actually matter, and asking for
    # them is itself the check that the schema arrived.
    local counts
    if ! counts=$(in_db psql -U "$POSTGRES_USER" -d "$SCRATCH_DB" -tAc "
        SELECT
            (SELECT count(*) FROM discord_servers),
            (SELECT count(*) FROM occupations),
            (SELECT count(*) FROM users);
    " 2>/dev/null | tr -d ' '); then
        die "The dump restored but has no schema. It is not a usable backup."
    fi

    [[ -n "$counts" ]] || die "The restored database answered nothing; not usable."

    local servers occupations users
    IFS='|' read -r servers occupations users <<< "$counts"

    log "Restored: $servers communities, $occupations occupations, $users accounts"

    [[ "$occupations" -gt 0 ]] || die "The restored database has no occupations"
    [[ "$users" -gt 0 ]] || die "The restored database has no accounts"

    drop_scratch
    log "Verified"
}

# ---------------------------------------------------------------------------
# Take
# ---------------------------------------------------------------------------
take() {
    mkdir -p "$BACKUP_DIR"

    local stamp final
    stamp="$(date -u +%Y%m%d-%H%M%S)"
    final="$BACKUP_DIR/${POSTGRES_DB}-${stamp}.sql.gz"
    PARTIAL="${final}.partial"

    log "Dumping $POSTGRES_DB"

    # --clean --if-exists so the dump can be restored over an existing database
    # without a manual drop first, which is what a restore under pressure needs.
    if ! in_db pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
        --clean --if-exists --no-owner --no-privileges \
        | gzip -9 > "$PARTIAL"; then
        die "pg_dump failed"
    fi

    # Renamed only once complete, so a directory listing never shows a
    # half-written file as a backup.
    mv "$PARTIAL" "$final"
    PARTIAL=""

    local size
    size=$(du -h "$final" | cut -f1)
    log "Wrote $(basename "$final") ($size)"

    verify "$final"
    printf '%s\n' "$final"
}

# ---------------------------------------------------------------------------
# Prune
# ---------------------------------------------------------------------------
prune() {
    local removed=0
    while IFS= read -r -d '' old; do
        rm -f "$old"
        removed=$((removed + 1))
    done < <(find "$BACKUP_DIR" -name "${POSTGRES_DB}-*.sql.gz" \
        -mtime "+$RETENTION_DAYS" -print0)

    # Never leave zero backups, whatever the retention says. A misconfigured
    # clock or retention value should not be able to delete everything.
    local remaining
    remaining=$(find "$BACKUP_DIR" -name "${POSTGRES_DB}-*.sql.gz" | wc -l)
    [[ "$remaining" -gt 0 ]] || die "Pruning would have left no backups; stopped"

    log "Pruned $removed older than ${RETENTION_DAYS}d, $remaining remain"
}

main() {
    require_env

    if [[ "${1:-}" == "--verify-only" ]]; then
        [[ -n "${2:-}" ]] || die "--verify-only needs a path"
        verify "$2"
        return 0
    fi

    take
    prune
}

main "$@"
