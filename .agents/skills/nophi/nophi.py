#!/usr/bin/env python3
"""NOPHI CLI — cross-platform helper for the NOPHI Agent Skill.

Usage:
    python nophi.py check
    python nophi.py list                   # table view
    python nophi.py list --json            # raw JSON
    python nophi.py query <db-id> "<sql>"  # SQL on the command line
    python nophi.py query <db-id> --file query.sql
    cat query.sql | python nophi.py query <db-id> -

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
        _get("/api/v1/utils/health-check/")
    except SystemExit:
        print(f"NOPHI is NOT reachable at {BASE_URL}", file=sys.stderr)
        sys.exit(1)
    # Health check passed — pull the version info too (separate call so old
    # servers without /version still report as "running" via the health check).
    info: dict = {"version": "unknown", "mode": "unknown"}
    try:
        ver_resp = _get("/api/v1/utils/version/")
        if isinstance(ver_resp, dict):
            info.update(ver_resp)
    except SystemExit:
        pass
    print(f"NOPHI is running at {BASE_URL}")
    print(f"  version: {info.get('version', 'unknown')}")
    print(f"  mode:    {info.get('mode', 'unknown')}")


def _format_table(rows: list, columns: list[str]) -> str:
    """Render a list of dicts as an aligned ASCII table."""
    widths = [len(c) for c in columns]
    string_rows: list[list[str]] = []
    for row in rows:
        vals = [str(row.get(c, "") if row.get(c) is not None else "") for c in columns]
        for i, v in enumerate(vals):
            widths[i] = max(widths[i], len(v))
        string_rows.append(vals)

    def fmt(values: list[str]) -> str:
        return " | ".join(v.ljust(widths[i]) for i, v in enumerate(values))

    lines = [
        fmt(columns),
        "-+-".join("-" * w for w in widths),
    ]
    lines.extend(fmt(r) for r in string_rows)
    return "\n".join(lines)


def cmd_list(as_json: bool) -> None:
    response = _get("/api/v1/databases/")
    databases = response.get("data", response) if isinstance(response, dict) else response

    if as_json:
        print(json.dumps(databases, indent=2))
        return

    if not databases:
        print("No databases configured.")
        return

    print(_format_table(databases, ["name", "db_type", "is_active", "id"]))
    print()
    print("Use the 'id' column with: python nophi.py query <id> \"<sql>\"")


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

    widths = [len(str(c)) for c in columns]
    for row in rows:
        vals = [row.get(c, "") if isinstance(row, dict) else row[i] for i, c in enumerate(columns)]
        for i, v in enumerate(vals):
            widths[i] = max(widths[i], len(str(v) if v is not None else "NULL"))

    def fmt_row(values: list) -> str:
        return " | ".join(str(v if v is not None else "NULL").ljust(widths[i]) for i, v in enumerate(values))

    print(fmt_row(columns))
    print("-+-".join("-" * w for w in widths))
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


def _resolve_query_args(args: list[str]) -> tuple[str, str]:
    """Parse `query` command args. Returns (database_id, sql).

    Forms:
        query <db-id> "<sql>"          # SQL inline
        query <db-id> --file path.sql  # from file
        query <db-id> -                # from stdin
    """
    if len(args) < 2:
        print("Usage: python nophi.py query <database-id> <sql|--file path|->", file=sys.stderr)
        sys.exit(1)

    db_id = args[0]
    rest = args[1:]

    if rest[0] == "--file":
        if len(rest) < 2:
            print("--file requires a path", file=sys.stderr)
            sys.exit(1)
        try:
            sql = open(rest[1], encoding="utf-8").read()
        except OSError as exc:
            print(f"Cannot read SQL file: {exc}", file=sys.stderr)
            sys.exit(1)
    elif rest[0] == "-":
        sql = sys.stdin.read()
    else:
        sql = rest[0]

    if not sql.strip():
        print("SQL is empty", file=sys.stderr)
        sys.exit(1)
    return db_id, sql


def main() -> None:
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(0)

    cmd = args[0]
    rest = args[1:]

    if cmd == "check":
        cmd_check()
    elif cmd == "list":
        cmd_list(as_json="--json" in rest)
    elif cmd == "query":
        db_id, sql = _resolve_query_args(rest)
        cmd_query(db_id, sql)
    else:
        print(f"Unknown command: {cmd}", file=sys.stderr)
        print("Commands: check, list, query", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
