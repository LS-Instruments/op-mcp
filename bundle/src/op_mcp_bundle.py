"""The op-mcp extension's entry point (ADR 0007).

Claude Desktop runs ``uv run --directory <the extension's folder>
src/op_mcp_bundle.py`` (manifest.json, ``mcp_config``): uv installs the
dependencies of the bundle's pyproject.toml, op-mcp at the release's version
with the release's pins, on the Python of .python-version, and runs this
file, which starts ``op-mcp`` over stdio. The settings come from the
extension's settings, as OPENPROJECT_URL and OPENPROJECT_API_KEY.
"""

import sys

from openproject_mcp.cli import main

if __name__ == "__main__":
    sys.exit(main())
