# Postgres Workbench MCP

An independent fork of [Crystal DBA’s Postgres MCP Pro](https://github.com/crystaldba/postgres-mcp).

**Version 0.5.0.** See the [release notes](CHANGELOG.md) for changes and rollback guidance. Start with stdio, a disposable database and a dedicated read-only role. For shared HTTP deployments, configure [authentication](#http-authentication) and TLS.

<div align="center">

<h3>A Postgres MCP server with index tuning, explain plans, health checks, and safe sql execution.</h3>

<div class="toc">
  <a href="#overview">Overview</a> •
  <a href="#quick-start">Quick Start</a> •
  <a href="#technical-notes">Technical Notes</a> •
  <a href="#mcp-server-api">MCP API</a> •
  <a href="#related-projects">Related Projects</a> •
  <a href="#frequently-asked-questions">FAQ</a> •
  <a href="CHANGELOG.md">Release Notes</a>
</div>

</div>

## Overview

**Postgres Workbench MCP** is an open source Model Context Protocol (MCP) server built to support you and your AI agents throughout the **entire development process**—from initial coding, through testing and deployment, and to production tuning and maintenance.

Postgres Workbench MCP does much more than wrap a database connection.

Features include:

- **🔍 Database Health** - analyze index health, connection utilization, buffer cache, vacuum health, sequence limits, replication lag, and more.
- **⚡ Index Tuning** - compare hypothetical indexes using PostgreSQL planner costs and estimated storage.
- **📈 Query Plans** - validate and optimize performance by reviewing EXPLAIN plans and simulating the impact of hypothetical indexes.
- **🧠 Schema Intelligence** - context-aware SQL generation based on detailed understanding of the database schema.
- **🛡️ Safe SQL Execution** - configurable access control, including support for read-only mode and safe SQL parsing, making it usable for both development and production.

Postgres Workbench MCP supports the [Standard Input/Output (stdio)](https://modelcontextprotocol.io/docs/concepts/transports#standard-input%2Foutput-stdio), [Server-Sent Events (SSE)](https://modelcontextprotocol.io/docs/concepts/transports#server-sent-events-sse) and Streamable HTTP (`--transport=streamable-http`) transports, for flexibility in different environments.
The SSE and Streamable HTTP transports default to unauthenticated access. Enable [HTTP authentication](#http-authentication) for shared use and see [SSE Transport](#sse-transport) before exposing them on a network.

For additional background on the original project, see [Crystal DBA’s launch post](https://www.crystaldba.ai/blog/post/announcing-postgres-mcp-server-pro).

## Quick Start

### Installation

Use PostgreSQL 15–19 and a dedicated role with read access to the schemas you intend to expose. To install a downloaded wheel, verify its SHA-256 against the supplied checksum and install it with Python 3.12 or later:

```bash
uv tool install ./postgres_workbench_mcp-0.5.0-py3-none-any.whl
postgres-workbench-mcp --help
```

The registry commands and Kubernetes example below require publication of the corresponding package or image. The Docker image targets Linux amd64 and arm64.

#### Docker

Pull the versioned image. For an MCP client using stdio, pass `DATABASE_URI` from the environment and keep stdin open with `-i`.

```bash
docker pull ghcr.io/zoe-tek/postgres-workbench-mcp:0.5.0
docker run --rm -i -e DATABASE_URI ghcr.io/zoe-tek/postgres-workbench-mcp:0.5.0
```

#### Python

With Python 3.12 or later, install the package into an isolated tool environment using either command:

```bash
uv tool install 'postgres-workbench-mcp==0.5.0'
# Or, with pipx:
pipx install 'postgres-workbench-mcp==0.5.0'
```

Both `postgres-workbench-mcp` and `postgres-mcp` start the server. Run `postgres-workbench-mcp --help` to verify the installation.

#### Kubernetes

The [Deployment manifest](examples/kubernetes/deployment.yaml) runs one server connected to an existing PostgreSQL database. It listens on pod loopback. Administrators connect through Kubernetes port forwarding, using their existing cluster credentials. It creates no public endpoint. Limit permission to port-forward into this namespace to the intended administrators.

From the repository checkout, choose an existing namespace and supply a Secret named `postgres-workbench-mcp-db` with a `DATABASE_URI` key. If your secret manager already provisions it, skip the create command. Otherwise use a private file containing only the connection URI, without a trailing newline. Use a database hostname reachable from the pod.

```bash
NS=your-admin-namespace
kubectl -n "$NS" create secret generic postgres-workbench-mcp-db \
  --from-file=DATABASE_URI=/path/to/private/database-uri
kubectl -n "$NS" apply -f examples/kubernetes/deployment.yaml
kubectl -n "$NS" rollout status deployment/postgres-workbench-mcp
kubectl -n "$NS" port-forward --address 127.0.0.1 deployment/postgres-workbench-mcp 8000:8000
```

Keep the port-forward running and configure your MCP client for `http://127.0.0.1:8000/mcp`. For Codex CLI, run this in another terminal:

```bash
codex mcp add postgres-workbench --url http://127.0.0.1:8000/mcp
```

The readiness probe checks the HTTP listener. To verify database access, ask your client to call `execute_sql` with `SELECT 1 AS connected`. Anyone who can reach the forwarded port can use the configured database role.

### Configure Your AI Assistant

We provide full instructions for configuring Postgres Workbench MCP with Claude Desktop.
Many MCP clients have similar configuration files, you can adapt these steps to work with the client of your choice.

#### Claude Desktop Configuration

You will need to edit the Claude Desktop configuration file to add Postgres Workbench MCP.
The location of this file depends on your operating system:
- MacOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%/Claude/claude_desktop_config.json`

You can also use `Settings` menu item in Claude Desktop to locate the configuration file.

You will now edit the `mcpServers` section of the configuration file.

##### If you are using Docker

```json
{
  "mcpServers": {
    "postgres": {
      "command": "docker",
      "args": [
        "run",
        "-i",
        "--rm",
        "-e",
        "DATABASE_URI",
        "ghcr.io/zoe-tek/postgres-workbench-mcp:0.5.0",
        "--access-mode=restricted"
      ],
      "env": {
        "DATABASE_URI": "postgresql://username:password@localhost:5432/dbname"
      }
    }
  }
}
```

The Postgres Workbench MCP Docker image will automatically remap the hostname `localhost` to work from inside of the container.

- MacOS/Windows: Uses `host.docker.internal` automatically
- Linux: Uses `172.17.0.1` or the appropriate host address automatically

##### If you are using `uvx`

```json
{
  "mcpServers": {
    "postgres": {
      "command": "uvx",
      "args": [
        "--from",
        "postgres-workbench-mcp==0.5.0",
        "postgres-workbench-mcp",
        "--access-mode=restricted"
      ],
      "env": {
        "DATABASE_URI": "postgresql://username:password@localhost:5432/dbname"
      }
    }
  }
}
```


##### If you installed with pipx or uv tool install

```json
{
  "mcpServers": {
    "postgres": {
      "command": "postgres-workbench-mcp",
      "args": [
        "--access-mode=restricted"
      ],
      "env": {
        "DATABASE_URI": "postgresql://username:password@localhost:5432/dbname"
      }
    }
  }
}
```


##### Connection URI

Replace `postgresql://...` with your [Postgres database connection URI](https://www.postgresql.org/docs/current/libpq-connect.html#LIBPQ-CONNSTRING-URIS).


##### Access Mode

Postgres Workbench MCP supports multiple *access modes* to give you control over the operations that the AI agent can perform on the database:
- **Unrestricted Mode**: Allows full read/write access to modify data and schema. It is suitable for development environments.
- **Restricted Mode**: Limits operations to read-only transactions and imposes constraints on resource utilization (presently only execution time). It is suitable for production environments.

Restricted mode is the default. Pass `--access-mode=unrestricted` explicitly when the server should be able to write data or change schemas.


Restricted mode accepts `pg_catalog.pg_ls_archive_statusdir()` for WAL backlog checks. The database role needs permission to execute the function. Prefer the qualified spelling and keep untrusted schemas out of the role’s search path.

The pool sets the client encoding to UTF-8 on connection and after each reset. For SQL_ASCII databases, it sends UTF-8 bytes without conversion. Invalid UTF-8 bytes in results appear as `\xNN` in text or a replacement character in JSON.

#### Other MCP Clients

Many MCP clients have similar configuration files to Claude Desktop, and you can adapt the examples above to work with the client of your choice.

- If you are using Cursor, you can use navigate from the `Command Palette` to `Cursor Settings`, then open the `MCP` tab to access the configuration file.
- If you are using Windsurf, you can navigate to from the `Command Palette` to `Open Windsurf Settings Page` to access the configuration file.
- If you are using Goose run `goose configure`, then select `Add Extension`.
- If you are using Qodo Gen, open the Chat panel, click `Connect more tools`, click `+ Add new MCP`, then add the new configuration.

## SSE Transport

Besides stdio, Postgres Workbench MCP can serve MCP over HTTP, with either the SSE or the Streamable HTTP transport, which allows multiple MCP clients to share one server, possibly a remote server.
This section covers both:

| Transport | Option | Endpoint | Bind address and port options |
|---|---|---|---|
| [SSE](https://modelcontextprotocol.io/docs/concepts/transports#server-sent-events-sse) | `--transport=sse` | `/sse` | `--sse-host`, `--sse-port` |
| Streamable HTTP | `--transport=streamable-http` | `/mcp` | `--streamable-http-host`, `--streamable-http-port` |

Both listen on `localhost:8000` by default.

**These transports have no authentication by default.** Anyone who can connect to the port can call every tool.
With explicit unrestricted access that includes running arbitrary SQL, including writes and DDL.
Read [Security](#security) before making the port reachable from other machines.

For example, with Docker run:

```bash
docker run -p 127.0.0.1:8000:8000 \
  -e DATABASE_URI=postgresql://username:password@localhost:5432/dbname \
  ghcr.io/zoe-tek/postgres-workbench-mcp:0.5.0 --access-mode=restricted --transport=sse
```

The image's entrypoint adds `--sse-host=0.0.0.0` for the SSE transport, so the server listens on all interfaces inside the container and can be reached through the published port.
`-p 127.0.0.1:8000:8000` tells Docker to publish the port on the host's loopback interface only; a plain `-p 8000:8000` publishes it on every interface of the host.
The entrypoint does not do this for Streamable HTTP: in Docker, pass `--streamable-http-host=0.0.0.0` yourself.

Then update your MCP client configuration to call the MCP server.
For example, in Cursor's `mcp.json` or Cline's `cline_mcp_settings.json` you can put:

```json
{
    "mcpServers": {
        "postgres": {
            "type": "sse",
            "url": "http://localhost:8000/sse"
        }
    }
}
```

For Windsurf, the format in `mcp_config.json` is slightly different:

```json
{
    "mcpServers": {
        "postgres": {
            "type": "sse",
            "serverUrl": "http://localhost:8000/sse"
        }
    }
}
```

For Streamable HTTP, point your client at `http://localhost:8000/mcp` instead; how to select that transport differs between clients.

### HTTP authentication

For SSE and Streamable HTTP, choose at most one option below. The server rejects either option on stdio, conflicting options and unreadable or invalid configuration at startup. With neither option, existing unauthenticated deployments continue to work.

Use TLS at a trusted reverse proxy for remote clients. Forward the Authorization header on **every** request, including SSE message posts. Keep the backend private and add the public hostname to `--allowed-hosts` if the proxy forwards it. All authorized clients share the configured database role and access mode. Prefer `--access-mode=restricted`.

#### Shared bearer token

Generate a random token outside the checkout and mount the file read-only for the server user.

```sh
(umask 077 && openssl rand -hex 32 > /run/secrets/postgres-mcp-token)
postgres-workbench-mcp --transport=streamable-http --access-mode=restricted --auth-token-file=/run/secrets/postgres-mcp-token
```

Configure the client to send `Authorization: Bearer <token>`. The file must contain one bearer token of at least 32 characters. Anyone holding it has the same access. Restart after rotation.

#### OAuth resource server

Start with `--transport=streamable-http --access-mode=restricted --oauth-config=/etc/postgres-mcp/oauth.json`. An example configuration follows.

```json
{
  "issuer": "https://id.example.org",
  "resource": "https://db.example.org/mcp",
  "jwks_file": "issuer-public-keys.json",
  "required_scope": "postgres-mcp"
}
```

Configure an external OAuth authorization server to issue RS256 signed JWT access tokens with type `at+jwt`, a signing key ID, issuer, resource audience, subject, client ID, JWT ID, issue and expiry times, and the required space-delimited scope. Use the public endpoint as the resource (for SSE, use its public `/sse` URL). The MCP server advertises protected resource metadata in its 401 challenge. Forward the corresponding `/.well-known/oauth-protected-resource/...` path through the proxy. The external issuer handles client sign-in and token issuance.

Obtain the issuer's public JWKS through a trusted channel. Relative paths resolve beside the configuration file. Keys are loaded at startup. Refresh the file and restart during key rotation. Verification is offline, so use short-lived tokens and plan for revocation. Existing open streams can continue until disconnected.

### Security

See the [security policy](SECURITY.md) to report a suspected vulnerability privately.

Without either authentication option, both network transports allow unauthenticated access.
Any process that can open a TCP connection to the port can use the server with the database role from your connection URI: in unrestricted mode it can run arbitrary SQL, and in restricted mode it can still read any data that role can read.

- **Keep the port on loopback.** Outside Docker, keep the default `localhost` bind address.
  With Docker, publish with `-p 127.0.0.1:8000:8000`.
  This limits only the host-side publish: the server still listens on `0.0.0.0` inside the container, so other containers on the same Docker network can connect to it directly.
- **For access from other machines**, put the server behind a reverse proxy that authenticates clients, or reach it over a VPN or SSH tunnel. Do not publish it directly on a public or shared network.
- **Use restricted mode** (`--access-mode=restricted`) unless the agent needs to write, so that a client can only run read-only SQL.
- **Use a least-privilege database role** in the connection URI, so the server can only reach the data it needs.

When an unauthenticated SSE or Streamable HTTP transport listens on an address other than loopback (`localhost`, `127.0.0.0/8` or `::1`), the server logs a startup warning that the port has no authentication.
Inside Docker this warning appears even when the port is published on `127.0.0.1` only, because the server listens on `0.0.0.0` in the container and cannot see how Docker publishes the port.
It also appears when `--allowed-hosts` is given, since allowing Host headers does not limit who can connect.

### Allowed Host headers (HTTP 421)

The server checks the `Host` header of every SSE and Streamable HTTP request, whatever address it is bound to, including `0.0.0.0` in Docker.
A request whose `Host` header is not on the allowed list gets HTTP 421 with the body `Invalid Host header`, which some MCP clients and gateways report only as a generic connection failure such as "server not reachable".
(The MCP SDK calls this DNS rebinding protection; it stops a web page in your browser from reaching a local server.)

By default the list holds `localhost`, `127.0.0.1` and `[::1]`, each with a port: `Host: localhost:8000` is accepted, but `Host: localhost` without a port is not.
A client that connects to `http://localhost:8000/sse` therefore works, while one that uses any other name gets 421: for example a Docker Compose service name, `host.docker.internal`, or a public domain that a reverse proxy forwards as the `Host` header.

To accept other names, add them with `--allowed-hosts`, as a comma-separated list (the option may be repeated):

| Entry | Accepts |
|---|---|
| `NAME` | `NAME` with or without a port, e.g. `mcp.example.com` and `mcp.example.com:443` |
| `NAME:PORT` | `NAME` with exactly that port only |
| `NAME:*` | `NAME` with any port, but not without one |

- `NAME` is a host name, an IPv4 address, or an IPv6 address in brackets such as `[fe80::1]`. Addresses are matched as written, so write an IPv6 address the way clients send it (normally the compressed form, `[fe80::1]` rather than `[fe80:0:0:0:0:0:0:1]`).
- Entries are added to the localhost defaults; they never replace them.
- Hostnames are compared case-insensitively. Port restrictions still apply.
- The server exits with a usage error (status 2) naming the entry if an entry is empty, contains a wildcard other than the `:*` port (`*`, `*.example.com`), is a URL or path (`http://mcp.example.com`, `mcp.example.com/mcp`), is an IPv6 address without brackets, has a port outside 1-65535, or is not a valid name (for example it contains spaces, `..`, or a leading or trailing dot).
- At startup the server logs the full list, e.g. `Accepting Host headers: 127.0.0.1:*, localhost:*, [::1]:*, mcp.example.com, mcp.example.com:*`.
- `--allowed-hosts` only applies to the SSE and Streamable HTTP transports; with stdio it is ignored with a warning.
- There is no environment variable for this setting and no option to turn the check off.
- Allowed `Origin` headers do not change: a request that carries an `Origin` header must come from `http://localhost:<port>`, `http://127.0.0.1:<port>` or `http://[::1]:<port>`, or it gets HTTP 403. Non-browser MCP clients normally send no `Origin` header.

For example, in Docker Compose, where another container connects to the server as `http://postgres-mcp-server:8000/sse`:

```yaml
services:
  postgres-mcp-server:
    image: ghcr.io/zoe-tek/postgres-workbench-mcp:0.5.0
    environment:
      DATABASE_URI: postgresql://username:password@db:5432/dbname
    command: ["--access-mode=restricted", "--transport=sse", "--allowed-hosts=postgres-mcp-server"]
```

The image's entrypoint adds `--sse-host=0.0.0.0`, so the server listens on the container's network interface.
No `ports:` entry is needed for this: containers on the same Compose network connect to the container's port directly, and every one of them can use the server without authentication.

Behind a reverse proxy that serves `https://mcp.example.com` and forwards the public name as the `Host` header, start the server with `--allowed-hosts=mcp.example.com`, which accepts both `Host: mcp.example.com` and `Host: mcp.example.com:443`.
If you cannot list the names clients use, configure the proxy to send a `Host` header the server already accepts instead, e.g. `proxy_set_header Host localhost:8000;` in nginx.

Allowing a name only changes which `Host` headers the server accepts.
It does not authenticate clients and does not change who can connect: any client can send any `Host` header, including an allowed one.
See [Security](#security).

## Postgres Extension Installation (Optional)

To enable index tuning and comprehensive performance analysis you need to load the `pg_stat_statements` and `hypopg` extensions on your database.

- The `pg_stat_statements` extension allows Postgres Workbench MCP to analyze query execution statistics.
For example, this allows it to understand which queries are running slow or consuming significant resources.
- The `hypopg` extension allows Postgres Workbench MCP to simulate the behavior of the Postgres query planner after adding indexes.

### Installing extensions on AWS RDS, Azure SQL, or Google Cloud SQL

If your Postgres database is running on a cloud provider managed service, the `pg_stat_statements` and `hypopg` extensions should already be available on the system.
In this case, you can just run `CREATE EXTENSION` commands using a role with sufficient privileges:

```sql
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
CREATE EXTENSION IF NOT EXISTS hypopg;
```

### Installing extensions on self-managed Postgres

If you are managing your own Postgres installation, you may need to do additional work.
Before loading the `pg_stat_statements` extension you must ensure that it is listed in the `shared_preload_libraries` in the Postgres configuration file.
The `hypopg` extension may also require additional system-level installation (e.g., via your package manager) because it does not always ship with Postgres.

## Usage Examples

### Get Database Health Overview

Ask:
> Check the health of my database and identify any issues.

### Analyze Slow Queries

Ask:
> What are the slowest queries in my database? And how can I speed them up?

### Get Recommendations On How To Speed Things Up

Ask:
> My app is slow. How can I make it faster?

### Generate Index Recommendations

Ask:
> Analyze my database workload and suggest indexes to improve performance.

### Optimize a Specific Query

Ask:
> Help me optimize this query: SELECT \* FROM orders JOIN customers ON orders.customer_id = customers.id WHERE orders.created_at > '2023-01-01';

## MCP Server API

The [MCP standard](https://modelcontextprotocol.io/) defines various types of endpoints: Tools, Resources, Prompts, and others.

Postgres Workbench MCP provides functionality via [MCP tools](https://modelcontextprotocol.io/docs/concepts/tools) alone.
We chose this approach because the [MCP client ecosystem](https://modelcontextprotocol.io/clients) has widespread support for MCP tools.
This contrasts with the approach of other Postgres MCP servers, including the [Reference Postgres MCP Server](https://github.com/modelcontextprotocol/servers-archived/tree/main/src/postgres), which use [MCP resources](https://modelcontextprotocol.io/docs/concepts/resources) to expose schema information.


Postgres Workbench MCP Tools:

| Tool Name | Description |
|-----------|-------------|
| `list_schemas` | Lists all database schemas available in the PostgreSQL instance. |
| `list_objects` | Lists database objects (tables, views, sequences, extensions) within a specified schema. |
| `get_object_details` | Provides information about a specific database object, for example, a table's columns, constraints, and indexes. |
| `execute_sql` | Executes SQL statements on the database, with read-only limitations when connected in restricted mode. |
| `explain_query` | Gets the execution plan for a SQL query describing how PostgreSQL will process it and exposing the query planner's cost model. Can be invoked with hypothetical indexes to simulate the behavior after adding indexes. |
| `get_top_queries` | Reports the slowest SQL queries based on total execution time using `pg_stat_statements` data. |
| `analyze_workload_indexes` | Identifies resource-intensive queries in the database workload and recommends indexes for them. |
| `analyze_query_indexes` | Analyzes up to 10 supplied SQL queries and recommends indexes for them. |
| `analyze_db_health` | Performs comprehensive health checks including: buffer cache hit rates, connection health, constraint validation, index health (duplicate/unused/invalid), sequence limits, and vacuum health. |


`explain_query` accepts one SQL statement. Pass each SELECT separately to `analyze_query_indexes`. Top-query rankings, resource shares and workload recommendations use the connected database only. This filter does not restrict what the database role can read through `execute_sql`.

Restricted mode checks qualified references against the PostgreSQL function catalog. This can add a read-only lookup and reject real columns whose names match functions. Where unambiguous, select such a column without a qualifier. Use a least-privilege role and trusted schemas; SQL validation does not replace database permissions.

## Related Projects

**Postgres MCP Servers**
- [Query MCP](https://github.com/alexander-zuev/supabase-mcp-server). An MCP server for Supabase Postgres with a three-tier safety architecture and Supabase management API support.
- [PG-MCP](https://github.com/stuzero/pg-mcp-server). An MCP server for PostgreSQL with flexible connection options, explain plans, extension context, and more.
- [Reference PostgreSQL MCP Server](https://github.com/modelcontextprotocol/servers-archived/tree/main/src/postgres). A simple MCP Server implementation exposing schema information as MCP resources and executing read-only queries.
- [Supabase Postgres MCP Server](https://github.com/supabase-community/supabase-mcp). This MCP Server provides Supabase management features and is actively maintained by the Supabase community.
- [Nile MCP Server](https://github.com/niledatabase/nile-mcp-server). An MCP server providing access to the management API for the Nile's multi-tenant Postgres service.
- [Neon MCP Server](https://github.com/neondatabase-labs/mcp-server-neon). An MCP server providing access to the management API for Neon's serverless Postgres service.
- [Wren MCP Server](https://github.com/Canner/wren-engine). Provides a semantic engine powering business intelligence for Postgres and other databases.

**DBA Tools (including commercial offerings)**
- [Aiven Database Optimizer](https://aiven.io/solutions/aiven-ai-database-optimizer). A tool that provides holistic database workload analysis, query optimizations, and other performance improvements.
- [dba.ai](https://www.dba.ai/). An AI-powered database administration assistant that integrates with GitHub to resolve code issues.
- [pgAnalyze](https://pganalyze.com/). A comprehensive monitoring and analytics platform for identifying performance bottlenecks, optimizing queries, and real-time alerting.
- [Postgres.ai](https://postgres.ai/). An interactive chat experience combining an extensive Postgres knowledge base and GPT-4.
- [Xata Agent](https://github.com/xataio/agent). An open-source AI agent that automatically monitors database health, diagnoses issues, and provides recommendations using LLM-powered reasoning and playbooks.

**Postgres Utilities**
- [Dexter](https://github.com/DexterDB/dexter). A tool for generating and testing hypothetical indexes on PostgreSQL.
- [PgHero](https://github.com/ankane/pghero). A performance dashboard for Postgres, with recommendations.
Postgres Workbench MCP incorporates health checks from PgHero.
- [PgTune](https://github.com/le0pard/pgtune?tab=readme-ov-file). Heuristics for tuning Postgres configuration.

## Frequently Asked Questions

*How is Postgres Workbench MCP different from other Postgres MCP servers?*
There are many MCP servers allow an AI agent to run queries against a Postgres database.
Postgres Workbench MCP does that too, but also adds tools for understanding and improving the performance of your Postgres database.
For example, it implements a version of the [Anytime Algorithm of Database Tuning Advisor for Microsoft SQL Server](https://www.microsoft.com/en-us/research/wp-content/uploads/2020/06/Anytime-Algorithm-of-Database-Tuning-Advisor-for-Microsoft-SQL-Server.pdf), a modern industrial-strength algorithm for automatic index tuning.

| Postgres Workbench MCP | Other Postgres MCP Servers |
|--------------|----------------------------|
| ✅ Deterministic database health checks | ❌ Unrepeatable LLM-generated health queries |
| ✅ Principled indexing search strategies | ❌ Gen-AI guesses at indexing improvements |
| ✅ Workload analysis to find top problems | ❌ Inconsistent problem analysis |
| ✅ Simulates performance improvements | ❌ Try it yourself and see if it works |

Postgres Workbench MCP complements generative AI by adding deterministic tools and classical optimization algorithms
The combination is both reliable and flexible.


*Why are MCP tools needed when the LLM can reason, generate SQL, etc?*
LLMs are invaluable for tasks that involve ambiguity, reasoning, or natural language.
When compared to procedural code, however, they can be slow, expensive, non-deterministic, and sometimes produce unreliable results.
In the case of database tuning, we have well established algorithms, developed over decades, that are proven to work.
Postgres Workbench MCP lets you combine the best of both worlds by pairing LLMs with classical optimization algorithms and other procedural tools.

*How do you test Postgres Workbench MCP?*
Release CI runs the test suite against each supported PostgreSQL version, including the index advisor tests. Native amd64 and arm64 runners exercise the Docker image with an MCP client and a disposable database.

*What Postgres versions are supported?*
PostgreSQL 15–19 are supported and tested. PostgreSQL 14 and earlier are outside the support policy.

*Who created this project?*
Crystal DBA created the upstream project. Postgres Workbench MCP is maintained independently.

Suggest changes by opening an [issue](https://github.com/zoe-tek/postgres-workbench-mcp/issues) or a [pull request](https://github.com/zoe-tek/postgres-workbench-mcp/pulls).

## Technical Notes

This section includes a high-level overview technical considerations that influenced the design of Postgres Workbench MCP.

### Index Tuning

Developers know that missing indexes are one of the most common causes of database performance issues.
Indexes provide access methods that allow Postgres to quickly locate data that is required to execute a query.
When tables are small, indexes make little difference, but as the size of the data grows, the difference in algorithmic complexity between a table scan and an index lookup becomes significant (typically *O*(*n*) vs *O*(*log* *n*), potentially more if joins on multiple tables are involved).

Generating suggested indexes in Postgres Workbench MCP proceeds in several stages:

1. *Identify SQL queries in need of tuning*.
    If you know you are having a problem with a specific SQL query you can provide it.
    Postgres Workbench MCP can also analyze the workload to identify index tuning targets.
    To do this, it relies on the `pg_stat_statements` extension, which records the runtime and resource consumption of each query.

    A query is a candidate for index tuning if it is a top resource consumer, either on a per-execution basis or in aggregate.
    At present, we use execution time as a proxy for cumulative resource consumption, but it may also make sense to look at specifics resources, e.g., the number of blocks accessed or the number of blocks read from disk.
    The `analyze_workload_indexes` tool focuses on slow queries, using the mean time per execution with thresholds for execution count and mean execution time.
    Agents may also call `get_top_queries`, which accepts a parameter for mean vs. total execution time, then pass these queries `analyze_query_indexes` to get index recommendations.

    Sophisticated index tuning systems use "workload compression" to produce a representative subset of queries that reflects the characteristics of the workload as a whole, reducing the problem for downstream algorithms.
    Postgres Workbench MCP performs a limited form of workload compression by normalizing queries so that those generated from the same template appear as one.
    For recorded workloads, the advisor weights queries by call count multiplied by average execution time. Queries supplied without those statistics receive equal weight.

2. *Generate candidate indexes*
    Once we have a list of SQL queries that we want to improve through indexing, we generate a list of indexes that we might want to add.
    To do this, we parse the SQL and identify any columns used in filters, joins, grouping, or sorting.

    To generate all possible indexes we need to consider combinations of these columns, because Postgres supports [multicolumn indexes](https://www.postgresql.org/docs/current/indexes-multicolumn.html).
    The default advisor considers one ordering per column combination: filter columns first, then other columns, sorted by name within each group. This limits the search and can miss a better ordering.

3. *Search for a useful index configuration*.
    The default advisor balances estimated planner cost against storage. Its greedy search does not guarantee the best combination.
    We estimate the performance improvement by using the "what if?" capabilities provided by the `hypopg` extension.
    This simulates how the Postgres query optimizer will execute a query after the addition of indexes, and reports changes based on the actual Postgres cost model.

    One challenge is that generating query plans generally requires knowledge of the specific parameter values used in the query.
    Query normalization, which is necessary to reduce the queries under consideration, removes parameter constants.
    Parameter values provided via bind variables are similarly not available to us.

    To address this problem, we produce realistic constants that we can provide as parameters by sampling from the table statistics.
    In version 16, Postgres added [generic explain plan functionality](https://www.postgresql.org/docs/current/sql-explain.html), but it has limitations, for example around `LIKE` clauses, which our implementation does not have.

    Search strategy is critical because evaluating all possible index combinations feasible only in simple situations.
    This is what most sets apart various indexing approaches.
    Adapting the approach of Microsoft's Anytime algorithm, we employ a greedy search strategy, i.e., find the best one-index solution, then find the best index to add to that to produce a two-index solution.
    Our search terminates when the time budget is exhausted or when a round of exploration fails to produce any gains above the minimum improvement threshold of 10%.

4. *Cost-benefit analysis*.
    When posed with two indexing alternatives, one which produces better performance and one which requires more space, how do we decide which to choose?
    Traditionally, index advisors ask for a storage budget and optimize performance with respect to that storage budget.
    The default advisor uses HypoPG size estimates when available and falls back to table and column statistics. If statistics are missing, ask your database administrator to check whether the table needs `ANALYZE`.

    The budget applies to the combined estimated size of the proposed indexes, not a guaranteed limit on disk usage. The score also accounts for the base size of the tables. Physical sizes can differ, for example because of B-tree deduplication. Deduplication-aware scoring and a second search after an empty result are test-only experiments.

    We frame this as the problem of selecting a point along the [Pareto front](https://en.wikipedia.org/wiki/Pareto_front)—the set of choices for which improving one quality metric necessarily worsens another.
    In an ideal world, we might want to assess the cost of the storage and the benefit of improved performance in monetary terms.
    However, there is a simpler and more practical approach: to look at the changes in relative terms.
    Most people would agree that a 100x performance improvement is worth it, even if the storage cost is 2x.
    In our implementation, we use a configurable parameter to set this threshold.
    By default, we require the change in the log (base 10) of the performance improvement to be 2x the difference in the log of the space cost.
    This works out to allowing a maximum 10x increase in space for a 100x performance improvement.

Our implementation is most closely related to the [Anytime Algorithm](https://www.microsoft.com/en-us/research/wp-content/uploads/2020/06/Anytime-Algorithm-of-Database-Tuning-Advisor-for-Microsoft-SQL-Server.pdf) found in Microsoft SQL Server.
Compared to [Dexter](https://github.com/ankane/dexter/), an automatic indexing tool for Postgres, we search a larger space and use different heuristics.
This allows us to generate better solutions at the cost of longer runtime.

We also show the work done in each round of the search, including a comparison of the query plans before and after the addition of each index.
This give the LLM additional context that it can use when responding to the indexing recommendations.

### Experimental: Index Tuning by LLM

Postgres Workbench MCP includes an experimental index tuning feature based on [Optimization by LLM](https://arxiv.org/abs/2309.03409).
Instead of using heuristics to explore possible index configurations, we provide the database schema and query plans to an LLM and ask it to propose index configurations.
We then use `hypopg` to predict performance with the proposed indexes, then feed those results back into the LLM to produce a new set of suggestions.
We repeat this process until multiple rounds of iteration produce no further improvements.

The optional LLM advisor requests `gpt-5.4-mini`. Check that your configured endpoint supports this model before opting in.
Like traditional search-based approaches, it relies on the accuracy of the `hypopg` performance predictions.

Both index tools default to `method="dta"`, which uses PostgreSQL and HypoPG locally. This works with a local model in Codex. To allow the experimental advisor, start the MCP server with `--enable-llm-advisor` and supply `OPENAI_API_KEY` to the server. Only calls that explicitly request `method="llm"` then send SQL text, query plans, index definitions and tuning history to the server’s configured OpenAI endpoint. SQL text and plans can contain sensitive values. The advisor uses its own connection independently of the model selected in Codex.


### Database Health

Database health checks identify tuning opportunities and maintenance needs before they lead to critical issues.
In the present release, Postgres Workbench MCP adapts the database health checks directly from [PgHero](https://github.com/ankane/pghero).
We are working to fully validate these checks and may extend them in the future.

- *Index Health*. Looks for unused indexes, duplicate indexes, and indexes that are bloated. Bloated indexes make inefficient use of database pages.
  Postgres autovacuum cleans up index entries pointing to dead tuples, and marks the entries as reusable. However, it does not compact the index pages and, eventually, index pages may contain few live tuple references.
- *Buffer Cache Hit Rate*. Measures the proportion of database reads that are served from the buffer cache instead of disk.
  A low buffer cache hit rate must be investigated as it is often not cost-optimal and leads to degraded application performance.
- *Connection Health*. Checks the number of connections to the database and reports on their utilization.
  The biggest risk is running out of connections, but a high number of idle or blocked connections can also indicate issues.
- *Vacuum Health*. Vacuum is important for many reasons.
  A critical one is preventing transaction id wraparound, which can cause the database to stop accepting writes.
  The Postgres multi-version concurrency control (MVCC) mechanism requires a unique transaction id for each transaction.
  However, because Postgres uses a 32-bit signed integer for transaction ids, it needs to reuse transaction ids after after a maximum of 2 billion transactions.
  To do this it "freezes" the transaction ids of historical transactions, setting them all to a special value that indicates distant past.
  When records first go to disk, they are written visibility for a range of transaction ids.
  Before re-using these transaction ids, Postgres must update any on-disk records, "freezing" them to remove the references to the transaction ids to be reused.
  This check looks for tables that require vacuuming to prevent transaction id wraparound.
- *Replication Health*. Checks replication health by monitoring lag between primary and replicas, verifying replication status, and tracking usage of replication slots.
- *Constraint Health*. During normal operation, Postgres rejects any transactions that would cause a constraint violation.
  However, invalid constraints may occur after loading data or in recovery scenarios. This check looks for any invalid constraints.
- *Sequence Health*. Checks for sequences approaching exhaustion. If permissions prevent a read, the report marks the check incomplete and still reports warnings for readable sequences.


### Postgres Client Library

Postgres Workbench MCP uses [psycopg3](https://www.psycopg.org/) to connect to Postgres using asynchronous I/O.
Under the hood, psycopg3 uses the [libpq](https://www.postgresql.org/docs/current/libpq.html) library to connect to Postgres, providing access to the full Postgres feature set and an underlying implementation fully supported by the Postgres community.

Some other Python-based MCP servers use [asyncpg](https://github.com/MagicStack/asyncpg), which may simplify installation by eliminating the `libpq` dependency.
Asyncpg is also probably [faster](https://fernandoarteaga.dev/blog/psycopg-vs-asyncpg/) than psycopg3, but we have not validated this ourselves.
[Older benchmarks](https://gistpreview.github.io/?0ed296e93523831ea0918d42dd1258c2) report a larger performance gap, suggesting that the newer psycopg3 has closed the gap as it matures.

Balancing these considerations, we selected `psycopg3` over `asyncpg`.
We remain open to revising this decision in the future.


### Connection Configuration

Like the [Reference PostgreSQL MCP Server](https://github.com/modelcontextprotocol/servers-archived/tree/main/src/postgres), Postgres Workbench MCP takes Postgres connection information at startup.
This is convenient for users who always connect to the same database but can be cumbersome when users switch databases.

An alternative approach, taken by [PG-MCP](https://github.com/stuzero/pg-mcp-server), is provide connection details via MCP tool calls at the time of use.
This is more convenient for users who switch databases, and allows a single MCP server to simultaneously support multiple end-users.

There must be a better approach than either of these.
Both have security weaknesses—few MCP clients store the MCP server configuration securely (an exception is Goose), and credentials provided via MCP tools are passed through the LLM and stored in the chat history.
Both also have usability issues in some scenarios.


### Schema Information

The purpose of the schema information tool is to provide the calling AI agent with the information it needs to generate correct and performant SQL.
For example, suppose a user asks, "How many flights took off from San Francisco and landed in Paris during the past year?"
The AI agent needs to find the table that stores the flights, the columns that store the origin and destinations, and perhaps a table that maps between airport codes and airport locations.


*Why provide schema information tools when LLMs are generally capable of generating the SQL to retrieve this information from Postgres directly?*

Our experience using Claude indicates that the calling LLM is very good at generating SQL to explore the Postgres schema by querying the [Postgres system catalog](https://www.postgresql.org/docs/current/catalogs.html) and the [information schema](https://www.postgresql.org/docs/current/information-schema.html) (an ANSI-standardized database metadata view).
However, we do not know whether other LLMs do so as reliably and capably.

*Would it be better to provide schema information using [MCP resources](https://modelcontextprotocol.io/docs/concepts/resources) rather than [MCP tools](https://modelcontextprotocol.io/docs/concepts/tools)?*

The [Reference PostgreSQL MCP Server](https://github.com/modelcontextprotocol/servers-archived/tree/main/src/postgres) uses resources to expose schema information rather than tools.
Navigating resources is similar to navigating a file system, so this approach is natural in many ways.
However, resource support is less widespread than tool support in the MCP client ecosystem (see [example clients](https://modelcontextprotocol.io/clients)).
In addition, while the MCP standard says that resources can be accessed by either AI agents or end-user humans, some clients only support human navigation of the resource tree.


### Protected SQL Execution

AI amplifies longstanding challenges of protecting databases from a range of threats, ranging from simple mistakes to sophisticated attacks by malicious actors.
Whether the threat is accidental or malicious, a similar security framework applies, with aims that fall into three categories: confidentiality, integrity, and availability.
The familiar tension between convenience and safety is also evident and pronounced.

Postgres Workbench MCP's protected SQL execution mode focuses on integrity.
In the context of MCP, we are most concerned with LLM-generated SQL causing damage—for example, unintended data modification or deletion, or other changes that might circumvent an organization's change management process.

The simplest way to provide integrity is to ensure that all SQL executed against the database is read-only.
One way to do this is by creating a database user with read-only access permissions.
While this is a good approach, many find this cumbersome in practice.
Postgres does not provide a way to place a connection or session into read-only mode, so Postgres Workbench MCP uses a more complex approach to ensure read-only SQL execution on top of a read-write connection.

Postgres provides a read-only transaction mode that prevents data and schema modifications.
Like the [Reference PostgreSQL MCP Server](https://github.com/modelcontextprotocol/servers-archived/tree/main/src/postgres), we use read-only transactions to provide protected SQL execution.

To make this mechanism robust, we need to ensure that the SQL does not somehow circumvent the read-only transaction mode, say by issuing a `COMMIT` or `ROLLBACK` statement and then beginning a new transaction.

For example, the LLM can circumvent the read-only transaction mode by issuing a `ROLLBACK` statement and then beginning a new transaction.
For example:
```sql
ROLLBACK; DROP TABLE users;
```

To prevent cases like this, we parse the SQL before execution using the [pglast](https://pglast.readthedocs.io/) library.
We reject any SQL that contains `commit` or `rollback` statements.
Helpfully, the popular Postgres stored procedure languages, including PL/pgSQL and PL/Python, do not allow for `COMMIT` or `ROLLBACK` statements.
If you have unsafe stored procedure languages enabled on your database, then our read-only protections could be circumvented.

Run the server for a trusted administrator or a group of administrators who may all access the same data. Every client uses the configured PostgreSQL role. Grant that role read access only to the schemas and tables those administrators need.

Restricted mode is the default. It validates SQL against an allowlist and runs queries in read-only transactions with a 30-second statement timeout. Enable `--access-mode=unrestricted` only when administrators need the write privileges granted to the database role.

For local access, use stdio. For HTTP access, the Kubernetes example uses administrator port forwarding. A shared network endpoint requires authentication, TLS and controls that prevent direct access to the backend.

## Postgres Workbench MCP Development

The instructions below are for developers who want to work on Postgres Workbench MCP, or users who prefer to install Postgres Workbench MCP from source.

Contributors and AI agents should read the [product specification](SPEC.md) first: it states what the project promises, what is in scope, and the known gaps.

### Local Development Setup

1. **Install uv**:

   ```bash
   curl -sSL https://astral.sh/uv/install.sh | sh
   ```

2. **Clone the repository**:

   ```bash
   git clone https://github.com/zoe-tek/postgres-workbench-mcp.git
   cd postgres-workbench-mcp
   ```

3. **Install dependencies**:

   ```bash
   uv sync --locked
   ```

4. **Run the server**:
   ```bash
   uv run postgres-mcp "postgres://user:password@localhost:5432/dbname"
   ```

### Release verification and publication

Pull requests, including README-only changes, and pushes to `main` run lint and the fast PostgreSQL 15 and 19 tests without the slow index advisor suite. The `postgres-mcp-ci` check reports their combined result. Marking a draft ready for review runs these checks again.

A push to a `release/**` branch rehearses the release using PostgreSQL 15, 16, 17, 18, and 19, including the index advisor tests. A manual CI run also performs this rehearsal. After lint, the dependency audit, and the full matrix succeed, CI builds a wheel and source distribution and tests the wheel in a fresh environment. Native amd64 and arm64 jobs each build one image, run the Docker integration tests against its digest, scan it, and retain a CycloneDX SBOM and vulnerability report. The rehearsal assembles the multi-platform index in a temporary registry. The resulting OCI archive, index, checksums, and Python distributions are available as workflow artifacts.

Rehearsals never publish. The `release-manifest` artifact binds the tested image archive, index and Python distributions to the repository, commit, run and version. Compare it with the artifacts and test reports for that run before approving publication. A new build is not guaranteed to be byte-identical to a rehearsal.

Publication requires a new `v` tag matching the package version on the current signed `main` commit with successful push CI. Keep tag creation blocked until a release is authorized. Confirm GHCR Actions write access and the PyPI trusted publisher (`zoe-tek/postgres-workbench-mcp`, `build.yml`, environment `pypi`) first. The `release-approval` environment gates both publishers. After separate environment reviews, GHCR receives the verified index and PyPI receives the verified distributions without rebuilding. If either fails, check registry state and the retained manifest before retrying any failed job; never move a tag or replace a published version.
