"""Local file access for the attachment tools (issue #137).

``upload_attachment(file_path)`` reads and ``download_attachment(save_path)``
writes files on the machine the server runs on. Over stdio that is the
user's own machine, for their own client, so any path works (``~`` included).
Over HTTP the caller is a remote client: it must not read the server's
files (its .env holds the OpenProject API key) or overwrite them. So:

- Over HTTP, file paths are refused unless the server sets
  ``OP_MCP_FILES_DIR``; then they resolve inside that directory (a relative
  path is relative to it), and nothing outside it -- no ``..``, no symlink
  pointing out -- is reachable. ``~`` is not expanded.
- Over stdio, paths are unrestricted, unless ``OP_MCP_FILES_DIR`` is set,
  which confines them in the same way.
- A file written is never written through a symlink, and an attachment's own
  file name (which comes from OpenProject) can't add directories to the path.

A path the caller got wrong raises an exception, never an error built here:
``InvalidArgument`` ("Invalid input"), ``MissingPath`` ("Not found"),
``RefusedPath`` ("Access denied"), ``FileSystemFault`` ("Internal error";
``PathLoop`` for a symbolic link loop, not logged as a fault of the server).
So does a files directory the server can't use: ``SetupUnavailable``
("Unavailable") or ``FileSystemFault``. The tool's registration words each
one like the tool's other errors, "<category>: Failed to upload attachment:
<why>" (#440, #460, #472), and the why says how to fix the call where the
caller can.
"""

import contextlib
import errno
import os
import re
import stat
import tempfile
from pathlib import Path, PurePath

from fastmcp.server.dependencies import get_context, get_http_request

from openproject_mcp.arguments import InvalidArgument
from openproject_mcp.settings import files_dir_outside_a_request
from openproject_mcp.tool_errors import CallersFault, SetupUnavailable

FILES_DIR_ENV = "OP_MCP_FILES_DIR"
# The lifespan context's entry for the server's OP_MCP_FILES_DIR (server.py).
FILES_DIR_KEY = "files_dir"


# The categories come from the classes they extend (tool_errors.category_of);
# the message is the exception's only argument, so it is its whole text.
class MissingPath(FileNotFoundError):
    """No file or directory where the caller's path points: "Not found"."""


class RefusedPath(PermissionError):
    """A path the caller may not use here: "Access denied"."""


class FileSystemFault(RuntimeError):
    """A filesystem error that changing the path won't fix: "Internal error"."""


class PathLoop(FileSystemFault, CallersFault):
    """A symbolic link loop in the caller's path. It stays "Internal error"
    (a move to "Invalid input" would be breaking, #472), but the message says
    how to fix the call, and it isn't logged as a fault of the server."""


def over_network() -> bool:
    """True while handling a tool call that came in over HTTP."""
    try:
        get_http_request()
    except RuntimeError:
        return False
    return True


def _files_dir_setting() -> Path | None:
    """OP_MCP_FILES_DIR of the server handling the call: its lifespan puts
    it in the lifespan context (server.py). A call with a context but no
    setting in it fails rather than run unconfined."""
    try:
        context = get_context()
    except RuntimeError:  # not in an MCP request: a tool function called directly
        return files_dir_outside_a_request()
    lifespan = context.lifespan_context
    if not isinstance(lifespan, dict) or FILES_DIR_KEY not in lifespan:
        # Raised, not built as the tool's error: the registration words it
        # like the tool's other errors, "Internal error: Failed to ..." (#472).
        raise FileSystemFault(
            f"the server's {FILES_DIR_ENV} is unknown, so no files can be read or "
            "written"
        )
    value: Path | None = lifespan[FILES_DIR_KEY]
    return value


def _files_dir() -> Path | None:
    value = _files_dir_setting()
    if value is None:
        return None
    base = value.expanduser()
    if not base.is_dir():
        raise SetupUnavailable(
            f"{FILES_DIR_ENV} is set on the server but is not a directory, so no "
            "files can be read or written"
        )
    return base.resolve()


def _candidate(user_path: str) -> tuple[Path, Path | None, bool]:
    """(absolute path as given, the allowed directory or None, over network)."""
    if "\0" in user_path:
        # The OS refuses it with a ValueError, which would read "Internal
        # error" (#275): the path is the caller's.
        raise InvalidArgument(
            f"{user_path!r}: a path can't contain a NUL character; pass the path "
            "without it"
        )
    try:
        # Windows' own encoding lets a lone surrogate through (#714).
        user_path.encode("utf-8") if _WINDOWS else os.fsencode(user_path)
    except UnicodeEncodeError as exc:
        # A lone surrogate: Path.resolve() would raise the same ValueError
        # (#275).
        raise InvalidArgument(
            f"{user_path!r}: the path can't be encoded as a file name "
            f"({exc.reason}); pass the path as valid Unicode"
        ) from None
    network = over_network()
    base = _files_dir()
    if base is None and network:
        raise RefusedPath(
            "local file paths are disabled when the server is reached over "
            f"HTTP; the server's operator can allow one directory with "
            f"{FILES_DIR_ENV}"
        )
    path = Path(user_path) if network else Path(os.path.expanduser(user_path))
    if base is not None and not path.is_absolute():
        path = base / path
    if _WINDOWS and base is not None:
        # Also as configured: a share can resolve to another name.
        configured = _files_dir_setting() or base
        if _on_another_computer(path, base, configured):
            raise _outside(user_path, base, network)
    return path, base, network


def _on_another_computer(path: PurePath, *allowed: PurePath) -> bool:
    r"""Whether a Windows path is a network one (\\host\share) outside
    the shares of ``allowed``. Merely resolving it signs the server in to that
    host, so it is refused by its text alone."""
    drive = path.drive
    return (
        drive.startswith("\\\\")
        and drive.lower() not in {place.drive.lower() for place in allowed}
        and not re.fullmatch(r"\\\\[?.]\\[A-Za-z]:", drive)  # a local drive
    )


def _check_inside(
    resolved: Path, user_path: str, base: Path | None, network: bool
) -> None:
    if base is not None and not resolved.is_relative_to(base):
        raise _outside(user_path, base, network)


def _outside(user_path: str, base: Path, network: bool) -> RefusedPath:
    where = "the allowed directory" if network else f"{FILES_DIR_ENV} ({base})"
    return RefusedPath(f"{user_path!r} is outside {where}; pass a path inside it")


# The filesystem errors that mean the caller's path is wrong (#275), each with
# how to fix the call (#440).
_PATH_MISTAKES = {
    errno.EISDIR: "the path is a directory; pass the path of a file",
    errno.ENOTDIR: (
        "a part of the path before the file name is a file, not a directory; "
        "pass a path in an existing directory"
    ),
    errno.ENAMETOOLONG: (
        "the path or a name in it is too long; pass a shorter path or file name"
    ),
    # A name the file system can't store, such as an undecodable byte on
    # macOS.
    errno.EILSEQ: (
        "the file system can't store this name; pass the name as valid Unicode"
    ),
}


_WINDOWS = os.name == "nt"

# The longest name of a file or folder on NTFS, in UTF-16 units.
_WINDOWS_NAME_MAX = 255
_ERROR_INVALID_NAME = 123
_ERROR_FILENAME_EXCED_RANGE = 206
_ERROR_CANT_RESOLVE_FILENAME = 1921
_WINDOWS_CANT_STORE = frozenset('<>:"|?*') | {chr(code) for code in range(32)}


def _storable(name: str) -> bool:
    """Whether Windows can give a file or folder this name."""
    return _WINDOWS_CANT_STORE.isdisjoint(name)


def _names(path: PurePath) -> tuple[str, ...]:
    """The folders and the file in ``path``, without its drive and root."""
    return path.parts[1:] if path.anchor else path.parts


def _cant_store(name: str, how: str) -> InvalidArgument:
    return InvalidArgument(
        f"{name!r}: Windows can't store this name; {how} without control "
        'characters or any of < > : " | ? *'
    )


_ANOTHER_NAME = "pass a save_path that ends with another file name,"


def _windows_errno(exc: OSError, path: Path) -> int | None:
    """The POSIX code for what Windows reports as something else (#714), or
    None where its own says enough. Windows says "not found" below a file,
    "access denied" for a folder, and "invalid name" for one too long."""
    winerror = getattr(exc, "winerror", None)
    if winerror == _ERROR_FILENAME_EXCED_RANGE or any(
        len(part.encode("utf-16-le", "surrogatepass")) // 2 > _WINDOWS_NAME_MAX
        for part in path.parts
    ):
        return errno.ENAMETOOLONG
    if winerror == _ERROR_CANT_RESOLVE_FILENAME or _has_link_loop(path):
        return errno.ELOOP
    # Python's tempfile opens through the C runtime, whose errors have no
    # winerror: there only the name tells.
    if winerror == _ERROR_INVALID_NAME or (
        exc.errno in (errno.EINVAL, errno.ENOENT)
        and not all(map(_storable, _names(path)))
    ):
        return errno.EINVAL
    if isinstance(exc, FileNotFoundError) and any(p.is_file() for p in path.parents):
        return errno.ENOTDIR
    if isinstance(exc, PermissionError) and path.is_dir():
        return errno.EISDIR
    return None


def _has_link_loop(path: Path) -> bool:
    """Whether Windows can't follow ``path`` or a folder above it: opening a
    file there reads only "Invalid argument"."""
    for place in (path, *path.parents):
        try:
            place.stat()
        except OSError as exc:
            if getattr(exc, "winerror", None) == _ERROR_CANT_RESOLVE_FILENAME:
                return True
        else:
            return False
    return False


# What the server may not do to a path, and how to fix the call, by what the
# tool does with it.
_NO_PERMISSION = {
    "read": "the server has no permission to read it; pass a file it can read",
    "write": (
        "the server has no permission to write it; pass a path in a directory "
        "it can write to"
    ),
}


def _os_failure(
    exc: OSError, path: Path, access: str, name: str | None = None
) -> Exception:
    """A filesystem error, met while the tool was going to ``access`` ("read"
    or "write") ``path``, as the exception that reports it. It names the path
    as ``name``, by default the way shown() does (never the OSError's own
    text: it holds the absolute path), and the tool's registration words it
    like its other errors (#440, #460)."""
    if name is None:
        name = shown(path)
    code = _windows_errno(exc, path) if _WINDOWS else None
    if code == errno.EINVAL:  # a name Windows can't store
        how = (  # the name may be the attachment's own, in the caller's folder
            _ANOTHER_NAME
            if access == "write" and all(map(_storable, path.parent.parts[1:]))
            else "pass one"
        )
        return _cant_store(name, how)
    if code is None and isinstance(exc, FileNotFoundError):
        if access == "write":  # the directory to write in isn't there
            return MissingPath(
                f"no directory at {shown(path.parent)!r}; pass a path in an "
                "existing directory"
            )
        return MissingPath(f"no file at {name!r}; check the path")
    if code is None and isinstance(exc, PermissionError):
        return RefusedPath(f"{name!r}: {_NO_PERMISSION[access]}")
    if code is None:
        code = exc.errno
    if isinstance(exc, IsADirectoryError):
        code = errno.EISDIR
    elif isinstance(exc, NotADirectoryError):
        code = errno.ENOTDIR
    if code == errno.ELOOP:
        return PathLoop(
            f"{name!r}: the path has a symbolic link loop; pass a path without one"
        )
    mistake = _PATH_MISTAKES.get(code) if code is not None else None
    if mistake is not None:
        # Quoted like the NUL and lone-surrogate messages (_candidate).
        return InvalidArgument(f"{name!r}: {mistake}")
    return FileSystemFault(f"{name!r}: {exc.strerror or type(exc).__name__}")


def resolve(user_path: str) -> Path:
    """The file to read for ``user_path`` (symlinks followed, then checked);
    raises if the caller may not use it (see the module docstring)."""
    path, base, network = _candidate(user_path)
    if base is None:
        return path
    try:
        resolved = path.resolve()
    except OSError as exc:
        raise _os_failure(exc, path, "read") from exc
    _check_inside(resolved, user_path, base, network)
    return resolved


def target(user_path: str, default_name: str) -> Path:
    """The file to write for ``user_path``: inside an existing directory, the
    file ``default_name``. Only the directory is resolved; the file name is
    replaced, never written through (write_new)."""
    path, base, network = _candidate(user_path)
    if _WINDOWS and (colons := [name for name in _names(path) if ":" in name]):
        # Before resolving: "C:x" further on in a path is another drive's
        # current directory, wherever the path started.
        if base is not None and any(name[1] == ":" for name in colons if name[1:]):
            raise _outside(user_path, base, network)
        raise _cant_store(user_path, "pass one")
    name: str | None
    try:
        resolved = path.resolve()
        if resolved.is_dir():
            directory, name = resolved, default_name
        elif user_path.endswith(("/", os.sep)):
            directory, name = resolved, None  # a directory that isn't there
        else:
            directory, name = path.parent.resolve(), path.name
    except OSError as exc:
        raise _os_failure(exc, path, "write") from exc
    # Checked first: whether a directory outside the allowed one exists is
    # none of the caller's business (#460).
    _check_inside(directory, user_path, base, network)
    if name is None:
        if directory.exists():
            # "file.txt/": pathlib drops the "/", so it named the file (#472).
            raise MissingPath(
                f"no directory at {user_path!r}: it is a file; pass a directory, "
                "or the file's path without the trailing slash"
            )
        raise MissingPath(
            f"no directory at {user_path!r}; pass an existing directory, or the "
            "path of a file in one"
        )
    if _WINDOWS and ":" in name:  # the attachment's own name
        raise _cant_store(name, _ANOTHER_NAME)
    return file_in(directory, name)


def file_in[P: PurePath](directory: P, name: str) -> P:
    """The file ``name`` directly in ``directory``, whatever let a name
    through that leaves it, such as "C:x" on Windows."""
    path = directory / name
    if path.parent != directory or name == "..":
        raise RefusedPath(f"{name!r} is not a plain file name; pass one that is")
    return path


def read(path: Path, user_path: str) -> bytes:
    """The content of the file to upload: ``path``, as resolve() returned it
    for ``user_path``. A directory, or another file that isn't a regular one,
    is the caller's mistake (#460). When paths are confined, a file with
    other hard links (one may be outside the directory) is refused.

    Its errors name the path as the caller gave it, not where a symlink in it
    leads (a dangling link reads "no file at 'link'", not at its target)."""
    name = shown(_candidate(user_path)[0])
    try:
        info = path.lstat()
        mode = path.stat().st_mode
    except OSError as exc:
        raise _os_failure(exc, path, "read", name) from exc
    if not stat.S_ISREG(mode):
        # It exists, but isn't a file op-mcp can upload (#460).
        what = (
            _PATH_MISTAKES[errno.EISDIR]
            if stat.S_ISDIR(mode)
            else "the path is not a regular file (a device, a pipe or a socket); "
            "pass the path of a file"
        )
        raise InvalidArgument(f"{name!r}: {what}")
    if _files_dir() is not None and info.st_nlink > 1:
        raise RefusedPath(
            f"{name!r} has other hard links, and one may be outside the "
            "allowed directory; pass the path of a copy of the file"
        )
    try:
        return path.read_bytes()
    except OSError as exc:
        raise _os_failure(exc, path, "read", name) from exc


def shown(path: Path) -> str:
    """How to name a resolved path in a tool's answer: relative to
    OP_MCP_FILES_DIR over HTTP (the server's layout stays private)."""
    base = _files_dir()
    if base is not None and over_network() and path.is_relative_to(base):
        return str(path.relative_to(base))
    return str(path)


def safe_file_name(name: str, fallback: str) -> str:
    """Just the last component of a file name from elsewhere (OpenProject)."""
    candidate = name.replace("\\", "/").rpartition("/")[2].strip()
    return candidate if candidate not in ("", ".", "..") else fallback


def write_new(path: Path, content: bytes) -> None:
    """Write ``content`` as the file ``path``, never through a link: it goes to
    a temporary file in the same directory, which then replaces the name. A
    symlink or hard link at ``path`` is replaced, not followed (also where
    the system has no O_NOFOLLOW). A symlink there is refused outright."""
    if path.is_symlink():
        raise RefusedPath(
            f"{shown(path)!r} is a symbolic link, and a download never writes "
            "through one; pass another file name, or a directory"
        )
    temporary: str | None = None
    try:
        fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".op-mcp-")
        with os.fdopen(fd, "wb") as handle:
            if hasattr(os, "fchmod"):  # mkstemp creates it 0600
                os.fchmod(handle.fileno(), 0o644)
            handle.write(content)
        os.replace(temporary, path)
        temporary = None
    except OSError as exc:
        raise _os_failure(exc, path, "write") from exc
    finally:
        if temporary is not None:
            with contextlib.suppress(OSError):
                os.unlink(temporary)
