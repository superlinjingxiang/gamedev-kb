# Security

- The MCP server is read-only by design: it reads the knowledge base folder and the table SQLite file (opened with `mode=ro` and `query_only`) and never writes to either.
- When the HTTP transport is exposed beyond localhost, configure `GDKB_TOKENS` (or put the server behind an authenticating gateway) and mount the data read-only.
- Audit logs store only query hashes and lengths, never query text or credentials.

To report a vulnerability, open a private security advisory on the repository rather than a public issue.
