"""Bootstrap NOPHI from a nophi.yaml config file (local mode).

Reads nophi.yaml, performs ${ENV_VAR} interpolation, and upserts
TargetDatabase and RedactionRule records into the governance SQLite DB.

Called once at startup when LOCAL_MODE=true.
"""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]
from sqlmodel import Session, select

from app.models import RedactionRule, TargetDatabase

_ENV_VAR_RE = re.compile(r"\$\{([^}]+)\}")

_DEFAULT_PORTS: dict[str, int] = {
    "mysql": 3306,
    "postgresql": 5432,
    "postgres": 5432,
    "mssql": 1433,
    "oracle": 1521,
    "sqlite": 0,
}


def load_or_create_encryption_key(key_file: Path) -> str:
    """Return the Fernet key stored in key_file, creating it if absent."""
    from cryptography.fernet import Fernet

    if key_file.exists():
        return key_file.read_text().strip()

    key = Fernet.generate_key().decode()
    key_file.write_text(key)
    key_file.chmod(stat.S_IRUSR | stat.S_IWUSR)  # 0o600 — owner only
    return key


def _interpolate(value: Any) -> Any:
    """Replace ${VAR} placeholders with environment variable values."""
    if not isinstance(value, str):
        return value
    return _ENV_VAR_RE.sub(
        lambda m: os.environ.get(m.group(1), m.group(0)), value
    )


def _interpolate_dict(d: dict[str, Any]) -> dict[str, Any]:
    return {k: _interpolate(v) for k, v in d.items()}


def seed_from_config(config_path: Path, session: Session) -> None:
    """Upsert databases and redaction rules from nophi.yaml into the governance DB."""
    from app.core.crypto import encrypt_password

    text = config_path.read_text()
    data: dict[str, Any] = yaml.safe_load(text) or {}

    # ── Databases ─────────────────────────────────────────────────────────────
    db_name_to_id: dict[str, Any] = {}

    for entry in data.get("databases", []):
        entry = _interpolate_dict(entry)
        name: str = entry["name"]
        db_type: str = entry["db_type"]
        auth_type: str = entry.get("auth_type", "stored")
        host: str = entry.get("host", "")
        port: int = int(entry.get("port", _DEFAULT_PORTS.get(db_type, 0)))
        database_name: str = entry.get("database", entry.get("database_name", ""))
        username: str | None = entry.get("username")
        description: str | None = entry.get("description")

        plaintext_password: str | None = entry.get("password")
        encrypted_password: str | None = (
            encrypt_password(plaintext_password)
            if auth_type == "stored" and plaintext_password
            else None
        )

        existing = session.exec(
            select(TargetDatabase).where(TargetDatabase.name == name)
        ).first()

        if existing:
            existing.db_type = db_type
            existing.auth_type = auth_type
            existing.host = host
            existing.port = port
            existing.database_name = database_name
            existing.username = username
            existing.description = description
            if encrypted_password:
                existing.password = encrypted_password
            session.add(existing)
            session.flush()
            db_name_to_id[name] = existing.id
        else:
            db = TargetDatabase(
                name=name,
                auth_type=auth_type,
                db_type=db_type,
                host=host,
                port=port,
                database_name=database_name,
                username=username,
                password=encrypted_password,
                description=description,
                is_active=True,
            )
            session.add(db)
            session.flush()
            db_name_to_id[name] = db.id

    session.commit()

    # ── Redaction rules ────────────────────────────────────────────────────────
    for rule_entry in data.get("redaction_rules", []):
        rule_entry = _interpolate_dict(rule_entry)
        db_name = rule_entry["database"]
        table = rule_entry["table"]
        column = rule_entry["column"]
        phi_type = rule_entry.get("phi_type", "PHI")

        db_id = db_name_to_id.get(db_name)
        if db_id is None:
            found = session.exec(
                select(TargetDatabase).where(TargetDatabase.name == db_name)
            ).first()
            if not found:
                continue
            db_id = found.id

        existing_rule = session.exec(
            select(RedactionRule).where(
                RedactionRule.database_id == db_id,
                RedactionRule.table_name == table,
                RedactionRule.column_name == column,
            )
        ).first()

        if not existing_rule:
            session.add(RedactionRule(
                database_id=db_id,
                table_name=table,
                column_name=column,
                phi_type=phi_type,
                is_active=True,
            ))

    session.commit()
