#!/usr/bin/env bash
# List all databases registered in NOPHI.
# Output: JSON array with id, name, db_type, description, is_active.
NOPHI_URL="${NOPHI_URL:-http://localhost:8000}"

response=$(curl -sL --connect-timeout 5 "$NOPHI_URL/api/v1/databases/" 2>/dev/null)

if [ -z "$response" ]; then
    echo "ERROR: No response from NOPHI at $NOPHI_URL" >&2
    echo "Is the server running? Try: bash scripts/check.sh" >&2
    exit 1
fi

# Pretty-print and show only the fields useful for selecting a database
echo "$response" | python3 -c "
import json, sys
data = json.load(sys.stdin)
databases = data.get('data', data) if isinstance(data, dict) else data
if not databases:
    print('No databases registered. Add them to nophi.yaml and restart NOPHI.')
    sys.exit(0)
for db in databases:
    print(f\"ID:          {db['id']}\")
    print(f\"Name:        {db['name']}\")
    print(f\"Type:        {db['db_type']}\")
    print(f\"Description: {db.get('description') or '(none)'}\")
    print(f\"Active:      {db.get('is_active', True)}\")
    print()
"
