# Release notes

## Unreleased — 0.5.1

- Restricted mode checks qualified row references against the function catalog. A conflicting function name can require an unqualified column reference.
- Top queries, resource fractions and advisor workloads now use statistics for the connected database only.
- Table constraints use relation identity and declared key order, including for roles with table-level SELECT.
- Submit one statement to `explain_query` and one SELECT per query to `analyze_query_indexes`. Workload parsing preserves quoted names and literal case.
- The optional LLM advisor requests `gpt-5.4-mini`. DTA remains local and is still the default.

No configuration migration is required. Before upgrading, test your queries and permissions on a disposable database. If you use the experimental advisor, verify model access on your configured endpoint. To roll back, restore your previous verified package or image and configuration; the earlier restrictions on workload isolation and SQL validation will apply.

## 0.5.0

Postgres Workbench MCP 0.5.0 supports Python 3.12 or later and PostgreSQL 15–19. Both `postgres-workbench-mcp` and `postgres-mcp` remain available.

- Configure optional bearer token or OAuth authentication for SSE and Streamable HTTP. Authentication is off by default. Use TLS and a dedicated least-privilege database role: HTTP clients share that role.
- The index advisor now isolates successive analyses and uses consistent storage estimates for scoring, admission and reporting. Missing statistics may require `ANALYZE`. Estimated index sizes are not physical limits.
- Sequence checks handle quoted identifiers and report incomplete access. Extension diagnostics distinguish unavailable extensions from those not installed in the current database.
- Release builds test the wheel and both native container architectures. A checksum manifest connects the Python packages and image archive to the release run.

Start with a disposable database. Restricted mode remains the default; see the limitation under 0.4.1. For rollback, restore the previous verified package or image and its matching configuration behind the existing access controls. Verify connectivity and authentication before reopening access.

## 0.5.0rc3

This evaluation candidate keeps the RC2 application and dependencies unchanged. CI now checks documentation-only changes, restricts token permissions and pins external actions. Release builds produce a checksum manifest, with separate review gates before registry publication. Use the new candidate checksums; the packaged documentation and source archive have changed.

## 0.5.0rc2

This candidate is for evaluation with Python 3.12 or later and PostgreSQL 15–19. The nine MCP tool names and schemas and both commands (`postgres-workbench-mcp` and `postgres-mcp`) are unchanged from RC1.

- **Index advice:** Reusing the advisor no longer carries cached costs, plans, sizes or temporary budget overrides into later analyses. Recommendations compare by table, ordered columns and access method, regardless of estimated size.
- **Storage budgets:** The default advisor matches HypoPG sizes to the correct candidates and uses the same estimates for scoring, budget checks and reporting. If HypoPG cannot supply a size, the advisor uses table and column statistics. Missing statistics can now stop analysis instead of making an index appear free. Ask the database administrator to check statistics and run `ANALYZE` if needed.
- **Sequence health:** Quoted names, including embedded dots and quotes, are handled correctly. When the role lacks permission to read a sequence, the report marks the check incomplete and still shows warnings for readable sequences.
- **Extension diagnostics:** Messages distinguish extensions unavailable on the server from those available but not installed in the current database.
- **Regression tests:** Restore skipped advisor cases and expand coverage of cancellation, recovery, concurrent clients, authentication and restricted access. CI retains JUnit reports and summarizes outcomes.

Index sizes are estimates, not physical limits. The greedy search can miss a better combination. Deduplication-aware scoring and a second search after an empty result remain test-only.

Restricted mode remains the default, with the limitation noted in 0.4.1. Use a least-privilege role. HTTP clients share that role, and HTTP authentication is off unless configured. For shared access, enable [authentication](README.md#http-authentication) and TLS. To roll back, stop RC2 and restore the previously verified package or image and its matching configuration. Keep access controls in place and verify connectivity before reopening access.

## 0.5.0rc1

This candidate builds on 0.4.1 for workplace evaluation. Python 3.12 or later is required.

- Enable [HTTP authentication](README.md#http-authentication) on SSE or Streamable HTTP with either a mounted bearer token file or an external OAuth issuer and local public JWKS. Restart after key rotation. Without either option, network access remains unauthenticated.
- Upgrade the MCP Python SDK to 2.4.1. Hostnames now match case-insensitively. Port restrictions remain in effect.
- Close the PostgreSQL pool when stdio exits or raises. The index advisor descriptions now explain what the optional LLM method sends to OpenAI.

Restricted SQL remains the default. All clients share the database role. Use test data and a least-privilege account. The restricted-mode limitation documented in 0.4.1 still applies. To roll back, stop the candidate, remove its HTTP authentication options and restore 0.4.1 behind the previous access controls.

## 0.4.1

- Backport [upstream #267](https://github.com/crystaldba/postgres-mcp/pull/267) to keep pooled connections and the restricted SQL validator in agreement about client encoding. Includes SQL_ASCII compatibility and regression tests.
- Allow WAL archive backlog checks using `pg_ls_archive_statusdir()` in restricted mode. PostgreSQL continues to enforce function permissions. [Issue #1](https://github.com/zoe-tek/postgres-workbench-mcp/issues/1)
- Update the PostgreSQL 15–19 test images to HypoPG 1.4.6. Existing databases are unaffected. [Issue #2](https://github.com/zoe-tek/postgres-workbench-mcp/issues/2)
- Refresh locked versions of psycopg, Starlette and Uvicorn.

Restricted mode remains the default. Use a least-privilege role. The upstream limitation on implicit function calls through table aliases remains under review in [#270](https://github.com/crystaldba/postgres-mcp/pull/270).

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
