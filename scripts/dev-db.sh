#!/usr/bin/env bash
#
# Local PostgreSQL for development.
#
# Creates and runs a cluster owned by the current user, so no root access or
# system-wide PostgreSQL configuration is required. The cluster lives in
# ./pgdata (git-ignored) and listens on a non-default port so it cannot collide
# with a system PostgreSQL on 5432.
#
# Usage:
#   scripts/dev-db.sh init     create the cluster and both databases
#   scripts/dev-db.sh start    start the server
#   scripts/dev-db.sh stop     stop the server
#   scripts/dev-db.sh status   report whether it is running
#   scripts/dev-db.sh psql     open a shell against the dev database
#   scripts/dev-db.sh destroy  stop and delete the cluster and all its data
#
# Production uses a managed or containerised PostgreSQL; point DATABASE_URL at
# it and this script is not involved.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PGDATA="${PGDATA:-$REPO_ROOT/pgdata}"
PGPORT="${PGPORT:-55432}"
PGUSER="${PGUSER:-discovery}"
PGPASSWORD_DEV="${PGPASSWORD_DEV:-devpassword}"
DB_NAME="${DB_NAME:-discord_discovery}"
DB_NAME_TEST="${DB_NAME_TEST:-discord_discovery_test}"
# Migration tests drop and recreate the schema, so they need a database of
# their own rather than sharing one with the model tests.
DB_NAME_MIGRATIONS="${DB_NAME_MIGRATIONS:-discord_discovery_migrations}"
SOCKET_DIR="${SOCKET_DIR:-/tmp}"

# Locate the PostgreSQL binaries; they are not on PATH on Debian/Ubuntu.
if ! command -v initdb >/dev/null 2>&1; then
  PG_BIN="$(ls -d /usr/lib/postgresql/*/bin 2>/dev/null | sort -V | tail -1 || true)"
  if [[ -z "$PG_BIN" ]]; then
    echo "error: PostgreSQL binaries not found. Install the postgresql package." >&2
    exit 1
  fi
  export PATH="$PG_BIN:$PATH"
fi

pg() { psql -h "$SOCKET_DIR" -p "$PGPORT" -U "$PGUSER" "$@"; }

case "${1:-}" in
  init)
    if [[ -d "$PGDATA" ]]; then
      echo "Cluster already exists at $PGDATA. Use 'destroy' first to recreate."
      exit 1
    fi
    initdb -D "$PGDATA" -U "$PGUSER" \
      --auth-local=trust --auth-host=scram-sha-256 -E UTF8 --locale=C
    pg_ctl -D "$PGDATA" -l "$PGDATA/server.log" \
      -o "-p $PGPORT -c listen_addresses=localhost -c unix_socket_directories=$SOCKET_DIR" \
      start
    pg -d postgres -c "ALTER ROLE $PGUSER WITH PASSWORD '$PGPASSWORD_DEV';"
    createdb -h "$SOCKET_DIR" -p "$PGPORT" -U "$PGUSER" "$DB_NAME"
    createdb -h "$SOCKET_DIR" -p "$PGPORT" -U "$PGUSER" "$DB_NAME_TEST"
    createdb -h "$SOCKET_DIR" -p "$PGPORT" -U "$PGUSER" "$DB_NAME_MIGRATIONS"
    echo
    echo "Ready. Add to your .env:"
    echo "  DATABASE_URL=postgresql+asyncpg://$PGUSER:$PGPASSWORD_DEV@localhost:$PGPORT/$DB_NAME"
    ;;

  start)
    pg_ctl -D "$PGDATA" -l "$PGDATA/server.log" \
      -o "-p $PGPORT -c listen_addresses=localhost -c unix_socket_directories=$SOCKET_DIR" \
      start
    ;;

  stop)
    pg_ctl -D "$PGDATA" -m fast stop
    ;;

  status)
    pg_ctl -D "$PGDATA" status
    ;;

  psql)
    pg -d "$DB_NAME"
    ;;

  destroy)
    read -rp "Delete the cluster at $PGDATA and ALL its data? [y/N] " reply
    if [[ "$reply" == "y" || "$reply" == "Y" ]]; then
      pg_ctl -D "$PGDATA" -m immediate stop 2>/dev/null || true
      rm -rf "$PGDATA"
      echo "Removed $PGDATA"
    else
      echo "Cancelled."
    fi
    ;;

  *)
    sed -n '3,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
