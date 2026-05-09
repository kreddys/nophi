# Database Support & Security

NOPHI is built on top of **SQLAlchemy Core**, allowing it to support a wide range of database engines while maintaining strict control over query execution and result processing.

## Supported Dialects

NOPHI has been tested and verified for the following databases:

| Database | Driver | Notes |
| :--- | :--- | :--- |
| **PostgreSQL** | `psycopg` | Native support for modern Postgres features. |
| **MySQL** | `pymysql` | Support for MySQL 5.7+ and MariaDB. |
| **SQL Server** | `pymssql` | Optimized for claims databases. |
| **Oracle** | `oracledb` | Specifically tested with `FREEPDB1` service names. |
| **SQLite** | Native | Useful for local development and testing. |

## Credential Security

Protecting the credentials used to access target databases is a top priority.

### Encryption at Rest
All database passwords are stored in the NOPHI Governance DB using **Fernet (AES-128)** encryption. 
- **Encryption Key**: Managed via the `DB_ENCRYPTION_KEY` environment variable. Generate one with: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
- **Implementation**: See `app/core/crypto.py`.
- **Policy**: Plaintext passwords are never written to disk or logs. They are decrypted in memory only at the moment a connection is established.

### Connection Security
It is highly recommended to run NOPHI within a secure VPC or over a VPN. NOPHI supports SSL/TLS connections for all major database drivers to ensure data is encrypted in transit between the gateway and the target database.

## Query Safety

NOPHI implements several safeguards to protect the integrity of your target databases:

1.  **SELECT Enforcer**: Every query is parsed by `sqlglot`. If the query contains any top-level statements other than `SELECT` (e.g., `DELETE`, `UPDATE`, `DROP`, `ALTER`), the request is rejected with a `400 Bad Request` before it even reaches the database.
2.  **No Side Effects**: NOPHI does not support stored procedure execution (`EXEC`) through the standard query tool to prevent hidden data mutations.
3.  **Read-Only Users**: It is a best practice to configure NOPHI to use a read-only database user on the target system for an additional layer of database-enforced safety. See [Setting Up Read-Only Users](read-only-users.md) for per-dialect instructions and how to enable automatic privilege verification via `ENFORCE_DB_READONLY_CHECK`.
