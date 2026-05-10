#!/usr/bin/env python3
"""NOPHI CLI — cross-platform helper for the NOPHI Agent Skill.

Usage:
    python nophi.py check
    python nophi.py list
    python nophi.py query <database-id> <sql>

Environment:
    NOPHI_URL   Base URL of the NOPHI server (default: http://localhost:8000)
"""

import json
import os
import sys
import urllib.error
import urllib.request

BASE_URL = os.environ.get("NOPHI_URL", "http://localhost:8000").rstrip("/")


def _get(path: str) -> object:
    url = BASE_URL + path
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")
        print(f"HTTP {exc.code}: {body}", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as exc:
        print(f"Connection error: {exc.reason}", file=sys.stderr)
        sys.exit(1)


def _post(path: str, payload: object) -> object:
    url = BASE_URL + path
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")
        print(f"HTTP {exc.code}: {body}", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as exc:
        print(f"Connection error: {exc.reason}", file=sys.stderr)
        sys.exit(1)


def cmd_check() -> None:
    try:
        result = _get("/api/v1/utils/health-check/")
        print(f"NOPHI is running at {BASE_URL}")
        print(json.dumps(result, indent=2))
    except SystemExit:
        print(f"NOPHI is NOT reachable at {BASE_URL}", file=sys.stderr)
        sys.exit(1)


def cmd_list() -> None:
    response = _get("/api/v1/databases/")
    # API returns {"data": [...], "count": N}
    databases = response.get("data", response) if isinstance(response, dict) else response
    if not databases:
        print("No databases configured.")
        return
    print(json.dumps(databases, indent=2))


def cmd_query(db_id: str, sql: str) -> None:
    result = _post("/api/v1/query/", {"database_id": db_id, "sql": sql})

    columns = result.get("columns", [])
    rows = result.get("rows", [])
    row_count = result.get("row_count", 0)
    redacted_count = result.get("redacted_count", 0)
    redacted_by = result.get("redacted_by", {})

    if not columns:
        print("(no columns returned)")
        return

    # Compute column widths
    widths = [len(str(c)) for c in columns]
    for row in rows:
        vals = [row.get(c, "") if isinstance(row, dict) else row[i] for i, c in enumerate(columns)]
        for i, v in enumerate(vals):
            widths[i] = max(widths[i], len(str(v) if v is not None else "NULL"))

    def fmt_row(values: list) -> str:
        return " | ".join(str(v if v is not None else "NULL").ljust(widths[i]) for i, v in enumerate(values))

    header = fmt_row(columns)
    separator = "-+-".join("-" * w for w in widths)

    print(header)
    print(separator)
    for row in rows:
        if isinstance(row, dict):
            vals = [row.get(c, "") for c in columns]
        else:
            vals = list(row)
        print(fmt_row(vals))

    print()
    print(f"Rows: {row_count}  |  Redacted cells: {redacted_count}", end="")
    if redacted_count:
        parts = []
        if redacted_by.get("l1_rules"):
            parts.append(f"L1={redacted_by['l1_rules']}")
        if redacted_by.get("l2_regex"):
            parts.append(f"L2={redacted_by['l2_regex']}")
        if redacted_by.get("l3_model"):
            parts.append(f"L3={redacted_by['l3_model']}")
        if parts:
            print(f" ({', '.join(parts)})", end="")
    print()


def main() -> None:
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(0)

    cmd = args[0]

    if cmd == "check":
        cmd_check()
    elif cmd == "list":
        cmd_list()
    elif cmd == "query":
        if len(args) < 3:
            print("Usage: python nophi.py query <database-id> <sql>", file=sys.stderr)
            sys.exit(1)
        cmd_query(args[1], args[2])
    else:
        print(f"Unknown command: {cmd}", file=sys.stderr)
        print("Commands: check, list, query", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
