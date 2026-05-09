# MCP Integration

NOPHI leverages the **Model Context Protocol (MCP)** to provide a standardized interface for AI agents. This allows any MCP-compliant client (like Cursor, Claude Desktop, or custom agents) to interact with your databases safely.

## Protocol Implementation

NOPHI uses the `mcp` Python SDK to implement a FastMCP server. The server is hosted as part of the FastAPI application and is mounted at the `/mcp` endpoint.

### Transport
- **SSE (Server-Sent Events)**: The standard transport used by NOPHI to communicate with MCP clients.

## Tools Exposed

NOPHI exposes the following tools to the AI:

### 1. `list_databases`
- **Description**: Returns a list of all target databases configured in the NOPHI gateway.
- **Output**: Returns database names, IDs, and types (e.g., "Claims DB (SQL Server)").

### 2. `execute_query`
- **Arguments**:
    - `database_id` (UUID): The ID of the database to query.
    - `sql` (String): The SQL SELECT statement to execute.
- **Description**: Executes the query, passes the results through the redaction pipeline, and returns the sanitized data.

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
