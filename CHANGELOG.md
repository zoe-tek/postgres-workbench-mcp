# Release notes

## 0.4.0

Postgres Workbench MCP is an independently maintained fork of Crystal DBA’s Postgres MCP Pro. This first release continues the upstream 0.3.x series.

### Upgrading from Postgres MCP Pro

- **SQL access defaults to read-only.** Existing configurations that need writes or schema changes must explicitly pass `--access-mode=unrestricted`.
- Install the Python package `postgres-workbench-mcp==0.4.0` with Python 3.12 or later, or use `ghcr.io/zoe-tek/postgres-workbench-mcp:0.4.0` on Linux amd64 or arm64. The new `postgres-workbench-mcp` command and the existing `postgres-mcp` command start the same server. All nine MCP tool names are unchanged.
- Supported database versions are PostgreSQL 15–19. The server uses the MCP Python SDK `>=2.3.0,<3` and supports stdio, SSE, and streamable HTTP. See the [installation guide](README.md#installation) for Python, Docker, and Kubernetes examples.

### Security and operations

- Includes the upstream fix for [CVE-2026-85620](https://github.com/advisories/GHSA-cm87-gp55-7cgj), which applies restricted-mode function checks to functions in SQL FROM clauses.
- Both HTTP transports validate Host headers. They share the configured PostgreSQL role and provide no built-in user authentication. The Kubernetes example binds to pod loopback for administrator port forwarding.
- On SIGTERM or SIGINT, HTTP transports reject new sessions with HTTP 503 and give existing sessions up to five seconds to deliver results before shutdown. Longer calls can be interrupted.
- The Alpine-based Docker image runs as a non-root user. Release CI requires the full PostgreSQL 15–19 matrix, including index advisor tests. Each native architecture’s image is tested by digest and scanned before the multi-platform index is assembled. The workflow retains checksums, vulnerability reports, and a CycloneDX SBOM for each architecture.
