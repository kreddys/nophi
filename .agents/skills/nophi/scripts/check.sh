#!/usr/bin/env bash
# Check if the NOPHI server is running and reachable.
NOPHI_URL="${NOPHI_URL:-http://localhost:8000}"

response=$(curl -s -o /dev/null -w "%{http_code}" --connect-timeout 3 "$NOPHI_URL/api/v1/utils/health-check/" 2>/dev/null)

if [ "$response" = "200" ]; then
    echo "NOPHI is running at $NOPHI_URL"
    exit 0
else
    echo "ERROR: NOPHI is not reachable at $NOPHI_URL (HTTP $response)"
    echo ""
    echo "Start it with:"
    echo "  bash scripts/start-local.sh   # from the NOPHI repo root"
    exit 1
fi
