# Release notes

## 0.4.0rc1 (unreleased)

Postgres Workbench MCP is an independently maintained fork of Crystal DBA’s Postgres MCP Pro. This first candidate continues the upstream 0.3.x version series.

### Installation and compatibility

- **Changed default:** SQL access is read-only unless started with `--access-mode=unrestricted`. Set this flag when migrating a configuration that depends on writes.

- The Python distribution is now `postgres-workbench-mcp`. The new `postgres-workbench-mcp` command and the existing `postgres-mcp` command start the same server. The nine MCP tool names are unchanged.
- The server requires Python 3.12 or later and the MCP Python SDK `>=2.3.0,<3`. It supports stdio, SSE, and streamable HTTP, including Host-header validation for both HTTP transports.
- To try the candidate before publication, use the [source installation instructions](README.md#quick-start). The container publication workflow targets `ghcr.io/zoe-tek/postgres-workbench-mcp`.

### Database compatibility

PostgreSQL 15–19 are supported and included in the full release gate. PostgreSQL 14 and earlier are outside the support policy.

### Security and verification

- The fork includes the upstream fix for [CVE-2026-85620](https://github.com/advisories/GHSA-cm87-gp55-7cgj), which applies restricted-mode function checks to functions in SQL FROM clauses.
- The container now uses Alpine Linux. During candidate testing, Trivy reported zero findings in the amd64 image, and OSV reported zero known vulnerabilities in the refreshed dependency lock. The publication workflow requires native amd64 and arm64 image scans.
- The strict suite ran on PostgreSQL 12 and 15–19: 551 tests passed, 20 were skipped, and one had an expected failure. An additional stdio client test passed on all six versions. Client checks on PostgreSQL 19 verified all three transports, including successful unrestricted writes and rejected restricted writes.

### HTTP shutdown

On SIGTERM or SIGINT, the server gives existing HTTP sessions up to five seconds to finish delivering results and rejects new sessions with HTTP 503. The database pool closes after the HTTP server stops. Calls that exceed the drain window can still be interrupted.
