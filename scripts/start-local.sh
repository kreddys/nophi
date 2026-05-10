#!/usr/bin/env bash
# start-local.sh — Start NOPHI in local mode (no Docker, no UI required).
#
# On first run:
#   - Generates an encryption key and saves it to backend/.nophi-key (chmod 600)
#   - Creates backend/nophi.db (SQLite governance database)
#   - Seeds databases and redaction rules from backend/nophi.yaml
#
# On subsequent runs: nophi.yaml changes are automatically re-applied.
#
# Prerequisites:
#   - uv installed (https://docs.astral.sh/uv/)
#   - backend/nophi.yaml configured (copy from backend/nophi.yaml.example)
#
# Usage:
#   bash scripts/start-local.sh              # default port 8000
#   NOPHI_PORT=9000 bash scripts/start-local.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$SCRIPT_DIR/../backend"
NOPHI_PORT="${NOPHI_PORT:-8000}"
NOPHI_HOST="${NOPHI_HOST:-127.0.0.1}"

cd "$BACKEND_DIR"

# ── Preflight checks ──────────────────────────────────────────────────────────
if ! command -v uv &>/dev/null; then
    echo "ERROR: 'uv' is not installed."
    echo "Install it from: https://docs.astral.sh/uv/"
    exit 1
fi

if [ ! -f "nophi.yaml" ]; then
    echo "No nophi.yaml found in backend/."
    if [ -f "nophi.yaml.example" ]; then
        echo ""
        echo "Get started:"
        echo "  cp backend/nophi.yaml.example backend/nophi.yaml"
        echo "  # Edit backend/nophi.yaml with your database details"
        echo "  bash scripts/start-local.sh"
    fi
    exit 1
fi

# ── Start the server ──────────────────────────────────────────────────────────
echo "Starting NOPHI local mode..."
echo "  MCP endpoint:  http://${NOPHI_HOST}:${NOPHI_PORT}/mcp"
echo "  REST API:      http://${NOPHI_HOST}:${NOPHI_PORT}/api/v1"
echo "  API docs:      http://${NOPHI_HOST}:${NOPHI_PORT}/docs"
echo ""
echo "Point your MCP client at: http://${NOPHI_HOST}:${NOPHI_PORT}/mcp"
echo "Or use the NOPHI Agent Skill — copy .agents/skills/nophi/ to your project."
echo ""
echo "Press Ctrl+C to stop."
echo ""

LOCAL_MODE=true \
    exec uv run uvicorn app.main:app \
        --host "$NOPHI_HOST" \
        --port "$NOPHI_PORT" \
        --reload
