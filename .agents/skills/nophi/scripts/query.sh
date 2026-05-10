#!/usr/bin/env bash
# Execute a SELECT query through NOPHI's redaction pipeline.
#
# Usage: bash query.sh <database-id> <sql>
#
# Example:
#   bash query.sh "a1b2c3d4-e5f6-7890-abcd-ef1234567890" \
#       "SELECT patient_id, diagnosis_code FROM encounters LIMIT 10"
#
# Environment:
#   NOPHI_URL  Override server URL (default: http://localhost:8000)

set -e

DATABASE_ID="${1:-}"
SQL="${2:-}"
NOPHI_URL="${NOPHI_URL:-http://localhost:8000}"

if [ -z "$DATABASE_ID" ] || [ -z "$SQL" ]; then
    echo "Usage: bash query.sh <database-id> <sql>" >&2
    echo "" >&2
    echo "Get database IDs with: bash list-databases.sh" >&2
    exit 1
fi

# Build the JSON payload — use python3 to safely encode the SQL string
payload=$(python3 -c "
import json, sys
print(json.dumps({'database_id': sys.argv[1], 'sql': sys.argv[2]}))
" "$DATABASE_ID" "$SQL")

response=$(curl -sL --connect-timeout 10 \
    -X POST "$NOPHI_URL/api/v1/query/" \
    -H "Content-Type: application/json" \
    -d "$payload" 2>/dev/null)

if [ -z "$response" ]; then
    echo "ERROR: No response from NOPHI at $NOPHI_URL" >&2
    echo "Is the server running? Try: bash check.sh" >&2
    exit 1
fi

# Pretty-print the response and highlight any redaction summary
python3 -c "
import json, sys

try:
    data = json.loads(sys.stdin.read())
except json.JSONDecodeError as e:
    print(f'ERROR: Invalid JSON response: {e}', file=sys.stderr)
    sys.exit(1)

# Surface API errors clearly
if 'detail' in data:
    print(f'ERROR: {data[\"detail\"]}', file=sys.stderr)
    sys.exit(1)

columns = data.get('columns', [])
rows = data.get('rows', [])
row_count = data.get('row_count', len(rows))
redacted_count = data.get('redacted_count', 0)
redacted_by = data.get('redacted_by', {})

# Rows are dicts keyed by column name
def row_values(row):
    if isinstance(row, dict):
        return [row.get(c, '') for c in columns]
    return list(row)

# Compute column widths
col_widths = [len(str(c)) for c in columns]
for row in rows:
    for i, v in enumerate(row_values(row)):
        col_widths[i] = max(col_widths[i], len(str(v)))

def fmt_row(values):
    return ' | '.join(str(v).ljust(col_widths[i]) for i, v in enumerate(values))

if columns:
    print(fmt_row(columns))
    print('-' * (sum(col_widths) + 3 * (len(columns) - 1)))

for row in rows:
    print(fmt_row(row_values(row)))

print()
print(f'Rows: {row_count}', end='')
if redacted_count:
    l1 = redacted_by.get('l1_rules', 0)
    l2 = redacted_by.get('l2_regex', 0)
    l3 = redacted_by.get('l3_model', 0)
    print(f'  |  [REDACTED] cells: {redacted_count}  (rules={l1}, regex={l2}, ml={l3})')
else:
    print('  |  No PHI detected')
" <<< "$response"
