# syntax=docker/dockerfile:1
#
# The OpenProject MCP server as a network (HTTP) service.
#
#   docker build -t op-mcp .
#   docker run -p 8000:8000 -e OPENPROJECT_URL=... -e OPENPROJECT_API_KEY=... \
#     -e MCP_API_KEYS=key1:Alice op-mcp
#
# Clients connect to http://<host>:8000/mcp with "Authorization: Bearer key1".
# GET /health is the liveness probe (no key needed). See docs/http-server.md, "Docker".

# Python and uv are pinned by tag and digest, written out on every FROM line
# so that Dependabot can update them (it doesn't read ARGs); the dependencies
# come from uv.lock. The Python minor version is the one in .python-version
# (tests/test_python_version.py), and both python lines name the same image
# (tests/test_supply_chain.py).
FROM ghcr.io/astral-sh/uv:0.11.24@sha256:99ea34acedc870ba4ad11a1f540a1c04267c9f30aadc465a94406f52dfda2c36 AS uv

# --- build: resolve the locked dependencies and install the package into a venv
FROM python:3.14.10-slim-trixie@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604 AS build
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
FROM python:3.14.10-slim-trixie@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604
LABEL org.opencontainers.image.title="op-mcp" \
      org.opencontainers.image.description="OpenProject MCP server and Claude project management skill: let Claude plan, run and report on your OpenProject projects, and show you every change before it makes it." \
      org.opencontainers.image.source="https://github.com/LS-Instruments/op-mcp" \
      org.opencontainers.image.licenses="MIT"
# A fixed numeric UID, so platforms that require a non-root user
# (e.g. Kubernetes runAsNonRoot) can verify it.
RUN groupadd --system --gid 10001 op-mcp \
 && useradd --system --uid 10001 --gid op-mcp --no-create-home \
      --home-dir /nonexistent --shell /usr/sbin/nologin op-mcp
COPY --from=build /opt/op-mcp /opt/op-mcp
# Every interface: a published port reaches the container on its own address,
# not on loopback. So op-mcp refuses to start until MCP_ALLOWED_HOSTS names the
# hosts clients use (#280); the image sets no default, which would either let
# every name in or refuse every name but localhost.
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
# Host 127.0.0.1 is always allowed, whatever MCP_ALLOWED_HOSTS lists.
# Follows MCP_HTTP_PORT, so change the port with that variable, not --port.
# Ignores http_proxy & co. (ProxyHandler({})): the probe is local, and a
# corporate proxy set in the container must not make a working server unhealthy.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request as u; u.build_opener(u.ProxyHandler({})).open('http://127.0.0.1:' + os.environ.get('MCP_HTTP_PORT', '8000') + '/health', timeout=4)"]
ENTRYPOINT ["op-mcp"]
CMD ["--transport", "http"]
