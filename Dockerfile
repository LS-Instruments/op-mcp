# syntax=docker/dockerfile:1
#
# The OpenProject MCP server as a network (HTTP) service.
#
#   docker build -t op-mcp .
#   docker run -p 8000:8000 -e OPENPROJECT_URL=... -e OPENPROJECT_API_KEY=... \
#     -e MCP_API_KEYS=key1:Alice op-mcp
#
# Clients connect to http://<host>:8000/mcp with "Authorization: Bearer key1".
# GET /health is the liveness probe (no key needed). See README.md, "Docker".

# Python and uv are pinned; the dependencies come from uv.lock. The Python
# minor version is the one in .python-version (tests/test_python_version.py).
ARG PYTHON_IMAGE=python:3.14.10-slim-trixie
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.11.24

FROM ${UV_IMAGE} AS uv

# --- build: resolve the locked dependencies and install the package into a venv
FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/op-mcp \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
WORKDIR /src
# Dependencies first, in their own layer: rebuilt only when the lockfile changes.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --locked --no-dev --no-install-project
COPY . .
# The package itself, as a regular (non-editable) install: the runtime image
# needs only the venv, not the sources.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

# --- runtime: the venv and a non-root user, nothing else
FROM ${PYTHON_IMAGE}
LABEL org.opencontainers.image.title="op-mcp" \
      org.opencontainers.image.description="OpenProject MCP server (HTTP transport)" \
      org.opencontainers.image.source="https://github.com/LS-Instruments/op-mcp" \
      org.opencontainers.image.licenses="MIT"
# A fixed numeric UID, so platforms that require a non-root user
# (e.g. Kubernetes runAsNonRoot) can verify it.
RUN groupadd --system --gid 10001 op-mcp \
 && useradd --system --uid 10001 --gid op-mcp --no-create-home \
      --home-dir /nonexistent --shell /usr/sbin/nologin op-mcp
COPY --from=build /opt/op-mcp /opt/op-mcp
ENV PATH=/opt/op-mcp/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    MCP_HTTP_HOST=0.0.0.0 \
    MCP_HTTP_PORT=8000
# op-mcp reads a .env from the working directory if one is mounted here;
# passing settings as environment variables (-e / --env-file) is simpler.
WORKDIR /app
USER 10001:10001
EXPOSE 8000
# Liveness only: does not contact OpenProject (see openproject_mcp/health.py).
# Follows MCP_HTTP_PORT, so change the port with that variable, not --port.
# Ignores http_proxy & co. (ProxyHandler({})): the probe is local, and a
# corporate proxy set in the container must not make a working server unhealthy.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request as u; u.build_opener(u.ProxyHandler({})).open('http://127.0.0.1:' + os.environ.get('MCP_HTTP_PORT', '8000') + '/health', timeout=4)"]
ENTRYPOINT ["op-mcp"]
CMD ["--transport", "http"]
