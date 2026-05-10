import argparse
import datetime
import logging
from urllib.parse import urlparse

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    create_engine,
    text,
)
from sqlalchemy.sql import func
from tenacity import after_log, before_log, retry, stop_after_attempt, wait_fixed

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def _detect_dialect(uri: str) -> str:
    if uri.startswith("mysql"):
        return "mysql"
    if uri.startswith(("postgresql", "postgres")):
        return "postgres"
    if uri.startswith("mssql"):
        return "mssql"
    if uri.startswith("oracle"):
        return "oracle"
    return "unknown"


def _try_exec(engine, sql: str) -> None:
    """Execute a DDL statement, silently ignoring errors (object may not exist yet)."""
    try:
        with engine.begin() as conn:
            conn.execute(text(sql))
    except Exception as exc:
        logger.debug("DDL skipped (%s): %s", type(exc).__name__, exc)


def _seed_schema_objects(engine, dialect: str) -> None:
    """Create a view and a scalar function used by schema introspection tests.

    Both objects are dropped-then-recreated so the function is idempotent.
    The view (active_claims) joins claims → patients filtered to APPROVED status.
    The function (get_claim_count) returns the number of claims for a patient ID.
    """
    # ── Drop existing objects ──────────────────────────────────────────────────
    if dialect == "mysql":
        _try_exec(engine, "DROP VIEW IF EXISTS active_claims")
        _try_exec(engine, "DROP FUNCTION IF EXISTS get_claim_count")
    elif dialect == "postgres":
        _try_exec(engine, "DROP VIEW IF EXISTS active_claims")
        _try_exec(engine, "DROP FUNCTION IF EXISTS get_claim_count")
    elif dialect == "mssql":
        _try_exec(engine, "DROP VIEW IF EXISTS active_claims")
        _try_exec(
            engine,
            "IF OBJECT_ID(N'dbo.get_claim_count', N'FN') IS NOT NULL"
            " DROP FUNCTION dbo.get_claim_count",
        )
    elif dialect == "oracle":
        # Anonymous PL/SQL blocks need a trailing semicolon after END
        # when executed programmatically.
        _try_exec(
            engine,
            "BEGIN EXECUTE IMMEDIATE 'DROP VIEW active_claims';"
            " EXCEPTION WHEN OTHERS THEN NULL; END;",
        )
        _try_exec(
            engine,
            "BEGIN EXECUTE IMMEDIATE 'DROP FUNCTION get_claim_count';"
            " EXCEPTION WHEN OTHERS THEN NULL; END;",
        )

    # ── Create view (same SQL works on all four dialects) ─────────────────────
    _try_exec(
        engine,
        "CREATE VIEW active_claims AS"
        " SELECT c.id, c.claim_id, c.patient_id, c.amount, c.status,"
        "        p.first_name, p.last_name"
        " FROM claims c"
        " JOIN patients p ON c.patient_id = p.id"
        " WHERE c.status = 'APPROVED'",
    )

    # ── Create scalar function (per-dialect) ───────────────────────────────────
    if dialect == "mysql":
        # Single-expression body — no BEGIN/END, no DELIMITER needed
        _try_exec(
            engine,
            "CREATE FUNCTION get_claim_count(p_id INT) RETURNS INT READS SQL DATA"
            " RETURN (SELECT COUNT(*) FROM claims WHERE patient_id = p_id)",
        )
    elif dialect == "postgres":
        _try_exec(
            engine,
            "CREATE OR REPLACE FUNCTION get_claim_count(p_id INT) RETURNS BIGINT"
            " LANGUAGE SQL AS"
            " $$SELECT COUNT(*) FROM claims WHERE patient_id = p_id$$",
        )
    elif dialect == "mssql":
        _try_exec(
            engine,
            "CREATE FUNCTION dbo.get_claim_count(@p_id INT) RETURNS INT AS"
            " BEGIN RETURN (SELECT COUNT(*) FROM claims WHERE patient_id = @p_id) END",
        )
    elif dialect == "oracle":
        # PL/SQL body — oracledb executes it as a single DDL statement
        _try_exec(
            engine,
            "CREATE OR REPLACE FUNCTION get_claim_count(p_id IN NUMBER) RETURN NUMBER AS"
            "  v_count NUMBER;"
            " BEGIN"
            "  SELECT COUNT(*) INTO v_count FROM claims WHERE patient_id = p_id;"
            "  RETURN v_count;"
            " END",
        )


@retry(
    stop=stop_after_attempt(150),
    wait=wait_fixed(2),
    before=before_log(logger, logging.INFO),
    after=after_log(logger, logging.WARN),
    reraise=True,
)
def create_database_if_not_exists(uri: str) -> str:
    parsed = urlparse(uri)
    db_name = parsed.path.lstrip("/")

    if parsed.scheme.startswith("postgresql"):
        base_uri = uri.replace(f"/{db_name}", "/postgres")
        db_exists_query = f"SELECT 1 FROM pg_database WHERE datname='{db_name}'"
    elif parsed.scheme.startswith("mysql"):
        base_uri = uri.replace(f"/{db_name}", "/")
        db_exists_query = f"SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA WHERE SCHEMA_NAME = '{db_name}'"
    elif parsed.scheme.startswith("mssql"):
        base_uri = uri.replace(f"/{db_name}", "/master")
        db_exists_query = f"SELECT name FROM sys.databases WHERE name = '{db_name}'"
    elif parsed.scheme.startswith("oracle"):
        logger.info("Oracle automatically provisions the target schema via APP_USER. Bypassing manual creation.")
        return uri
    else:
        logger.warning("Unsupported scheme %s for automatic db creation.", parsed.scheme)
        return uri

    engine = create_engine(base_uri, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            exists = conn.execute(text(db_exists_query)).scalar()
            if not exists:
                logger.info("Database %s does not exist. Creating...", db_name)
                conn.execute(text(f"CREATE DATABASE {db_name}"))
            else:
                logger.info("Database %s already exists.", db_name)
    except Exception as e:
        logger.error("Error creating database: %s", e)
        raise
    finally:
        engine.dispose()

    return uri


@retry(
    stop=stop_after_attempt(150),
    wait=wait_fixed(2),
    before=before_log(logger, logging.INFO),
    after=after_log(logger, logging.WARN),
    reraise=True,
)
def seed_database(uri: str) -> None:
    logger.info("Seeding database at %s", uri)
    engine = create_engine(uri)
    metadata = MetaData()

    patients = Table(
        "patients",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("first_name", String(100)),
        Column("last_name", String(100)),
        Column("ssn", String(20)),
        Column("dob", Date),
        Column("email", String(255)),
        Column("phone", String(30)),
        Column("address", String(255)),
        Column("city", String(100)),
        Column("state", String(2)),
        Column("zip", String(10)),
        Column("member_id", String(30)),
        Column("created_at", DateTime, server_default=func.now()),
    )

    claims = Table(
        "claims",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("patient_id", Integer, ForeignKey("patients.id")),
        Column("claim_id", String(30)),
        Column("npi", String(20)),
        Column("amount", Numeric(10, 2)),
        Column("status", String(20)),
        Column("service_date", Date),
        Column("notes", Text),
    )

    free_text_notes = Table(
        "free_text_notes",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("patient_id", Integer, ForeignKey("patients.id")),
        Column("note", Text),
    )

    # Drop in child→parent order to satisfy FK constraints (Oracle raises ORA-02449
    # if you try to drop a parent while referencing FKs still exist).
    logger.info("Recreating tables...")
    try:
        with engine.begin() as conn:
            for table_name in ["free_text_notes", "claims", "patients"]:
                try:
                    conn.execute(text(f"DROP TABLE {table_name}"))
                except Exception:
                    pass  # table didn't exist — that's fine
        metadata.create_all(engine)
    except Exception as e:
        logger.error("Error recreating tables: %s", e)
        raise

    # ── Insert seed data ───────────────────────────────────────────────────────
    patient_data = [
        {"id": 1, "first_name": "Alice", "last_name": "Johnson", "ssn": "123-45-6789", "dob": datetime.date(1985, 3, 12), "email": "alice.johnson@example.com", "phone": "(555) 867-5309", "address": "123 Maple St", "city": "Springfield", "state": "IL", "zip": "62701", "member_id": "MEM-100001"},
        {"id": 2, "first_name": "Bob", "last_name": "Martinez", "ssn": "234-56-7890", "dob": datetime.date(1972, 7, 4), "email": "bob.martinez@example.com", "phone": "555.234.5678", "address": "456 Oak Ave", "city": "Shelbyville", "state": "IL", "zip": "62565", "member_id": "MEM-100002"},
        {"id": 3, "first_name": "Carol", "last_name": "Lee", "ssn": "345-67-8901", "dob": datetime.date(1990, 11, 22), "email": "carol.lee@example.com", "phone": "(312) 555-0192", "address": "789 Pine Rd", "city": "Chicago", "state": "IL", "zip": "60601", "member_id": "MEM-100003"},
        {"id": 4, "first_name": "David", "last_name": "Kim", "ssn": "456-78-9012", "dob": datetime.date(1965, 1, 30), "email": "david.kim@example.com", "phone": "+1-800-555-1234", "address": "101 Elm St", "city": "Peoria", "state": "IL", "zip": "61602", "member_id": "MEM-100004"},
        {"id": 5, "first_name": "Eve", "last_name": "Nguyen", "ssn": "567-89-0123", "dob": datetime.date(2000, 8, 15), "email": "eve.nguyen@example.com", "phone": "773-555-9876", "address": "202 Birch Blvd", "city": "Rockford", "state": "IL", "zip": "61101", "member_id": "MEM-100005"},
    ]

    claims_data = [
        {"id": 1, "patient_id": 1, "claim_id": "CLM-2024-001", "npi": "1234567890", "amount": 250.00, "status": "APPROVED", "service_date": datetime.date(2024, 1, 15), "notes": "Routine checkup"},
        {"id": 2, "patient_id": 2, "claim_id": "CLM-2024-002", "npi": "0987654321", "amount": 1200.50, "status": "PENDING", "service_date": datetime.date(2024, 2, 20), "notes": "MRI scan - lower back"},
        {"id": 3, "patient_id": 3, "claim_id": "CLM-2024-003", "npi": "1122334455", "amount": 75.00, "status": "APPROVED", "service_date": datetime.date(2024, 3, 5), "notes": "Lab work"},
        {"id": 4, "patient_id": 4, "claim_id": "CLM-2024-004", "npi": "5544332211", "amount": 3400.00, "status": "DENIED", "service_date": datetime.date(2024, 4, 10), "notes": "Surgery - knee"},
        {"id": 5, "patient_id": 5, "claim_id": "CLM-2024-005", "npi": "9988776655", "amount": 150.00, "status": "APPROVED", "service_date": datetime.date(2024, 5, 18), "notes": "Annual physical"},
    ]

    notes_data = [
        {"id": 1, "patient_id": 1, "note": "Patient Alice called on 03/12/1985. Her SSN is 123-45-6789. Contact: alice.johnson@example.com"},
        {"id": 2, "patient_id": 2, "note": "Follow up with bob.martinez@example.com or call 555.234.5678. DOB: 07/04/1972."},
        {"id": 3, "patient_id": 3, "note": "Billing note: card ending 4111 1111 1111 1111 on file. Member since 11/22/1990."},
        {"id": 4, "patient_id": 4, "note": "Patient social: 456-78-9012. Claim submitted under NPI 5544332211."},
        {"id": 5, "patient_id": 5, "note": "Emergency contact reachable at +1-800-555-1234. Secondary email: eve.nguyen@example.com"},
    ]

    try:
        with engine.begin() as conn:
            conn.execute(patients.insert(), patient_data)
            conn.execute(claims.insert(), claims_data)
            conn.execute(free_text_notes.insert(), notes_data)
        logger.info("Data inserted successfully.")
    except Exception as e:
        logger.error("Error inserting data: %s", e)
        raise

    # ── Create view and function for schema introspection tests ───────────────
    logger.info("Creating schema objects (view + function)...")
    _seed_schema_objects(engine, _detect_dialect(uri))

    logger.info("Database %s seeded successfully!", uri)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--uri", required=True, help="Database URI to seed")
    args = parser.parse_args()
    create_database_if_not_exists(args.uri)
    seed_database(args.uri)
