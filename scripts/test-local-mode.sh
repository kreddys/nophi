#!/usr/bin/env bash
# test-local-mode.sh — test LOCAL_MODE with Docker target databases.
#
# Stops all project containers first for isolation, then starts only the four
# target DB containers (MySQL, PostgreSQL, MSSQL, Oracle). The backend and
# pytest run entirely on the host with LOCAL_MODE=true and SQLite as the
# governance DB.
#
# Usage (from the project root):
#   bash scripts/test-local-mode.sh
#
# Pass extra pytest args after --:
#   bash scripts/test-local-mode.sh -- -k test_redaction -v

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$SCRIPT_DIR/.."
BACKEND_DIR="$PROJECT_ROOT/backend"
TEST_DB="$BACKEND_DIR/nophi_test_local.db"
COMPOSE="docker compose -f $PROJECT_ROOT/compose.yml -f $PROJECT_ROOT/compose.override.yml"

# ── Postgres credentials from .env (same file Docker reads) ──────────────────
if [ -f "$PROJECT_ROOT/.env" ]; then
    # shellcheck disable=SC1090
    source <(grep -E '^(POSTGRES_PASSWORD|POSTGRES_USER)=' "$PROJECT_ROOT/.env")
fi
POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-VwOGtqaanB48QQ5z1N_xgfT9GTqvsKq9mTiNn5q17L0}"
POSTGRES_USER="${POSTGRES_USER:-postgres}"

# ── Test-run identity (use uv python so cryptography is available) ────────────
TEST_ENCRYPTION_KEY=$(cd "$BACKEND_DIR" && uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
TEST_SECRET_KEY=$(cd "$BACKEND_DIR" && uv run python -c "import secrets; print(secrets.token_urlsafe(32))")
TEST_SUPERUSER_EMAIL="${TEST_SUPERUSER_EMAIL:-test@nophi.dev}"
TEST_SUPERUSER_PASSWORD="${TEST_SUPERUSER_PASSWORD:-TestPassword123!}"

# ── Cleanup on exit ───────────────────────────────────────────────────────────
cleanup() {
    echo ""
    echo "Stopping target DB containers..."
    $COMPOSE stop db mysql sqlserver oracle 2>/dev/null || true
    echo "Removing test governance DB: $TEST_DB"
    rm -f "$TEST_DB"
}
trap cleanup EXIT

# ── Tear down all containers AND volumes for a fully clean environment ─────────
echo "Tearing down all project containers and volumes..."
$COMPOSE down -v --remove-orphans 2>/dev/null || true

# ── Start only the target DB containers ──────────────────────────────────────
# CI environments can set NOPHI_CI_SKIP_ORACLE=true to skip the slow Oracle
# bring-up (~5-7 min); tests for unreachable engines auto-skip.
DB_SERVICES="db mysql sqlserver"
if [ "${NOPHI_CI_SKIP_ORACLE:-false}" != "true" ]; then
    DB_SERVICES="$DB_SERVICES oracle"
fi
echo "Starting target database containers ($DB_SERVICES)..."
$COMPOSE up -d $DB_SERVICES

# ── Wait for each container to become healthy ─────────────────────────────────
# Health status is "healthy" when a healthcheck is defined.
# For services without a healthcheck it falls back to "running" (Status "Up …").
# Note: empty-string Health is not null in jq, so // won't fall through —
# we must test for non-empty explicitly.

get_health() {
    local service="$1"
    $COMPOSE ps --format json "$service" 2>/dev/null \
        | jq -r '(if type == "array" then .[0] else . end)
                 | if (.Health != null and .Health != "") then .Health
                   elif (.Status // "" | test("^Up")) then "running"
                   else ""
                   end' 2>/dev/null || echo ""
}

wait_healthy() {
    local service="$1"
    local max_wait="${2:-120}"
    local elapsed=0
    echo -n "  Waiting for $service"
    while [ "$elapsed" -lt "$max_wait" ]; do
        local status
        status=$(get_health "$service")
        if [ "$status" = "healthy" ] || [ "$status" = "running" ]; then
            echo " ready (${elapsed}s)"
            return 0
        fi
        if [ "$status" = "unhealthy" ]; then
            echo " UNHEALTHY after ${elapsed}s"
            echo "  Logs from $service:"
            $COMPOSE logs --tail=20 "$service" 2>/dev/null || true
            return 0  # non-fatal — pytest will skip this DB
        fi
        echo -n "."
        sleep 5
        elapsed=$((elapsed + 5))
    done
    echo " timed out after ${max_wait}s (integration tests for this DB will be skipped)"
    return 0  # non-fatal
}

echo "Waiting for databases to be ready..."
wait_healthy db          120   # PostgreSQL — fast
wait_healthy mysql       120   # MySQL — fast
wait_healthy sqlserver   120   # MSSQL — moderate
if [ "${NOPHI_CI_SKIP_ORACLE:-false}" != "true" ]; then
    wait_healthy oracle  420   # Oracle — slow (fresh volume init takes 5-7 min)
fi

# ── Seed target databases ─────────────────────────────────────────────────────
cd "$BACKEND_DIR"

seed_db() {
    local label="$1"
    local uri="$2"
    echo "Seeding $label..."
    uv run python scripts/seed_dummy_db.py --uri "$uri" 2>&1 \
        && echo "  $label seeded." \
        || echo "  WARNING: Could not seed $label — integration tests for this DB will be skipped"
}

seed_db "MySQL"      "mysql+pymysql://root:nophi_test@127.0.0.1:3306/intake_db"
seed_db "PostgreSQL" "postgresql+psycopg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@127.0.0.1:5432/intake_db"
seed_db "SQL Server" "mssql+pymssql://sa:Nophi_test_123!@127.0.0.1:1433/intake_db"
if [ "${NOPHI_CI_SKIP_ORACLE:-false}" != "true" ]; then
    seed_db "Oracle" "oracle+oracledb://nophi:nophi_test@127.0.0.1:1521/?service_name=FREEPDB1"
fi

# ── Run the full test suite in LOCAL_MODE ─────────────────────────────────────
echo ""
echo "Running pytest in LOCAL_MODE (SQLite governance DB, Docker target DBs on localhost)..."
echo ""

LOCAL_MODE=true \
LOCAL_DB_PATH="$TEST_DB" \
DB_ENCRYPTION_KEY="$TEST_ENCRYPTION_KEY" \
FIRST_SUPERUSER="$TEST_SUPERUSER_EMAIL" \
FIRST_SUPERUSER_PASSWORD="$TEST_SUPERUSER_PASSWORD" \
SECRET_KEY="$TEST_SECRET_KEY" \
TEST_MYSQL_HOST=127.0.0.1 \
TEST_POSTGRES_HOST=127.0.0.1 \
TEST_MSSQL_HOST=127.0.0.1 \
TEST_ORACLE_HOST=127.0.0.1 \
    uv run coverage run -m pytest tests/ "$@"

uv run coverage report
uv run coverage html --title "local-mode-coverage"

echo ""
echo "Local mode test run complete."
