# NOPHI Agent Skill

This is the **NOPHI Agent Skill** — a self-contained drop-in for AI coding
assistants (Claude Code, Cursor, GitHub Copilot, …) that lets them query
healthcare databases through the NOPHI redaction gateway.

## What's in here

- `SKILL.md` — instructions the AI follows when this skill is active
- `nophi.py` — cross-platform Python CLI the AI calls (stdlib only, no installs)
- `README.md` — this file

## When to use this skill (vs. NOPHI's MCP server)

NOPHI ships **two** integration paths:

| Path | Use when |
|---|---|
| **MCP server** (`http://localhost:8000/mcp`) | Your AI client supports MCP and your environment allows it |
| **Agent Skill** (this folder) | Your environment blocks MCP, or your AI client doesn't support it |

Both talk to the same NOPHI server and apply the same three-layer redaction.
The skill is just a thinner client.

## Quick start

1. Make sure NOPHI is running on the developer's machine (see the main repo's
   README — typically `bash scripts/start-local.sh`).
2. Copy this `.agents/skills/nophi/` folder into the project where the AI is
   doing its work.
3. The AI client picks up `SKILL.md` automatically.

## Sanity check it works

```bash
python nophi.py check
python nophi.py list
```

If `check` fails with a connection error, NOPHI isn't running. Start it from
the NOPHI repo, then try again.

## Source of truth

The NOPHI repo is at the root of this checkout. See:
- Top-level `README.md` for the project overview
- `docs/project-reference.md` for architecture details
- `CLAUDE.md` for developer commands
