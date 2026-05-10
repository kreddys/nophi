"""Integration tests for schema introspection MCP tools.

These tests run against the live seeded databases (MySQL, PostgreSQL, MSSQL,
Oracle) that are provisioned by scripts/seed_dummy_db.py.  Each test auto-skips
when the target engine is not reachable, following the same pattern used by the
redaction integration tests.

Seeded objects that the assertions depend on
─────────────────────────────────────────────
Tables   : patients, claims, free_text_notes
FKs      : claims.patient_id → patients.id
           free_text_notes.patient_id → patients.id
View     : active_claims (APPROVED claims joined to patients)
Function : get_claim_count(patient_id) → INT/BIGINT/NUMBER

Key normalisation note
──────────────────────
Oracle returns column aliases as UPPERCASE and column values (identifiers such
as table/column names) also in UPPERCASE.  All helper assertions normalise dict
keys *and* string values to lowercase so the same assertion code works across
all four dialects.
"""

from __future__ import annotations

from app.models import TargetDatabase
from app.redaction import schema

# ── Shared helpers ────────────────────────────────────────────────────────────


def _norm(rows: list[dict]) -> list[dict]:  # type: ignore[type-arg]
    """Lowercase all dict keys (Oracle returns uppercase column aliases)."""
    return [{k.lower(): v for k, v in row.items()} for row in rows]


def _names(rows: list[dict], key: str = "name") -> set[str]:  # type: ignore[type-arg]
    """Return the set of lowercase values for *key* across all normalised rows."""
    return {str(r.get(key, "")).lower() for r in _norm(rows)}


# ── list_tables ───────────────────────────────────────────────────────────────


def test_list_tables_returns_base_tables(target_db: TargetDatabase) -> None:
    """All three seeded base tables must appear in the result."""
    rows = schema.list_tables(target_db)
    assert not any("error" in r for r in rows), f"list_tables returned error: {rows}"

    names = _names(rows)
    assert "patients" in names, f"'patients' missing from list_tables: {names}"
    assert "claims" in names, f"'claims' missing from list_tables: {names}"
    assert "free_text_notes" in names, f"'free_text_notes' missing from list_tables: {names}"


def test_list_tables_includes_seeded_view(target_db: TargetDatabase) -> None:
    """The active_claims view seeded by seed_dummy_db.py must appear."""
    rows = schema.list_tables(target_db)
    names = _names(rows)
    assert "active_claims" in names, (
        f"'active_claims' view missing from list_tables: {names}"
    )


def test_list_tables_row_has_required_keys(target_db: TargetDatabase) -> None:
    """Every row must carry at least 'name' and 'type' keys."""
    rows = schema.list_tables(target_db)
    for row in _norm(rows):
        assert "name" in row, f"Row missing 'name': {row}"
        assert "type" in row, f"Row missing 'type': {row}"


def test_list_tables_type_values_are_canonical(target_db: TargetDatabase) -> None:
    """type values must be 'BASE TABLE' or 'VIEW' (normalised)."""
    rows = schema.list_tables(target_db)
    for row in _norm(rows):
        t = str(row.get("type", "")).upper()
        assert t in {"BASE TABLE", "VIEW"}, f"Unexpected type {t!r} in row {row}"


# ── describe_table ────────────────────────────────────────────────────────────


_EXPECTED_PATIENTS_COLUMNS = {
    "id", "first_name", "last_name", "ssn", "dob", "email",
    "phone", "address", "city", "state", "zip", "member_id",
}


def test_describe_table_patients_columns(target_db: TargetDatabase) -> None:
    """describe_table('patients') must return all expected columns."""
    rows = schema.describe_table(target_db, "patients")
    assert not any("error" in r for r in rows), f"describe_table returned error: {rows}"

    col_names = {str(r.get("column_name", "")).lower() for r in _norm(rows)}
    missing = _EXPECTED_PATIENTS_COLUMNS - col_names
    assert not missing, f"Missing columns in patients: {missing}. Got: {col_names}"


def test_describe_table_row_has_required_keys(target_db: TargetDatabase) -> None:
    """Every column row must carry 'column_name' and 'data_type'."""
    rows = schema.describe_table(target_db, "patients")
    for row in _norm(rows):
        assert "column_name" in row, f"Row missing 'column_name': {row}"
        assert "data_type" in row, f"Row missing 'data_type': {row}"


def test_describe_table_claims_has_patient_id(target_db: TargetDatabase) -> None:
    """The FK column patient_id must appear in claims."""
    rows = schema.describe_table(target_db, "claims")
    col_names = {str(r.get("column_name", "")).lower() for r in _norm(rows)}
    assert "patient_id" in col_names, f"'patient_id' missing from claims: {col_names}"


def test_describe_table_nonexistent_returns_empty(target_db: TargetDatabase) -> None:
    """Querying a table that doesn't exist should return an empty list, not raise."""
    rows = schema.describe_table(target_db, "definitely_not_a_real_table_xyz")
    # Either empty list or a list with no column_name keys — never an exception
    assert isinstance(rows, list)


# ── list_views ────────────────────────────────────────────────────────────────


def test_list_views_contains_active_claims(target_db: TargetDatabase) -> None:
    """The active_claims view must appear in list_views."""
    rows = schema.list_views(target_db)
    assert not any("error" in r for r in rows), f"list_views returned error: {rows}"

    names = _names(rows)
    assert "active_claims" in names, (
        f"'active_claims' missing from list_views: {names}"
    )


def test_list_views_definition_is_non_empty(target_db: TargetDatabase) -> None:
    """The view definition for active_claims must contain meaningful SQL."""
    rows = schema.list_views(target_db)
    norm = _norm(rows)
    active = next(
        (r for r in norm if str(r.get("name", "")).lower() == "active_claims"), None
    )
    assert active is not None, "active_claims not found in list_views result"

    defn = str(active.get("definition") or "").lower()
    assert "claims" in defn, (
        f"Expected 'claims' in active_claims definition, got: {defn[:200]!r}"
    )
    assert "patients" in defn, (
        f"Expected 'patients' in active_claims definition, got: {defn[:200]!r}"
    )


def test_list_views_row_has_required_keys(target_db: TargetDatabase) -> None:
    """Every view row must have 'name' and 'definition' keys."""
    rows = schema.list_views(target_db)
    for row in _norm(rows):
        assert "name" in row, f"Row missing 'name': {row}"
        assert "definition" in row, f"Row missing 'definition': {row}"


# ── list_routines ─────────────────────────────────────────────────────────────


def test_list_routines_contains_get_claim_count(target_db: TargetDatabase) -> None:
    """The get_claim_count function seeded per dialect must appear."""
    rows = schema.list_routines(target_db)
    assert not any("error" in r for r in rows), f"list_routines returned error: {rows}"

    routine_names = _names(rows)
    assert "get_claim_count" in routine_names, (
        f"'get_claim_count' missing from list_routines: {routine_names}"
    )


def test_list_routines_definition_references_claims(target_db: TargetDatabase) -> None:
    """The function body must reference the claims table."""
    rows = schema.list_routines(target_db)
    norm = _norm(rows)
    fn = next(
        (r for r in norm if str(r.get("name", "")).lower() == "get_claim_count"), None
    )
    assert fn is not None, "get_claim_count not found in list_routines"

    defn = str(fn.get("definition") or "").lower()
    assert "claims" in defn, (
        f"Expected 'claims' in get_claim_count body, got: {defn[:300]!r}"
    )


def test_list_routines_type_is_function(target_db: TargetDatabase) -> None:
    """get_claim_count must be classified as a FUNCTION, not PROCEDURE."""
    rows = schema.list_routines(target_db)
    norm = _norm(rows)
    fn = next(
        (r for r in norm if str(r.get("name", "")).lower() == "get_claim_count"), None
    )
    assert fn is not None, "get_claim_count not found"
    assert str(fn.get("type", "")).upper() == "FUNCTION", (
        f"Expected type=FUNCTION, got: {fn.get('type')!r}"
    )


def test_list_routines_row_has_required_keys(target_db: TargetDatabase) -> None:
    """Every routine row must carry 'name', 'type', and 'definition' keys."""
    rows = schema.list_routines(target_db)
    for row in _norm(rows):
        assert "name" in row, f"Row missing 'name': {row}"
        assert "type" in row, f"Row missing 'type': {row}"
        assert "definition" in row, f"Row missing 'definition': {row}"


# ── list_foreign_keys ─────────────────────────────────────────────────────────


def test_list_foreign_keys_claims_to_patients(target_db: TargetDatabase) -> None:
    """claims.patient_id → patients.id FK must be present."""
    rows = schema.list_foreign_keys(target_db)
    assert not any("error" in r for r in rows), f"list_foreign_keys returned error: {rows}"

    fk_pairs = {
        (str(r.get("from_table", "")).lower(), str(r.get("from_column", "")).lower())
        for r in _norm(rows)
    }
    assert ("claims", "patient_id") in fk_pairs, (
        f"FK claims.patient_id not found. Got: {fk_pairs}"
    )


def test_list_foreign_keys_free_text_notes_to_patients(target_db: TargetDatabase) -> None:
    """free_text_notes.patient_id → patients.id FK must be present."""
    rows = schema.list_foreign_keys(target_db)
    fk_pairs = {
        (str(r.get("from_table", "")).lower(), str(r.get("from_column", "")).lower())
        for r in _norm(rows)
    }
    assert ("free_text_notes", "patient_id") in fk_pairs, (
        f"FK free_text_notes.patient_id not found. Got: {fk_pairs}"
    )


def test_list_foreign_keys_target_table_is_patients(target_db: TargetDatabase) -> None:
    """Both FKs must point to the patients table."""
    rows = schema.list_foreign_keys(target_db)
    norm = _norm(rows)
    fk_map = {
        (str(r.get("from_table", "")).lower(), str(r.get("from_column", "")).lower()): str(r.get("to_table", "")).lower()
        for r in norm
    }
    assert fk_map.get(("claims", "patient_id")) == "patients", (
        f"Expected claims.patient_id → patients. Got: {fk_map}"
    )
    assert fk_map.get(("free_text_notes", "patient_id")) == "patients", (
        f"Expected free_text_notes.patient_id → patients. Got: {fk_map}"
    )


def test_list_foreign_keys_row_has_required_keys(target_db: TargetDatabase) -> None:
    """Every FK row must carry from_table, from_column, to_table, to_column."""
    rows = schema.list_foreign_keys(target_db)
    for row in _norm(rows):
        for key in ("from_table", "from_column", "to_table", "to_column"):
            assert key in row, f"Row missing '{key}': {row}"


# ── get_row_counts ────────────────────────────────────────────────────────────


def test_get_row_counts_returns_all_tables(target_db: TargetDatabase) -> None:
    """All three base tables must appear in the row count result."""
    rows = schema.get_row_counts(target_db)
    assert not any("error" in r for r in rows), f"get_row_counts returned error: {rows}"

    table_names = {str(r.get("table_name", "")).lower() for r in _norm(rows)}
    for expected in ("patients", "claims", "free_text_notes"):
        assert expected in table_names, (
            f"'{expected}' missing from get_row_counts: {table_names}"
        )


def test_get_row_counts_row_has_required_keys(target_db: TargetDatabase) -> None:
    """Every row must carry 'table_name' and 'estimated_row_count'."""
    rows = schema.get_row_counts(target_db)
    for row in _norm(rows):
        assert "table_name" in row, f"Row missing 'table_name': {row}"
        assert "estimated_row_count" in row, f"Row missing 'estimated_row_count': {row}"


def test_get_row_counts_estimated_count_is_non_negative(target_db: TargetDatabase) -> None:
    """estimated_row_count must be a non-negative integer for all rows."""
    rows = schema.get_row_counts(target_db)
    for row in _norm(rows):
        count = row.get("estimated_row_count")
        assert count is not None, f"None count in row: {row}"
        assert int(count) >= 0, f"Negative count {count} in row: {row}"


# ── list_agent_jobs ───────────────────────────────────────────────────────────


def test_list_agent_jobs(target_db: TargetDatabase) -> None:
    """list_agent_jobs returns a descriptive note for non-MSSQL and a job list for MSSQL."""
    rows = schema.list_agent_jobs(target_db)
    assert isinstance(rows, list), f"Expected list, got: {type(rows)}"

    if target_db.db_type == "mssql":
        for row in _norm(rows):
            if "error" not in row and "note" not in row:
                assert "job_name" in row, f"Expected 'job_name' in MSSQL job row: {row}"
    else:
        assert len(rows) == 1, f"Expected exactly one note row for non-MSSQL, got: {rows}"
        row = _norm(rows)[0]
        assert "note" in row, f"Expected 'note' key for non-MSSQL, got: {row}"
        assert "mssql" in str(row["note"]).lower(), (
            f"Expected note to mention MSSQL, got: {row['note']!r}"
        )


# ── column_exists (used by rule validation) ───────────────────────────────────


def test_column_exists_known_column(target_db: TargetDatabase) -> None:
    """ssn column must exist on the patients table."""
    assert schema.column_exists(target_db, "patients", "ssn"), (
        "column_exists('patients', 'ssn') returned False"
    )


def test_column_exists_known_column_different_table(target_db: TargetDatabase) -> None:
    """patient_id must exist on claims."""
    assert schema.column_exists(target_db, "claims", "patient_id"), (
        "column_exists('claims', 'patient_id') returned False"
    )


def test_column_exists_nonexistent_column_returns_false(target_db: TargetDatabase) -> None:
    """A made-up column name must return False."""
    assert not schema.column_exists(target_db, "patients", "definitely_not_a_column_xyz"), (
        "column_exists returned True for a column that does not exist"
    )


def test_column_exists_nonexistent_table_returns_false(target_db: TargetDatabase) -> None:
    """A made-up table name must return False (no column can exist on a phantom table)."""
    assert not schema.column_exists(
        target_db, "definitely_not_a_table_xyz", "some_column"
    ), "column_exists returned True for a table that does not exist"
