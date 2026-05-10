# Architecture

## High-Level Design

NOPHI is designed as a modular gateway that sits between AI Clients and your Target Databases. It is built using FastAPI and follows a clean separation between the communication protocol (MCP), the governance layer, and the redaction engine.

```mermaid
graph TD
    Client[AI Client / Cursor / Claude] -- MCP over HTTP --> Gateway[FastAPI MCP Gateway]
    
    subgraph NOPHI Gateway
        Gateway -- Auth/Check --> GovernanceDB[(Governance DB - PostgreSQL)]
        Gateway -- SQL Query --> Executor[Redaction Executor]
        
        subgraph Redaction Engine
            Executor -- Parse AST --> SQLGlot[sqlglot]
            Executor -- Sequential Redaction --> L1[Layer 1: Rules]
            L1 --> L2[Layer 2: Regex]
            L2 --> L3[Layer 3: ML Model]
        end
    end
    
    Executor -- Encrypted Connection --> TargetDBs[(Target Databases)]
    
    TargetDBs -- Raw Results --> Executor
    L3 -- Redacted Results --> Gateway
    Gateway -- Clean JSON --> Client
```

## Component Breakdown

### 1. MCP Gateway (`app/main.py` & `app/mcp_server.py`)
The entry point for all AI interactions. It implements the Model Context Protocol, exposing tools that the AI can discover and call. 

### 2. Governance Layer (`app/models.py` & `app/crud.py`)
Managed via a PostgreSQL database, this layer stores:
- **TargetDatabase**: Connection details, host, port, and encrypted credentials for the databases you want to query.
- **RedactionRule**: Specific instructions on which columns in which tables must always be redacted (e.g., `patients.ssn`).

### 3. Redaction Executor (`app/redaction/executor.py`)
The "brain" of the system. It coordinates the execution of the SQL query against the target database and orchestrates the three layers of redaction. It uses `sqlglot` to understand exactly which columns are being selected, even through complex aliases and subqueries.

### 4. Target Databases
NOPHI currently supports:
- **MySQL** (via `pymysql`)
- **PostgreSQL** (via `psycopg`)
- **SQL Server / MSSQL** (via `pymssql`)
- **Oracle Database** (via `oracledb`)
- **SQLite** (local file-based)

## Data Flow

1.  **Request**: The AI client sends a tool call (e.g., `execute_query`) with a SQL statement and a database ID.
2.  **Authentication**: The Gateway verifies the request and retrieves the target database details from the Governance DB.
3.  **Decryption**: The database password is decrypted in memory.
4.  **Parsing**: `sqlglot` parses the SQL to ensure it is a `SELECT` statement and to identify column origins.
5.  **Execution**: The query is executed against the target database via SQLAlchemy.
6.  **Redaction**: The raw results pass through the 3-layer pipeline.
7.  **Response**: The sanitized results are returned to the AI client.
