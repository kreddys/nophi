# Introduction

## Overview

**NOPHI** (No PHI) is a secure Model Context Protocol (MCP) gateway designed to solve a critical challenge in AI-assisted healthcare development: **how to provide AI agents with full database context without exposing Protected Health Information (PHI).**

AI coding assistants like Cursor, GitHub Copilot, and Claude Code are transformative for navigating complex healthcare schemas—such as those found in claims processing, EHR systems, and financial ledger databases. However, connecting these tools directly to production or staging databases often risks violating HIPAA and other privacy regulations.

NOPHI acts as a transparent, three-layer redaction middleware. It allows you to query your databases through an MCP-compliant interface that automatically sanitizes all results before they ever reach the AI model.

## Key Features

- **Multi-Database Support**: Connect to MySQL, PostgreSQL, SQL Server (MSSQL), and Oracle Database.
- **Three-Layer Redaction**:
    - **Layer 1 (Rule-Based)**: Uses SQL AST analysis to redact specific columns based on governance rules.
    - **Layer 2 (Regex-Based)**: Scans values for common PHI patterns (SSNs, Phone Numbers, Emails, etc.).
    - **Layer 3 (ML-Based)**: Employs a local ML model for advanced token classification to catch residual PHI.
- **SQL Validation**: Enforces SELECT-only queries to prevent accidental data modification.
- **Secure by Design**: Encrypts database credentials at rest using Fernet (AES-128).
- **MCP Native**: Integrates seamlessly with any MCP-compatible client.

## Why NOPHI?

In claims processing, developers often deal with sprawling legacy schemas where relationships are complex and data is highly sensitive. NOPHI enables:

1.  **Safe Schema Discovery**: AI can see the tables and columns to understand the "architectural map."
2.  **Safe Query Testing**: Developers can write and test complex JOINs and aggregations against real data, seeing only the structure and non-PHI values.
3.  **Regulatory Compliance**: Centralizes redaction logic in a verifiable gateway rather than relying on manual sanitization.
