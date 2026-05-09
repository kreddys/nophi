# MCP Integration

NOPHI leverages the **Model Context Protocol (MCP)** to provide a standardized interface for AI agents. This allows any MCP-compliant client (like Cursor, Claude Desktop, or custom agents) to interact with your databases safely.

## Protocol Implementation

NOPHI uses the `mcp` Python SDK to implement a FastMCP server. The server is hosted as part of the FastAPI application and is mounted at the `/mcp` endpoint.

### Transport
- **SSE (Server-Sent Events)**: The standard transport used by NOPHI to communicate with MCP clients.

## Tools Exposed

NOPHI exposes the following tools to the AI. Schema exploration tools (`list_tables`,
`describe_table`, `list_views`, `list_routines`, `list_agent_jobs`) return DDL metadata
verbatim — structural information is not run through the redaction pipeline. Data tools
(`execute_query`) are always redacted.

### Schema exploration (start here)

#### `list_databases`
- **Description**: Returns all active target databases registered in NOPHI.
- **Output**: Database name, ID, type, and host. No credentials returned.

#### `list_tables`
- **Arguments**: `database_id` (UUID)
- **Description**: Lists every table and view in the database with its type (`BASE TABLE` or `VIEW`) and description (where supported). Call this first to understand what data is available.

#### `describe_table`
- **Arguments**: `database_id` (UUID), `table_name` (string)
- **Description**: Returns the full column list for a table or view — name, data type, nullability, default value, and key type. Use this before writing a query to understand column names and types.

#### `list_views`
- **Arguments**: `database_id` (UUID)
- **Description**: Returns all views with their definition SQL. Understanding view logic reveals derived data and business rules embedded in SQL.
- **Permission note**: SQL Server requires `VIEW DEFINITION` for full definitions. Without it, definitions may be NULL or truncated to 4 000 chars.

#### `list_routines`
- **Arguments**: `database_id` (UUID)
- **Description**: Returns stored procedures and functions with their full source code. Useful for understanding business logic, data transformations, and side effects not visible from the schema alone.
- **Permission notes by database**:
    - *SQL Server*: requires `VIEW DEFINITION` — definitions are NULL otherwise.
    - *MySQL*: requires `SHOW ROUTINE` privilege or the user must be the definer.
    - *Oracle*: requires `SELECT ON SYS.ALL_SOURCE`.
    - *PostgreSQL*: `pg_catalog` is readable by all users — no extra grants needed.

#### `list_agent_jobs`
- **Arguments**: `database_id` (UUID)
- **Description**: Returns SQL Server Agent jobs and their step details — names, schedules, commands, and subsystems. Reveals ETL pipelines and scheduled processes that affect the data. **SQL Server only.**
- **Permission note**: The login must exist in `msdb` and belong to `SQLAgentReaderRole`. Returns a descriptive note for other database engines.

#### `list_foreign_keys`
- **Arguments**: `database_id` (UUID)
- **Description**: Returns all foreign key relationships across tables — from_table, from_column, to_table, to_column, constraint_name. Use this to discover valid join paths between tables rather than inferring them from column names.

#### `get_row_counts`
- **Arguments**: `database_id` (UUID)
- **Description**: Returns approximate row counts for all tables using optimizer statistics (no full table scan). Use this to understand data volume before writing queries. Counts may be slightly stale between statistics refreshes. Returns an empty list for SQLite.

#### `list_redaction_rules`
- **Arguments**: `database_id` (UUID)
- **Description**: Returns all active redaction rules configured for this database — table_name, column_name, phi_type. Use this before writing queries to understand which columns will always be redacted, so you can avoid requesting them unnecessarily.

### Data querying

#### `execute_query`
- **Arguments**:
    - `database_id` (UUID): The ID of the database to query.
    - `sql` (string): The SQL SELECT statement to execute.
- **Description**: Executes the query, passes results through the three-layer redaction pipeline, and returns sanitized data. Only SELECT statements are permitted.

---

### Recommended workflow for an AI agent

```
1. list_databases()                             → find the database ID
2. list_tables(database_id)                     → see what tables exist
3. describe_table(database_id, name)            → understand column types
4. list_foreign_keys(database_id)               → discover valid join paths
5. get_row_counts(database_id)                  → understand data volume
6. list_redaction_rules(database_id)            → know what will be redacted
7. list_views(database_id)                      → understand derived data
8. list_routines(database_id)                   → understand business logic
9. list_agent_jobs(database_id)                 → understand pipelines (SQL Server)
10. execute_query(database_id, sql)             → query real data (redacted)
```

## Connecting to NOPHI

### Using Cursor or Claude Desktop

To connect your AI tool to NOPHI, you typically add a configuration entry pointing to the NOPHI MCP endpoint.

**Example `mcp_config.json` entry:**

```json
{
  "mcpServers": {
    "nophi": {
      "command": "npx",
      "args": ["@modelcontextprotocol/client-http", "http://your-nophi-server:8000/mcp"]
    }
  }
}
```

*Note: Depending on your client, you may use a direct HTTP transport or a bridge client.*

## Why MCP?

By using MCP, NOPHI ensures:
1.  **Discovery**: AI models automatically understand what databases are available and what tools they can use to interact with them.
2.  **Standardization**: No custom "AI-to-Database" glue code is needed for each new tool.
3.  **Safety**: The protocol itself provides a structured way to handle tool calls, ensuring that the AI can only interact through the defined `execute_query` tool, which is protected by the NOPHI redaction engine.
