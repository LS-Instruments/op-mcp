#!/usr/bin/env python3
"""Deprecated: use the `op-mcp` command (see the README); removed at the first release (#52).

Kept so existing MCP client configs and deployments keep working. The same as
`op-mcp --transport stdio`, except that settings come from the .env next to
this file (as before op-mcp), not from the current directory. That file is
loaded on import too, for platforms that import `mcp` from here
(`fastmcp run openproject-mcp-fastmcp.py`, .fastmcp.yaml).
"""

import sys
from pathlib import Path

from openproject_mcp.cli import serve
from openproject_mcp.settings import use_env_file

ENV_FILE = Path(__file__).resolve().parent / ".env"
use_env_file(ENV_FILE if ENV_FILE.is_file() else None)

from openproject_mcp.server import mcp  # noqa: E402, F401  (imported from here by deployments)

if __name__ == "__main__":
    sys.exit(serve("stdio"))
