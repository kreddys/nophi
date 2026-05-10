"""Append-only audit log of every query executed through NOPHI.

One JSON line per query. Stored under ~/.nophi/audit-YYYY-MM-DD.log unless
NOPHI_AUDIT_LOG is set to a custom path. Disable with NOPHI_AUDIT=false.

Security note: only structural metadata is logged — database name, the first
120 characters of the SQL, row counts, redaction counts, and any error text.
**Cell values are never written.** The truncated SQL preserves enough context
to answer "what did I look at?" without retaining PHI in the log.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

_lock = threading.Lock()
_SQL_PREVIEW_CHARS = 120


def _audit_enabled() -> bool:
    return os.environ.get("NOPHI_AUDIT", "true").lower() not in ("false", "0", "no")


def _restrict(path: Path, mode: int) -> None:
    """Best-effort chmod. No-op on Windows (POSIX bits don't apply there)."""
    try:
        path.chmod(mode)
    except OSError:
        pass


def _log_dir() -> Path:
    custom = os.environ.get("NOPHI_AUDIT_LOG")
    if custom:
        path = Path(custom).expanduser()
        if path.suffix:  # treat as a file path
            path.parent.mkdir(parents=True, exist_ok=True)
            _restrict(path.parent, 0o700)
            return path
        path.mkdir(parents=True, exist_ok=True)
        _restrict(path, 0o700)
        return path
    default = Path.home() / ".nophi"
    default.mkdir(parents=True, exist_ok=True)
    _restrict(default, 0o700)
    return default


def _log_path() -> Path:
    base = _log_dir()
    if base.is_file() or (not base.is_dir() and base.suffix):
        return base
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return base / f"audit-{today}.log"


def new_error_id() -> str:
    """Short opaque id linking an HTTP error response to its audit-log entry."""
    return uuid.uuid4().hex[:8]


def log_query(
    *,
    database_id: str,
    database_name: str,
    sql: str,
    row_count: int | None,
    redacted_count: int | None,
    source: str,
    error: str | None = None,
    error_id: str | None = None,
) -> None:
    """Append one entry to today's audit log file.

    `source` is "rest" or "mcp" — distinguishes API path. Failures are
    silent: an audit-log error must never break a query.
    """
    if not _audit_enabled():
        return

    record = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "source": source,
        "database_id": database_id,
        "database_name": database_name,
        "sql_preview": sql[:_SQL_PREVIEW_CHARS],
        "sql_truncated": len(sql) > _SQL_PREVIEW_CHARS,
        "row_count": row_count,
        "redacted_count": redacted_count,
        "error": error,
        "error_id": error_id,
    }

    try:
        line = json.dumps(record, ensure_ascii=False) + "\n"
        log_path = _log_path()
        new_file = not log_path.exists()
        with _lock:
            with log_path.open("a", encoding="utf-8") as f:
                f.write(line)
        if new_file:
            _restrict(log_path, 0o600)
    except OSError:
        # Audit-log write failure must never block a query response.
        pass
