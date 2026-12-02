"""Local file access for the attachment tools (issue #137).

``upload_attachment(file_path)`` reads and ``download_attachment(save_path)``
writes files on the machine the server runs on. Over stdio that is the
user's own machine, for their own client, so any path works (``~`` included).
Over HTTP/SSE the caller is a remote client: it must not read the server's
files (its .env holds the OpenProject API key) or overwrite them. So:

- Over HTTP/SSE, file paths are refused unless the server sets
  ``OP_MCP_FILES_DIR``; then they resolve inside that directory (a relative
  path is relative to it), and nothing outside it -- no ``..``, no symlink
  pointing out -- is reachable. ``~`` is not expanded.
- Over stdio, paths are unrestricted, unless ``OP_MCP_FILES_DIR`` is set,
  which confines them in the same way.
- A file written is never written through a symlink, and an attachment's own
  file name (which comes from OpenProject) can't add directories to the path.
"""

import os
from pathlib import Path

from fastmcp.server.dependencies import get_http_request

from openproject_mcp.tool_errors import ACCESS_DENIED, UNAVAILABLE, failure

FILES_DIR_ENV = "OP_MCP_FILES_DIR"


def over_network() -> bool:
    """True while handling a tool call that came in over HTTP/SSE."""
    try:
        get_http_request()
    except RuntimeError:
        return False
    return True


def _files_dir() -> Path | None:
    value = os.getenv(FILES_DIR_ENV, "").strip()
    if not value:
        return None
    base = Path(value).expanduser()
    if not base.is_dir():
        raise failure(
            UNAVAILABLE,
            f"{FILES_DIR_ENV} is set on the server but is not a directory, so no "
            "files can be read or written",
        )
    return base.resolve()


def _candidate(user_path: str) -> tuple[Path, Path | None, bool]:
    """(absolute path as given, the allowed directory or None, over network)."""
    network = over_network()
    base = _files_dir()
    if base is None and network:
        raise failure(
            ACCESS_DENIED,
            "local file paths are disabled when the server is reached over "
            f"HTTP/SSE; the server's operator can allow one directory with "
            f"{FILES_DIR_ENV}",
        )
    path = Path(user_path) if network else Path(os.path.expanduser(user_path))
    if base is not None and not path.is_absolute():
        path = base / path
    return path, base, network


def _check_inside(
    resolved: Path, user_path: str, base: Path | None, network: bool
) -> None:
    if base is not None and not resolved.is_relative_to(base):
        where = "the allowed directory" if network else f"{FILES_DIR_ENV} ({base})"
        raise failure(ACCESS_DENIED, f"{user_path!r} is outside {where}")


def resolve(user_path: str) -> Path:
    """The file to read for ``user_path`` (symlinks followed, then checked),
    or a ToolError if the caller may not use it (see the module docstring)."""
    path, base, network = _candidate(user_path)
    if base is None:
        return path
    resolved = path.resolve()
    _check_inside(resolved, user_path, base, network)
    return resolved


def target(user_path: str, default_name: str) -> Path:
    """The file to write for ``user_path``: inside an existing directory, the
    file ``default_name``. Only the directory is resolved; the file itself is
    opened without following a symlink (write_new)."""
    path, base, network = _candidate(user_path)
    if path.resolve().is_dir():
        directory, name = path.resolve(), default_name
    else:
        directory, name = path.parent.resolve(), path.name
    _check_inside(directory, user_path, base, network)
    return directory / name


def shown(path: Path) -> str:
    """How to name a resolved path in a tool's answer: relative to
    OP_MCP_FILES_DIR over HTTP/SSE (the server's layout stays private)."""
    base = _files_dir()
    if base is not None and over_network() and path.is_relative_to(base):
        return str(path.relative_to(base))
    return str(path)


def safe_file_name(name: str, fallback: str) -> str:
    """Just the last component of a file name from elsewhere (OpenProject)."""
    candidate = os.path.basename(name.replace("\\", "/")).strip()
    return candidate if candidate not in ("", ".", "..") else fallback


def write_new(path: Path, content: bytes) -> None:
    """Write ``content`` to ``path``, never through a symlink."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags, 0o644)
    except OSError as exc:
        if path.is_symlink():
            raise failure(ACCESS_DENIED, f"{path.name!r} is a symlink") from exc
        raise
    with os.fdopen(fd, "wb") as handle:
        handle.write(content)
