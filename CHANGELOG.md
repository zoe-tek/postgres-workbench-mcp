# Release notes

## Unreleased

- Upgrade the MCP SDK to 2.4.1. Enable [HTTP authentication](README.md#http-authentication) with a shared token file or an external OAuth issuer. Omitting both options preserves unauthenticated access.
- Close the database pool on stdio disconnect or transport failure.
- Permit zero-argument `pg_ls_archive_statusdir()` in restricted mode for roles with PostgreSQL permission to monitor pending WAL archives.

## 0.4.0

Postgres Workbench MCP is an independently maintained fork of Crystal DBA’s Postgres MCP Pro. This first release includes upstream fixes merged after [v0.3.0](https://github.com/crystaldba/postgres-mcp/releases/tag/v0.3.0) as well as changes developed in this fork.

### Upgrading from Postgres MCP Pro

- **SQL access defaults to read-only.** Existing configurations that need writes or schema changes must explicitly pass `--access-mode=unrestricted`.
- The experimental LLM index advisor now requires the server flag `--enable-llm-advisor`, even when `OPENAI_API_KEY` is set. Both index tools continue to default to local DTA analysis.
- Install the Python package `postgres-workbench-mcp==0.4.0` with Python 3.12 or later, or use `ghcr.io/zoe-tek/postgres-workbench-mcp:0.4.0` on Linux amd64 or arm64. The new `postgres-workbench-mcp` command and the existing `postgres-mcp` command start the same server. All nine MCP tool names are unchanged. When switching an existing client, update the package or image it launches. Installing the fork alongside the upstream package in one Python environment can conflict because both provide the same import and compatibility command.
- Supported database versions are PostgreSQL 15–19. The server uses the MCP Python SDK `>=2.3.0,<3` and supports stdio, SSE, and streamable HTTP. See the [installation guide](README.md#installation) for Python, Docker, and Kubernetes examples.

### MCP clients and transports

- **Streamable HTTP is new since upstream 0.3.0.** Start with `--transport=streamable-http` and connect to `/mcp`. Existing stdio and SSE configurations are supported.
- Tool discovery includes annotations describing read-only or destructive operations. The annotations for `execute_sql` reflect the configured access mode. If a query fails, its MCP result now sets `isError` so clients can detect the failure programmatically.
- HTTP transports validate the Host header and warn when listening beyond loopback. Configure `--allowed-hosts` if a proxy or Compose service forwards a custom hostname. HTTP clients share the configured PostgreSQL role and require external authentication when exposed over a network.
- On SIGTERM or SIGINT, HTTP transports reject new sessions with HTTP 503 and give existing sessions up to five seconds to deliver results before shutdown. Longer calls can be interrupted.

### Restricted SQL and connection handling

- Function validation now covers calls in `FROM` clauses, nested SQL syntax, and implicit function calls. These changes include the upstream fix for [CVE-2026-85620](https://github.com/advisories/GHSA-cm87-gp55-7cgj).
- The restricted-mode allowlist now accepts `percentile_cont`, `percentile_disc`, `mode`, `generate_series`, and `timezone`. It removes `ts_stat` and `ts_rewrite`, which can evaluate SQL supplied as text.
- The pool resets session settings and clears hypothetical indexes before reusing a connection. Pooled sessions enforce `standard_conforming_strings=on` so PostgreSQL and the SQL validator interpret string literals consistently.

### Index advice and database health

- The index advisor now resolves equal-cost candidates deterministically and favors the smaller index when the estimated improvement is the same. Recommendations are therefore more consistent across server restarts.
- Sequence health checks handle quoted, mixed-case identifiers and additional forms of sequence defaults. Sequence names containing literal dots remain a known limitation.

### Packaging and verification

- The Docker entrypoint redacts connection credentials from its startup diagnostics. The Alpine-based runtime runs as a non-root user and contains the installed environment and entrypoint. The Kubernetes example uses a Secret for the connection URI and binds to pod loopback for administrator port forwarding.
- Release CI requires the full PostgreSQL 15–19 matrix, including index advisor tests. Each native amd64 and arm64 image is tested by digest and scanned before the multi-platform index is assembled. The workflow retains Python distribution checksums, vulnerability reports, and a CycloneDX SBOM for each architecture.
