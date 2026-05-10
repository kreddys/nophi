# Redaction Pipeline

The NOPHI redaction pipeline is a deterministic and sequential process that ensures data safety by analyzing both the **intent** (the SQL query) and the **content** (the resulting data).

## Entry Point: `execute_and_redact()`

Located in `app/redaction/executor.py`, this function is the single entry point for all data extraction. It performs several critical steps before and after the query runs.

### 1. SQL Validation
Before execution, the SQL is checked against several safety criteria:
- **SELECT-only**: All non-SELECT statements are rejected to prevent data modification (INSERT, UPDATE, DELETE, DROP).
- **No File Exports**: Queries like `SELECT ... INTO OUTFILE` are blocked to prevent data exfiltration.

### 2. Static AST Analysis (SQLGlot)
NOPHI uses **sqlglot** to parse the SQL into an Abstract Syntax Tree (AST). This allows the system to perform **Origin Resolution**:
- If you query `SELECT ssn AS identifier FROM patients`, sqlglot identifies that `identifier` actually originates from `patients.ssn`.
- This resolution works through CTEs, subqueries, and complex aliases.
- This mapping is passed to **Layer 1** to enable rule-based redaction even when column names are changed in the query.

### 3. Orchestration
Once results are returned from the database as a list of dictionaries, the executor passes them through the three redaction layers in order:

```python
# Conceptual flow
results = database.execute(sql)
results = layer1.redact(results, column_origins, rules)
results = layer2.redact(results)
results = layer3.redact(results)
```

## Performance Considerations

- **Streaming**: For very large result sets, redaction is performed in batches to maintain a low memory footprint.
- **Lazy Loading**: Heavy components (like the Layer 3 ML model) are only loaded into memory when they are first needed.
- **AST Caching**: Parsed SQL structures are cached to speed up repeated queries.

## Handling Gaps

The pipeline is designed to be "fail-safe." If a layer is unsure about a piece of data, it is encouraged to redact it. 
- **Layer 1** catches structural PHI.
- **Layer 2** catches patterned PHI.
- **Layer 3** catches contextual PHI.

Any data that escapes all three layers is deemed safe for AI context.
