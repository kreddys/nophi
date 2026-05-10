# Development & Testing

This guide explains how to maintain, test, and extend the NOPHI gateway.

## Environment Setup

NOPHI uses **Docker** as its primary runtime environment and **uv** (for Python) and **bun** (for Node/React) as local development tools.

### Running the Full Stack
```bash
# Start all containers (governance DB, backend, frontend, target DBs)
docker compose up -d
```

### Local Backend Development
```bash
cd backend
# Install dependencies
uv sync
# Run linting
uv run ruff check app
# Run type checking
uv run mypy app
```

## Testing

NOPHI features an extensive test suite, particularly focused on cross-database redaction accuracy.

### Running Integration Tests
The canonical way to run tests across all supported databases (MySQL, Postgres, MSSQL, Oracle) is:
```bash
bash scripts/test-local.sh
```
This script:
1.  Tears down existing test containers.
2.  Builds the NOPHI image.
3.  Starts the target database containers.
4.  Seeds the target databases with dummy PHI data.
5.  Runs `pytest` inside the backend container.

### Manual Seeding
If you want to seed a specific database manually for testing:
```bash
uv run python scripts/seed_dummy_db.py --uri "mysql+pymysql://root:nophi_test@localhost:3306/intake_db"
```

## Adding Redaction Rules

New rules can be added via the Frontend UI or directly via the API.
- **Table**: `RedactionRule`
- **Fields**: `db_type`, `table_name`, `column_name`, `description`.

## Extending the Pipeline

### Adding a New Layer
1.  Create a new file in `app/redaction/layer4.py`.
2.  Implement a `redact(rows: List[Dict], ...)` function.
3.  Register the layer in `app/redaction/executor.py` within the `execute_and_redact` function.

### Adding a New Regex
To add a new pattern to Layer 2:
1.  Open `app/redaction/layer2.py`.
2.  Add your pattern to the `PATTERNS` dictionary.
3.  Add a corresponding test case in `tests/redaction/test_layer2.py`.
