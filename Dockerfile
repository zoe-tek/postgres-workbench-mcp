FROM python:3.12-alpine3.25 AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.15 /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-install-project --no-dev
COPY LICENSE README.md ./
COPY src/postgres_mcp/ src/postgres_mcp/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

FROM python:3.12-alpine3.25
RUN apk upgrade --no-cache && apk add --no-cache bash iputils-ping \
    && addgroup -S app && adduser -S -G app app \
    && python -m pip uninstall -y pip
COPY --from=builder /app/.venv /app/.venv
COPY --chmod=755 docker-entrypoint.sh /app/docker-entrypoint.sh
ENV PATH="/app/.venv/bin:$PATH"
LABEL org.opencontainers.image.description="Postgres Workbench MCP" \
      org.opencontainers.image.source="https://github.com/zoe-tek/postgres-workbench-mcp" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.vendor="zoe-tek" \
      org.opencontainers.image.url="https://github.com/zoe-tek/postgres-workbench-mcp"
USER app
EXPOSE 8000
ENTRYPOINT ["/app/docker-entrypoint.sh", "postgres-mcp"]
