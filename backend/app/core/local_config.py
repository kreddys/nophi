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
from typing import Any, Literal

import yaml  # type: ignore[import-untyped]
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlmodel import Session, select

from app.models import RedactionRule, TargetDatabase


class ConfigError(ValueError):
    """Raised when nophi.yaml is malformed or invalid."""


_SUPPORTED_DB_TYPES = ("mysql", "postgresql", "postgres", "mssql", "oracle", "sqlite")


class _DatabaseEntry(BaseModel):
    name: str = Field(min_length=1)
    db_type: Literal["mysql", "postgresql", "postgres", "mssql", "oracle", "sqlite"]
    auth_type: Literal["stored", "windows_integrated"] = "stored"
    host: str = ""
    port: int | None = None
    database: str | None = None
    database_name: str | None = None  # accept both keys
    username: str | None = None
    password: str | None = None
    description: str | None = None

    @field_validator("port")
    @classmethod
    def _validate_port(cls, v: int | None) -> int | None:
        if v is not None and not (0 <= v <= 65535):
            raise ValueError(f"port must be 0-65535, got {v}")
        return v


class _RuleEntry(BaseModel):
    database: str = Field(min_length=1)
    table: str = Field(min_length=1)
    column: str = Field(min_length=1)
    phi_type: str = "PHI"


class _LocalConfig(BaseModel):
    databases: list[_DatabaseEntry] = []
    redaction_rules: list[_RuleEntry] = []

    @model_validator(mode="after")
    def _no_duplicate_database_names(self) -> _LocalConfig:
        seen: set[str] = set()
        duplicates: list[str] = []
        for db in self.databases:
            if db.name in seen:
                duplicates.append(db.name)
            seen.add(db.name)
        if duplicates:
            unique_dups = sorted(set(duplicates))
            raise ValueError(
                f"duplicate database name(s): {', '.join(repr(n) for n in unique_dups)}"
            )
        return self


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


class _InterpolationContext:
    """Tracks env-var names referenced in nophi.yaml that aren't set.

    Collected across the whole config so the user gets one clean error
    listing all missing variables instead of failing on the first one.
    """

    def __init__(self) -> None:
        self.missing: set[str] = set()

    def replace(self, match: re.Match[str]) -> str:
        var = match.group(1)
        val = os.environ.get(var)
        if val is None:
            self.missing.add(var)
            return match.group(0)  # leave placeholder; we'll error after collection
        return val


def _interpolate(value: Any, ctx: _InterpolationContext) -> Any:
    """Replace ${VAR} placeholders, tracking missing vars in ctx."""
    if not isinstance(value, str):
        return value
    return _ENV_VAR_RE.sub(ctx.replace, value)


def _interpolate_dict(d: dict[str, Any], ctx: _InterpolationContext) -> dict[str, Any]:
    return {k: _interpolate(v, ctx) for k, v in d.items()}


def seed_from_config(config_path: Path, session: Session) -> None:
    """Upsert databases and redaction rules from nophi.yaml into the governance DB.

    Entries that exist in the DB but are absent from the YAML are deactivated
    (is_active = False) rather than deleted, so historical references and
    audit-log lookups by id still resolve. Re-adding the entry to the YAML
    reactivates it on the next startup.
    """
    from app.core.crypto import encrypt_password

    text = config_path.read_text()
    try:
        raw: dict[str, Any] = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(
            f"Failed to parse {config_path}: {exc}"
        ) from exc

    # Interpolate ${ENV_VAR} BEFORE validation. We collect every missing
    # env-var reference into a single error so the user sees all of them
    # at once instead of having to fix-and-retry one at a time.
    ctx = _InterpolationContext()
    interpolated: dict[str, Any] = {
        "databases": [_interpolate_dict(d, ctx) for d in raw.get("databases", [])],
        "redaction_rules": [_interpolate_dict(r, ctx) for r in raw.get("redaction_rules", [])],
    }
    if ctx.missing:
        names = ", ".join(sorted(ctx.missing))
        raise ConfigError(
            f"{config_path.name} references undefined environment variable(s): {names}. "
            "Export them before starting NOPHI, or remove the ${...} placeholder."
        )

    try:
        config = _LocalConfig.model_validate(interpolated)
    except ValidationError as exc:
        # Build a human-friendly error pointing at the offending entry
        lines = [f"Invalid {config_path.name}:"]
        for err in exc.errors():
            loc = ".".join(str(p) for p in err["loc"])
            lines.append(f"  {loc}: {err['msg']}")
        raise ConfigError("\n".join(lines)) from exc

    # ── Databases ─────────────────────────────────────────────────────────────
    db_name_to_id: dict[str, Any] = {}
    yaml_db_names: set[str] = set()

    for entry_model in config.databases:
        entry = entry_model.model_dump()
        name = entry["name"]
        yaml_db_names.add(name)
        db_type = entry["db_type"]
        auth_type = entry["auth_type"]
        host = entry["host"]
        port = entry["port"] if entry["port"] is not None else _DEFAULT_PORTS.get(db_type, 0)
        database_name = entry.get("database") or entry.get("database_name") or ""
        username = entry.get("username")
        description = entry.get("description")

        plaintext_password = entry.get("password")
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
            existing.is_active = True  # reactivate if previously deactivated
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

    # Deactivate any database not present in the YAML
    stale_dbs = session.exec(
        select(TargetDatabase).where(TargetDatabase.is_active == True)  # noqa: E712
    ).all()
    for db_row in stale_dbs:
        if db_row.name not in yaml_db_names:
            db_row.is_active = False
            session.add(db_row)

    session.commit()

    # ── Redaction rules ────────────────────────────────────────────────────────
    yaml_rule_keys: set[tuple[Any, str, str]] = set()

    for rule_model in config.redaction_rules:
        db_name = rule_model.database
        table = rule_model.table
        column = rule_model.column
        phi_type = rule_model.phi_type

        db_id = db_name_to_id.get(db_name)
        if db_id is None:
            found = session.exec(
                select(TargetDatabase).where(TargetDatabase.name == db_name)
            ).first()
            if not found:
                continue
            db_id = found.id

        yaml_rule_keys.add((db_id, table, column))

        existing_rule = session.exec(
            select(RedactionRule).where(
                RedactionRule.database_id == db_id,
                RedactionRule.table_name == table,
                RedactionRule.column_name == column,
            )
        ).first()

        if existing_rule:
            existing_rule.phi_type = phi_type
            existing_rule.is_active = True
            session.add(existing_rule)
        else:
            session.add(RedactionRule(
                database_id=db_id,
                table_name=table,
                column_name=column,
                phi_type=phi_type,
                is_active=True,
            ))

    # Deactivate any rule not present in the YAML (only for databases that ARE
    # in the YAML — leave rules belonging to deactivated databases untouched).
    yaml_db_ids = set(db_name_to_id.values())
    for rule in session.exec(
        select(RedactionRule).where(RedactionRule.is_active == True)  # noqa: E712
    ).all():
        if rule.database_id in yaml_db_ids:
            key = (rule.database_id, rule.table_name, rule.column_name)
            if key not in yaml_rule_keys:
                rule.is_active = False
                session.add(rule)

    session.commit()
