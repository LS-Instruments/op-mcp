#!/usr/bin/env python3
"""Deprecated: use the `op-mcp` command (see the README); removed at the first release (#52).

Kept so existing MCP client configs and deployments keep working. The same as
`op-mcp --transport stdio`, reading the .env next to this file.
"""

import sys
from pathlib import Path

from openproject_mcp.cli import main
from openproject_mcp.server import mcp  # noqa: F401  (deployments that import it from here)

if __name__ == "__main__":
    env_file = Path(__file__).resolve().parent / ".env"
    argv = ["--transport", "stdio"] + (
        ["--env-file", str(env_file)] if env_file.is_file() else []
    )
    sys.exit(main(argv))
