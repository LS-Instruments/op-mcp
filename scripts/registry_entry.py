"""op-mcp's entry for the official MCP registry (#705).

    uv run --no-project scripts/registry_entry.py X.Y.Z > server.json

Fills the released version, and the Python version op-mcp supports, into
ci/registry/server.json. The file in the repository says 0.0.0, as the
extension's manifest does, so it can never name another version than the
package. It prints the entry and publishes nothing.

A release candidate is refused: the registry marks what it gets as the latest
version, and a published version can't be changed there.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = "ci/registry/server.json"
_NUMBER = r"(0|[1-9][0-9]*)"
FINAL = re.compile(rf"{_NUMBER}\.{_NUMBER}\.{_NUMBER}", re.ASCII)


class Refused(Exception):
    """Why there is no entry."""


def entry(version: str, root: Path = ROOT) -> dict[str, Any]:
    """The registry's entry for this released version."""
    if not FINAL.fullmatch(version):
        raise Refused(f"{version!r} is not a final version X.Y.Z")
    server: dict[str, Any] = json.loads((root / TEMPLATE).read_text(encoding="utf-8"))
    python = (root / ".python-version").read_text(encoding="utf-8").strip()
    (package,) = server["packages"]
    (argument,) = package["runtimeArguments"]
    server["version"] = package["version"] = version
    argument["value"] = python
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("version", help="the released version, X.Y.Z")
    args = parser.parse_args(argv)
    try:
        server = entry(args.version)
    except Refused as refused:
        print(f"registry_entry: {refused}", file=sys.stderr)
        return 1
    print(json.dumps(server, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
