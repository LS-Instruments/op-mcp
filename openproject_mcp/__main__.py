"""``python -m openproject_mcp``: the same as the ``op-mcp`` command."""

import sys

from openproject_mcp.cli import main

sys.exit(main())
