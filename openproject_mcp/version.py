"""The server's version, defined once in pyproject.toml.

Read from the installed package metadata. When the package is not installed
(sources run directly, e.g. with PYTHONPATH pointing at a checkout), it falls
back to the pyproject.toml next to the sources.
"""

import re
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

PACKAGE_NAME = "op-mcp"
_UNKNOWN = "0.0.0+unknown"


def _version_from_pyproject() -> str:
    pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
    try:
        text = pyproject.read_text(encoding="utf-8")
    except OSError:
        return _UNKNOWN
    # The first `version = "..."` in the file is the one under [project].
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return match.group(1) if match else _UNKNOWN


def _resolve_version() -> str:
    try:
        return version(PACKAGE_NAME)
    except PackageNotFoundError:
        return _version_from_pyproject()


__version__ = _resolve_version()
