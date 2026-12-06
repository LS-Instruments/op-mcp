"""One supported Python, the one in .python-version, everywhere (issue #207).

op-mcp supports exactly one Python version. `.python-version` names it; the
README's launch commands, the Docker image, the CI workflows, the package
classifiers, the `requires-python` floor and the ruff and mypy targets must
all agree with it (#209), so moving to the next Python is one change that
this test makes complete.

CI must also not override it (#234): uv reads `.python-version`, so a job runs
on another Python only through an override, and the checks at the end find
every form of one in the workflows, the composite actions, the Dockerfile and
the scripts CI runs.

TODO(#203): when the .mcpb bundle lands, check its manifest's Python too.
"""

import ast
import json
import re
import shlex
import shutil
import tomllib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import NamedTuple

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = sorted(
    path
    for path in (ROOT / ".github" / "workflows").iterdir()
    if path.suffix in {".yml", ".yaml"}
)
# The canary derives the next Python from .python-version; nothing else in CI
# may name a version.
CANARY = "python-canary.yml"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


PYTHON = _read(ROOT / ".python-version").strip()


def _pyproject() -> dict:
    return tomllib.loads(_read(ROOT / "pyproject.toml"))


def test_python_version_names_one_minor_version():
    assert re.fullmatch(r"3\.\d+", PYTHON), (
        f".python-version should hold a minor version like 3.14, not {PYTHON!r}"
    )


def test_readme_launch_commands_use_the_supported_python():
    readme = _read(ROOT / "README.md")
    # Shell commands (`uvx --python 3.14 ...`) and JSON configs ("--python", "3.14").
    found = re.findall(r"--python[ =]+([^\s\"'`]+)", readme)
    found += re.findall(r"\"--python\",\s*\"([^\"]+)\"", readme)
    assert found, "the README should pin the Python in its launch commands"
    assert set(found) == {PYTHON}, found


def test_docker_image_uses_the_supported_python():
    """Every python base image is python:X.Y.Z-slim-<debian>@sha256:<digest>
    (#271: pinned by digest), on the supported X.Y."""
    dockerfile = _read(ROOT / "Dockerfile")
    images = re.findall(r"^FROM (python:\S+)", dockerfile, re.M)
    assert images, "the image should be built FROM a python image"
    for image in images:
        match = re.fullmatch(
            r"python:(\d+\.\d+)\.\d+-slim-\w+@sha256:[0-9a-f]{64}", image
        )
        assert match, f"{image} should be python:X.Y.Z-slim-<debian>@sha256:<digest>"
        assert match.group(1) == PYTHON


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda path: path.name)
def test_workflows_do_not_hard_code_a_python(workflow: Path):
    """uv reads .python-version; a version written in a workflow would drift."""
    text = _read(workflow)
    problems = [
        line.strip()
        for line in text.splitlines()
        if re.search(r"^\s*python-version\s*:", line)  # setup-uv / setup-python input
        or re.search(r"--python[ =]+[\"']?\d", line)  # uv ... --python 3.x
        or re.search(r"(?i)\bpython[ :-]?v?3\.\d+", line)  # Python 3.x, python:3.x
    ]
    assert problems == [], f"{workflow.name} names a Python version: {problems}"


def test_the_canary_derives_the_next_python_from_python_version():
    canary = _read(ROOT / ".github" / "workflows" / CANARY)
    assert "< .python-version" in canary
    assert "minor + 1" in canary


def test_classifiers_list_only_the_supported_python():
    versions = {
        classifier.rsplit(" :: ", 1)[1]
        for classifier in _pyproject()["project"]["classifiers"]
        if re.fullmatch(r"Programming Language :: Python :: 3\.\d+", classifier)
    }
    assert versions == {PYTHON}


def test_requires_python_is_a_floor_at_the_supported_python():
    """`>=X.Y` and nothing more (#209): with an upper bound, pip on a newer
    Python would quietly install the last op-mcp that allowed it."""
    assert _pyproject()["project"]["requires-python"] == f">={PYTHON}"


def test_ruff_targets_the_supported_python():
    target = _pyproject()["tool"]["ruff"]["target-version"]
    assert target == "py" + PYTHON.replace(".", "")


def test_mypy_targets_the_supported_python():
    assert _pyproject()["tool"]["mypy"]["python_version"] == PYTHON


# --- CI doesn't override the interpreter (#234) -------------------------------
#
# The forms of an override, each with samples below that it must catch:
#
# - the UV_PYTHON variable, set anywhere (an env: key, `export`, $GITHUB_ENV,
#   a Dockerfile ENV), or setup-uv's `python-version` input, which sets it;
# - `--python X` / `--python=X`, and `--python-version X` (the Python
#   `uv pip compile` resolves for), anywhere in a script or a value, so also
#   in a variable that a uv command expands later;
# - uv's short form `-p X`, `-pX`, `-p=X` or `-qp X`, in a uv command, up to
#   the command `uv run` or `uvx` starts (a later -p is that command's);
# - `uv python install X` and `uv python pin X`;
# - a Python request as the command, `uvx python@3.13`;
# - actions/setup-python's `python-version`, or a `python-version-file` other
#   than .python-version;
# - a step that writes, moves or deletes .python-version, or another
#   .python-version file in the repository.
#
# X passes when it is read from .python-version: it names the file
# (`"$(cat .python-version)"`), or it is a shell variable the same script
# assigns from it, or it is a virtual environment the same script created
# with `uv venv` on such an X. Anything else is reported, so an override the
# checks can't follow fails the test rather than passing it: name it in
# ALLOWED, with the reason it must stay.

#: (file, value) -> why that override stays.
ALLOWED = {
    (
        ".github/workflows/python-canary.yml",
        "$NEXT",
    ): "the canary tries the next Python on purpose; the job derives NEXT from"
    " .python-version (test_the_canary_derives_the_next_python_from_python_version)",
}

_PYTHON_FLAGS = {"--python", "--python-version"}
_UV = {"uv", "uvx", "uv.exe", "uvx.exe"}
# uv's options with a value in the next word, and its flags (uv 0.11: `uv run`,
# `uvx` and `uv python install` --help). Where the command of `uv run` or `uvx`
# starts depends on them, so an option in neither set is reported, not
# guessed: add it to the right one.
_UV_VALUE_OPTIONS = {
    "--allow-insecure-host", "--build-constraints", "--cache-dir", "--color",
    "--config-file", "--config-setting", "--config-settings-package",
    "--constraints", "--default-index", "--directory", "--env-file",
    "--exclude-newer", "--exclude-newer-package", "--extra", "--extra-index-url",
    "--find-links", "--fork-strategy", "--from", "--group", "--index",
    "--index-strategy", "--index-url", "--install-dir", "--keyring-provider",
    "--link-mode", "--mirror", "--no-binary-package",
    "--no-build-isolation-package", "--no-build-package", "--no-editable-package",
    "--no-extra", "--no-group", "--no-sources-package", "--only-group",
    "--overrides", "--package", "--prerelease", "--project", "--pypy-mirror",
    "--python-downloads-json-url", "--python-platform", "--python-preference", "--refresh-package",
    "--reinstall-package", "--resolution", "--torch-backend", "--upgrade-group",
    "--upgrade-package", "--with", "--with-editable", "--with-requirements",
}  # fmt: skip
_UV_FLAGS = {
    "--active", "--all-extras", "--all-groups", "--all-packages",
    "--compile-bytecode", "--default", "--exact", "--force", "--frozen",
    "--gui-script", "--help", "--isolated", "--lfs", "--locked",
    "--managed-python", "--module", "--no-bin", "--no-binary", "--no-build",
    "--no-build-isolation", "--no-cache", "--no-config", "--no-default-groups",
    "--no-dev", "--no-editable", "--no-env-file", "--no-index",
    "--no-managed-python", "--no-progress", "--no-project", "--no-python-downloads",
    "--no-registry", "--no-sources", "--no-sync", "--offline", "--only-dev",
    "--quiet", "--refresh", "--reinstall", "--script", "--system-certs",
    "--upgrade", "--verbose", "--version",
}  # fmt: skip
_UV_SHORT_VALUES = set("CPbcfiw")
_UV_SHORT_FLAGS = set("UVhmnqsv")
_SEPARATORS = set(";&|()<>")
# --python X or --python=X inside a word or a value, as in args="--python 3.13".
_EMBEDDED_PYTHON = re.compile(r"(?<![\w-])--python(?:-version)?(?:=|\s+)([^\s\"',;)]+)")
# -p X inside a value, as in PYTHON_ARGS: -p 3.13 or args="-qp 3.13".
_EMBEDDED_SHORT_PYTHON = re.compile(
    r"(?<![\w-])-[UVhmnqsv]*p(?:=|\s+|(?=[\d$\"']))([^\s\"',;)]+)"
)
_UV_PYTHON = re.compile(r"\bUV_PYTHON\b")  # not UV_PYTHON_PREFERENCE and the like
_PYTHON_REQUEST = re.compile(r"(?i)(?<![\w.-])(?:c?python|pypy|graalpy)@\S+")
_VERSIONED_PYTHON = re.compile(r"(?i)(?:c?python|pypy|graalpy)(?:@.+|\d+\.\d+.*)")


# Directories that hold no file of the repository's own.
_NOT_SOURCES = {
    ".git", ".venv", "node_modules", ".mypy_cache", ".ruff_cache", ".pytest_cache",
}  # fmt: skip


class Override(NamedTuple):
    value: str
    what: str


class Found(NamedTuple):
    file: str
    value: str
    what: str


def _reads_python_version(value: str, script: str) -> bool:
    """Whether a value is read from .python-version in this script: it names
    the file, or it is a variable that every assignment in the script reads
    from it (and that read, for or the like don't set)."""
    if ".python-version" in value:
        return True
    variable = re.fullmatch(r"\$\{?(\w+)\}?", value)
    if not variable:
        return False
    name = variable[1]
    assignments = re.findall(rf"(?<![\w$]){name}\+?=(.*)", script)
    return (
        bool(assignments)
        and all(re.match(r"[\"']?\$\([^\n]*\.python-version", a) for a in assignments)
        and not re.search(
            rf"\b(?:read|for|select|mapfile|readarray|getopts|-v)\b[^\n;|&]*\b{name}\b",
            script,
        )
    )


def _strip_comments(script: str) -> str:
    """The script without its comments: a # that starts a word, outside quotes."""
    out: list[str] = []
    quote = ""
    previous = "\n"
    i = 0
    while i < len(script):
        char = script[i]
        if quote == "'":
            quote = "" if char == "'" else quote
        elif char == "\\":  # outside single quotes, the next character is literal
            out.append(script[i : i + 2])
            previous = script[i + 1 : i + 2]
            i += 2
            continue
        elif quote == '"':
            quote = "" if char == '"' else quote
        elif char in "'\"":
            quote = char
        elif char == "#" and previous in " \t\n;&|()":
            end = script.find("\n", i)
            i = len(script) if end == -1 else end
            continue
        out.append(char)
        previous = char
        i += 1
    return "".join(out)


def _lines(script: str) -> Iterator[list[str]]:
    """The words of each logical line: continuations joined, and a quoted
    string that spans lines kept whole. Operators (; && | ( ) < >) are words of
    their own."""
    pending = ""
    for line in _strip_comments(script).replace("\\\n", " ").split("\n"):
        pending += line + "\n"
        lexer = shlex.shlex(pending, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        try:
            words = list(lexer)
        except ValueError:  # a quote still open: the string goes on
            continue
        pending = ""
        yield words
    if pending.strip():
        raise ValueError(f"an unclosed quote: {pending.strip()[:80]!r}")


def _commands(words: list[str]) -> Iterator[list[str]]:
    command: list[str] = []
    for word in words:
        if set(word) <= _SEPARATORS:
            if command:
                yield command
            command = []
        else:
            command.append(word)
    if command:
        yield command


def _is_uv(word: str) -> bool:
    """uv or uvx, by name or path ("$HOME/.local/bin/uv"), not an option."""
    return not word.startswith("-") and Path(word).name in _UV


def _short_python(word: str, following: str) -> str | None:
    """The value of uv's -p in a word such as -p, -p3.13, -p=3.13 or -qp."""
    match = re.fullmatch(r"-([A-Za-z]*?)p(.*)", word, re.S)
    if not match or not set(match[1]) <= _UV_SHORT_FLAGS:
        return None
    return match[2].removeprefix("=") or following


def _uv_overrides(
    command: list[str],
    start: int,
    accepted: Callable[[str], bool],
    allowed: frozenset[str],
    venvs: set[str],
) -> Iterator[Override]:
    """Overrides in the uv command at command[start]: -p in its short forms,
    a Python request as the command of `uv run` or `uvx`, `uv python install
    X` and `uv python pin X`. A `uv venv` on an accepted or allowed Python adds
    its path to venvs. (--python is checked in every word, by
    _shell_overrides.)"""
    words = [*command[start + 1 :], ""]  # "": the value of a trailing option
    run_like = Path(command[start]).name.startswith("uvx")
    positional: list[str] = []  # the subcommand and its arguments
    python: str | None = None
    i = 0
    while i < len(words) - 1:
        word, following = words[i], words[i + 1]
        # Before the subcommand (global options) and in `uv run`/`uvx` before
        # the command, an unknown option could hide where the command starts.
        strict = run_like or not positional
        if (value := _short_python(word, following)) is not None:
            python = value
            if not accepted(value):
                yield Override(value, f"uv -p {value}")
            i += 1 if word.endswith("p") else 0
        elif word in _PYTHON_FLAGS or word.startswith(
            ("--python=", "--python-version=")
        ):
            python = following if word in _PYTHON_FLAGS else word.split("=", 1)[1]
            i += 1 if word in _PYTHON_FLAGS else 0
        elif word.startswith("--"):
            if word in _UV_VALUE_OPTIONS:
                i += 1
            elif strict and word.split("=", 1)[0] not in _UV_FLAGS | _UV_VALUE_OPTIONS:
                yield Override(
                    word,
                    f"uv option {word} isn't known to this test:"
                    " add it to _UV_VALUE_OPTIONS or _UV_FLAGS",
                )
        elif re.fullmatch(r"-[A-Za-z]+", word):
            if strict and not set(word[1:]) <= _UV_SHORT_FLAGS | _UV_SHORT_VALUES:
                yield Override(
                    word,
                    f"uv option {word} isn't known to this test:"
                    " add it to _UV_SHORT_VALUES or _UV_SHORT_FLAGS",
                )
            elif word[-1] in _UV_SHORT_VALUES:
                i += 1
        elif run_like:  # the command: the words after it are its own
            if _VERSIONED_PYTHON.fullmatch(word):
                yield Override(word, f"uv runs {word}")
            return
        else:
            positional.append(word)
            run_like = positional in (["run"], ["tool", "run"], ["tool", "uvx"])
        i += 1
    if positional[:2] in (["python", "install"], ["python", "pin"]):
        for request in positional[2:]:
            if not accepted(request):
                yield Override(request, f"uv {' '.join(positional[:2])} {request}")
    venv_python_ok = python is None or python in allowed or accepted(python)
    if positional[:1] == ["venv"] and len(positional) > 1 and venv_python_ok:
        venvs.add(positional[-1])


_WRITERS = {"tee", "rm", "mv", "truncate", "unlink"}  # every argument is written
_COPIERS = {"cp", "ln", "install"}  # the last argument is written


def _writes_python_version(command: list[str]) -> bool:
    def named(word: str) -> bool:
        return Path(word).name == ".python-version"

    name = Path(command[0]).name
    if name in _WRITERS or (
        name in {"sed", "perl"} and any(w.startswith("-i") for w in command)
    ):
        return any(named(word) for word in command[1:])
    return name in _COPIERS and named(command[-1])


def _shell_overrides(
    script: str, allowed: frozenset[str] = frozenset()
) -> list[Override]:
    """The interpreter overrides in a shell script (a run: block, a RUN)."""
    venvs: set[str] = set()

    # An allowed value is still reported (ALLOWED filters it), so that
    # test_every_allowed_override_is_still_there sees it.
    def accepted(value: str) -> bool:
        return value in venvs or _reads_python_version(value, script)

    found = [
        Override("UV_PYTHON", "UV_PYTHON")
        for _ in _UV_PYTHON.finditer(_strip_comments(script))
    ]
    for words in _lines(script):
        for i, word in enumerate(words[:-1]):  # > .python-version, >> .python-version
            if (
                set(word) <= _SEPARATORS
                and ">" in word
                and Path(words[i + 1]).name == ".python-version"
            ):
                found.append(Override(words[i + 1], f"{word} {words[i + 1]}"))
        for command in _commands(words):
            # A script in a word: sh -c "...", bash -c '...', eval "...".
            nested = [w for i, w in enumerate(command) if i and command[i - 1] == "-c"]
            nested += [" ".join(command[1:])] if command[0] == "eval" else []
            for script_in_word in nested:
                try:
                    found += _shell_overrides(script_in_word, allowed)
                except ValueError:
                    found.append(Override(script_in_word, "a script it can't read"))
            if _writes_python_version(command):
                found.append(Override(".python-version", " ".join(command)))
            for i, word in enumerate(command):
                if word in _PYTHON_FLAGS:
                    values = [command[i + 1] if i + 1 < len(command) else ""]
                else:
                    values = _EMBEDDED_PYTHON.findall(word)
                if re.match(r"\w+=\S*\s", word):  # args="-p 3.13", for a uv later
                    values += _EMBEDDED_SHORT_PYTHON.findall(word.split("=", 1)[1])
                found += [
                    Override(v, f"--python {v}") for v in values if not accepted(v)
                ]
                found += [
                    Override(m, f"Python request {m}")
                    for m in _PYTHON_REQUEST.findall(word)
                ]
            for i, word in enumerate(command):
                if _is_uv(word):
                    found += _uv_overrides(command, i, accepted, allowed, venvs)
    return found


def _text_overrides(text: str) -> list[Override]:
    """The overrides in a value that isn't a script: an env: or with: value."""
    found = [Override("UV_PYTHON", "UV_PYTHON") for _ in _UV_PYTHON.finditer(text)]
    found += [
        Override(value, f"--python {value}")
        for value in _EMBEDDED_PYTHON.findall(text)
        if not _reads_python_version(value, text)
    ]
    found += [
        Override(value, f"-p {value}")
        for value in _EMBEDDED_SHORT_PYTHON.findall(text)
        if not _reads_python_version(value, text)
    ]
    found += [Override(m, f"Python request {m}") for m in _PYTHON_REQUEST.findall(text)]
    return found


def _yaml_overrides(
    node: object, allowed: frozenset[str] = frozenset()
) -> list[Override]:
    """The overrides in a workflow or a composite action."""
    found: list[Override] = []
    if isinstance(node, dict):
        for key, value in node.items():
            found += _text_overrides(str(key))
            if key == "run" and isinstance(value, str):
                found += _shell_overrides(value, allowed)
                continue
            if key == "with" and isinstance(value, dict):
                if (
                    "python-version" in value
                ):  # setup-python's, or setup-uv's (UV_PYTHON)
                    found.append(
                        Override(str(value["python-version"]), "python-version input")
                    )
                file = value.get("python-version-file", ".python-version")
                if file != ".python-version":
                    found.append(Override(str(file), "python-version-file input"))
            found += _yaml_overrides(value, allowed)
    elif isinstance(node, list):
        for item in node:
            found += _yaml_overrides(item, allowed)
    elif isinstance(node, str):
        found += _text_overrides(node)
    return found


def _dockerfile_overrides(text: str) -> list[Override]:
    lines = [
        line
        for line in text.replace("\\\n", " ").splitlines()
        if not line.lstrip().startswith("#")
    ]
    found = _text_overrides(
        "\n".join(line for line in lines if not line.startswith("RUN "))
    )
    for line in lines:
        if line.startswith("RUN "):
            command = line.removeprefix("RUN ").strip()
            if command.startswith("["):  # the exec form, RUN ["uv", "sync"]
                command = shlex.join(json.loads(command))
            found += _shell_overrides(command)
    return found


def _python_overrides(source: str) -> list[Override]:
    """The overrides in a Python script CI runs: in its strings (not its
    docstrings), and --python, --python-version or -p as a word of a command
    list that runs uv."""
    tree = ast.parse(source)
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        )
        and node.body
        and isinstance(node.body[0], ast.Expr)
    }
    found: list[Override] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
            if id(node) in docstrings:
                continue
            found += _text_overrides(text)
            # --python with its value elsewhere: a list's next item, or an
            # f-string's next part.
            if re.search(r"(?<![\w-])--python(?:-version)?(?:=|\s*$)", text):
                found.append(Override(text, "--python in a command"))
            # A command line in a string ("uv run -p 3.13", f"uv run -p {v}").
            if re.search(r"(?<![\w/.-])uvx?(?:\.exe)?\s", text):
                try:
                    found += _shell_overrides(text)
                except ValueError:
                    found.append(Override(text, "a command it can't read"))
        elif isinstance(node, ast.List | ast.Tuple):
            words = [
                e.value
                for e in node.elts
                if isinstance(e, ast.Constant) and isinstance(e.value, str)
            ]
            if any(_is_uv(word) for word in words):
                found += [
                    Override(word, f"{word} in a uv command")
                    for word in words
                    if _short_python(word, "?") is not None
                ]
    return found


def _ci_files(root: Path) -> list[Path]:
    """The workflows, the composite actions, the Dockerfiles, and the scripts
    their commands run."""
    github = root / ".github"
    yaml_files = sorted(
        path
        for path in _walk(github, {"node_modules"})
        if path.suffix in {".yml", ".yaml"}
        and (path.parent == github / "workflows" or path.stem == "action")
    )
    # Local actions a workflow uses (uses: ./path), wherever they are.
    pending = list(yaml_files)
    while pending:
        for value in _strings(yaml.safe_load(_read(pending.pop()))).split("\n"):
            if not re.fullmatch(r"\./[\w./-]+", value.strip()):
                continue
            target = root / value.strip()
            for path in [target, target / "action.yml", target / "action.yaml"]:
                if path.is_file() and path not in yaml_files:
                    yaml_files.append(path)
                    pending.append(path)
    dockerfiles = sorted(
        path
        for path in _walk(root, _NOT_SOURCES)
        if path.name.startswith(("Dockerfile", "Containerfile"))
        or path.suffix in {".Dockerfile", ".Containerfile"}
    )
    commands = [_strings(yaml.safe_load(_read(path))) for path in yaml_files]
    commands += [
        line
        for path in dockerfiles
        for line in _read(path).replace("\\\n", " ").splitlines()
        if line.startswith("RUN ")
    ]
    # The scripts they name, and the scripts in scripts/ that those name.
    scripts: set[Path] = set()
    named = [(text, "") for text in commands]
    while named:
        text, within = named.pop()
        for match in re.finditer(r"((?:[\w.-]+/)+[\w.-]+\.(?:py|sh|bash))\b", text):
            path = root / match[1]
            if match[1].startswith(within) and path.is_file() and path not in scripts:
                scripts.add(path)
                named.append((_read(path), "scripts/"))
    return [*yaml_files, *dockerfiles, *sorted(scripts)]


def _strings(node: object) -> str:
    """Every string in a parsed workflow (its comments are gone): the run:
    blocks, and env: values such as SCRIPT: .../scripts/x.py."""
    if isinstance(node, dict):
        return "\n".join(_strings(value) for value in node.values())
    if isinstance(node, list):
        return "\n".join(_strings(item) for item in node)
    return node if isinstance(node, str) else ""


def _ci_overrides(root: Path) -> list[Found]:
    found = []
    for path in _ci_files(root):
        name = path.relative_to(root).as_posix()
        allowed = frozenset(value for file, value in ALLOWED if file == name)
        text = _read(path)
        if path.suffix in {".yml", ".yaml"}:
            overrides = _yaml_overrides(yaml.safe_load(text), allowed)
        elif path.name.startswith("Dockerfile"):
            overrides = _dockerfile_overrides(text)
        elif path.suffix == ".py":
            overrides = _python_overrides(text)
        else:
            overrides = _shell_overrides(text, allowed)
        found += [Found(name, *override) for override in overrides]
    return found


def test_ci_does_not_override_the_python():
    unexpected = [f for f in _ci_overrides(ROOT) if (f.file, f.value) not in ALLOWED]
    assert unexpected == [], (
        "CI overrides .python-version (see ALLOWED):\n"
        + "\n".join(map(str, unexpected))
    )


def test_every_allowed_override_is_still_there():
    found = {(f.file, f.value) for f in _ci_overrides(ROOT)}
    assert set(ALLOWED) <= found, set(ALLOWED) - found
    assert all(reason.strip() for reason in ALLOWED.values())


def test_the_checks_cover_every_workflow_and_the_scripts_ci_runs():
    names = {path.relative_to(ROOT).as_posix() for path in _ci_files(ROOT)}
    assert {f".github/workflows/{path.name}" for path in WORKFLOWS} <= names
    assert {
        "Dockerfile",
        "scripts/plugin_constraints.py",
        "scripts/mcp_stdio_smoke.py",
    } <= names


def test_no_other_python_version_file():
    """uv reads the nearest .python-version (or .python-versions) up from the
    working directory: another one would override the root's for a job that
    runs below it."""
    found = [
        path.relative_to(ROOT).as_posix()
        for path in _walk(ROOT, _NOT_SOURCES)
        if path.name in {".python-version", ".python-versions"}
    ]
    assert found == [".python-version"]


def _walk(directory: Path, skip: set[str]) -> Iterator[Path]:
    for path in directory.iterdir():
        if path.is_dir() and not path.is_symlink():
            if path.name not in skip:
                yield from _walk(path, skip)
        else:
            yield path


# Each sample is an override the checks must report; then what they must let
# through. The comment after each names the form.
SHELL_OVERRIDES = [
    "export UV_PYTHON=3.13",
    'echo "UV_PYTHON=3.13" >> "$GITHUB_ENV"',
    "UV_PYTHON=3.13 uv sync",
    "uv sync --python 3.13",
    "uv sync --python=3.13",
    'uv run --python "3.13" pytest',
    "uv venv --python python3.13 .venv",
    "uv pip compile --python-version 3.13 pyproject.toml",
    "uv sync -p 3.13",
    "uv sync -p3.13",
    "uv sync -p=3.13",
    "uv sync -qp 3.13",
    "uv run -p 3.13 pytest -p no:cacheprovider",
    "uvx -p 3.13 op-mcp --version",
    "uv tool run -p 3.13 op-mcp",
    "uv tool install -p 3.13 op-mcp",
    "uv --quiet run -p 3.13 pytest",
    "uv run --frozen --only-group audit -p 3.13 zizmor",
    "uv sync \\\n  --locked \\\n  -p 3.13",
    "if ! uv sync -p 3.13; then exit 1; fi",
    "version=$(uv run -p 3.13 python -V)",
    "uv run --unknown-option x -p 3.13 pytest",
    "uv run -x pytest",
    'args="--python 3.13"; uvx $args op-mcp',
    "args='-p 3.13' && uvx --python $args op-mcp",
    "args='-p 3.13'; uvx $args op-mcp",
    'args="--quiet -p3.13"; uvx $args op-mcp',
    'python=3.13; uv venv --python "$python" .venv',
    'uv venv --python 3.13 "$v"; uv pip install --python "$v" .',
    'uv pip install --python "$RUNNER_TEMP/elsewhere" .',
    "uv python install 3.13",
    "uv python install --reinstall 3.13",
    "uv python pin 3.13",
    "uvx python@3.13 -V",
    "uv run python3.13 -V",
    "uv tool run cpython@3.13",
    "echo 3.13 > .python-version",
    "echo 3.13 >> ./.python-version",
    "echo 3.13 | tee .python-version",
    "rm .python-version",
    "mv .python-version /tmp/x",
    "cp /tmp/x .python-version",
    "sed -i s/14/13/ .python-version",
    "echo ${#items[@]}; uv sync -p 3.13",
    'python=$(cat .python-version)\npython=3.13\nuv venv --python "$python" .venv',
    'python=$(cat .python-version); read -r python; uv venv --python "$python" .venv',
    'python=$(cat .python-version); uv venv --python "${python}0" .venv',
    'bash -c "uv sync -p 3.13"',
    "docker run --rm image sh -c 'uv run -p 3.13 pytest'",
    'eval "uv sync -p 3.13"',
    "uv sync -p ${{ matrix.python }}",
    'echo "a # b"; uv sync -p 3.13',
    'python -c "\nprint(1)\n"\nuv sync -p 3.13',
]
SHELL_ALLOWED = [
    "uv sync --locked --extra dev",
    "uv run pytest --mcp-era legacy -p no:cacheprovider -q",
    "uv run --frozen --only-group audit pip-audit -r req.txt -p x",
    'uvx --isolated --from "$wheel" python "$SCRIPT" -p x',
    'uv venv --python "$(cat .python-version)" .venv',
    "python=$(tr -d '[:space:]' < .python-version)\nuv venv --python \"$python\" .venv",
    "pinned=$(tr -d '[:space:]' < .python-version)\nargs=\"--python $pinned\"",
    'python=$(tr -d "[:space:]" < .python-version)\nuv venv --python "$python" "$v"\n'
    'uv pip install --python "$v" .',
    "uv venv .venv && uv pip install --python .venv .",
    "uv pip compile --python-platform linux pyproject.toml",
    "uv python install",
    "uv python pin",
    "uv python find",
    "uvx --python-preference only-managed op-mcp",
    "export UV_PYTHON_PREFERENCE=only-managed UV_PYTHON_DOWNLOADS=never",
    "cat .python-version; tr -d x < .python-version; cp .python-version /tmp/x",
    "# uv sync -p 3.13 (a comment)",
    "uv sync  # -p 3.13",
    "mkdir -p dist; read -p x; pytest -p no:cacheprovider",
    "uv run python3 -V",
    'opts="--locked --extra dev"; uv sync $opts',
    'pinned=$(cat .python-version); args="-p $pinned"; uvx $args op-mcp',
]


@pytest.mark.parametrize("script", SHELL_OVERRIDES)
def test_an_override_in_a_script_is_found(script: str):
    assert _shell_overrides(script)


@pytest.mark.parametrize("script", SHELL_ALLOWED)
def test_a_script_that_reads_python_version_passes(script: str):
    assert _shell_overrides(script) == []


def test_an_allowed_value_is_reported_but_its_venv_passes():
    """ALLOWED filters the value itself (and needs to see it); the venv made
    with it is not an override of its own."""
    script = 'uv venv --python "$NEXT" "$v"\nuv pip install --python "$v" .'
    assert {o.value for o in _shell_overrides(script, frozenset({"$NEXT"}))} == {
        "$NEXT"
    }
    assert {o.value for o in _shell_overrides(script)} == {"$NEXT", "$v"}


YAML_OVERRIDES = [
    {"env": {"UV_PYTHON": "3.13"}},
    {"jobs": {"a": {"env": {"UV_PYTHON": "${{ matrix.python }}"}}}},
    {"steps": [{"uses": "actions/setup-python@x", "with": {"python-version": "3.13"}}]},
    {"steps": [{"uses": "actions/setup-python@x", "with": {"python-version": "${{ x }}"}}]},
    {"steps": [{"uses": "actions/setup-python@x", "with": {"python-version-file": "a/.python-version"}}]},
    {"steps": [{"uses": "actions/setup-python@x", "with": {"python-version-file": "pyproject.toml"}}]},
    {"steps": [{"uses": "astral-sh/setup-uv@x", "with": {"python-version": "3.13"}}]},
    {"steps": [{"run": "uv sync -p 3.13"}]},
    {"runs": {"using": "composite", "steps": [{"run": "uv python install 3.13", "shell": "bash"}]}},
    {"env": {"ARGS": "--python 3.13"}},
    {"env": {"ARGS": "-p 3.13"}},
    {"env": {"ARGS": "-qp3.13"}},
    {"steps": [{"uses": "./x", "with": {"args": "--python=3.13"}}]},
    {"strategy": {"matrix": {"tool": ["python@3.13"]}}},
]  # fmt: skip
YAML_ALLOWED = [
    {"steps": [{"uses": "actions/setup-python@x"}]},
    {"steps": [{"uses": "actions/setup-python@x", "with": {"python-version-file": ".python-version"}}]},
    {"steps": [{"uses": "astral-sh/setup-uv@x", "with": {"enable-cache": False}}]},
    {"env": {"UV_PYTHON_PREFERENCE": "only-managed"}},
    {"env": {"ARGS": "--from op-mcp -q"}, "name": "mkdir-p and pip"},
    {"steps": [{"run": "uv sync --locked"}]},
    {"defaults": {"run": {"shell": "bash"}}},
]  # fmt: skip


@pytest.mark.parametrize("workflow", YAML_OVERRIDES)
def test_an_override_in_a_workflow_is_found(workflow: dict):
    assert _yaml_overrides(workflow)


@pytest.mark.parametrize("workflow", YAML_ALLOWED)
def test_a_workflow_without_an_override_passes(workflow: dict):
    assert _yaml_overrides(workflow) == []


@pytest.mark.parametrize(
    "dockerfile",
    [
        "ENV UV_PYTHON=3.13",
        "ENV PATH=/x \\\n    UV_PYTHON=3.13",
        "RUN uv sync --locked --python 3.13",
        "RUN --mount=type=cache,target=/root/.cache/uv \\\n    uv sync -p 3.13",
        "RUN uv python install 3.13",
        'RUN ["uv", "sync", "-p", "3.13"]',
    ],
)
def test_an_override_in_a_dockerfile_is_found(dockerfile: str):
    assert _dockerfile_overrides(dockerfile)


def test_a_dockerfile_without_an_override_passes():
    text = "# uv sync -p 3.13\nENV UV_PYTHON_DOWNLOADS=never\nRUN uv sync --locked --no-dev"
    assert _dockerfile_overrides(text) == []


@pytest.mark.parametrize(
    "source",
    [
        'subprocess.run(["uv", "sync", "--python", version])',
        'subprocess.run(["uv", "sync", "-p", version])',
        'subprocess.run(["uv", "sync", "-p3.13"])',
        'subprocess.run(["uv", "sync", "--python=3.13"])',
        'env = {"UV_PYTHON": "3.13"}',
        'os.environ["UV_PYTHON"] = version',
        'subprocess.run("uv sync --python 3.13", shell=True)',
        'subprocess.run(["uvx", "python@3.13"])',
        'subprocess.run(f"uv run --python {version} pytest", shell=True)',
        'subprocess.run(f"uv run -p {version} pytest", shell=True)',
        'subprocess.run("uv sync -p 3.13", shell=True)',
    ],
)
def test_an_override_in_a_python_script_is_found(source: str):
    assert _python_overrides(source)


def test_a_python_script_without_an_override_passes():
    source = '"""Runs `uvx --python 3.13 op-mcp`."""\nPYTHON = open(".python-version").read()\n'
    assert _python_overrides(source) == []


# A copy of the repository's CI with one override planted in a real file: the
# checks find it, in that file.
PLANTED = [
    (".github/workflows/ci.yml", "run: uv sync --locked --extra dev", "run: uv sync --locked --extra dev -p 3.13"),
    (".github/workflows/ci.yml", "uv run pytest --mcp-era legacy", "uv run --python=3.13 pytest --mcp-era legacy"),
    (".github/workflows/ci.yml", "      - name: Install dependencies\n",
     "      - uses: actions/setup-python@v5\n        with:\n          python-version: '3.13'\n"
     "      - name: Install dependencies\n"),
    (".github/workflows/ci.yml", "          enable-cache: true\n",
     "          enable-cache: true\n          python-version: '3.13'\n"),
    (".github/workflows/install-smoke.yml", 'args="--python $pinned"', 'args="--python 3.13"'),
    (".github/workflows/install-smoke.yml", "  UV_PYTHON_PREFERENCE: only-managed\n",
     "  UV_PYTHON_PREFERENCE: only-managed\n  UV_PYTHON: '3.13'\n"),
    (".github/workflows/install-smoke.yml", 'uvx --isolated $PYTHON_ARGS "op-mcp==$VERSION"',
     'uvx --isolated python@3.13 "op-mcp==$VERSION"'),
    (".github/workflows/canaries.yml", "python=$(tr -d '[:space:]' < .python-version)", "python=3.13"),
    (".github/workflows/newest-dependencies.yml", 'uv venv --python "$python" "$RUNNER_TEMP/newest"',
     'uv venv --python 3.13 "$RUNNER_TEMP/newest"'),
    (".github/workflows/integration.yml", "uv sync --locked --extra dev",
     "uv python install 3.13 && uv sync --locked --extra dev"),
    (".github/workflows/release.yml", "uv build --out-dir dist", "echo 3.13 > .python-version; uv build --out-dir dist"),
    ("Dockerfile", "uv sync --locked --no-dev --no-editable", "uv sync --locked --no-dev --no-editable -p 3.13"),
    ("Dockerfile", "ENV UV_PROJECT_ENVIRONMENT=", "ENV UV_PYTHON=3.13 UV_PROJECT_ENVIRONMENT="),
    ("scripts/mcp_stdio_smoke.py", "\nimport ", '\nUV = ["uv", "run", "-p", "3.13"]\nimport '),
]  # fmt: skip


@pytest.mark.parametrize(
    ("file", "old", "new"),
    PLANTED,
    ids=[f"{Path(file).name}-{i}" for i, (file, _, _) in enumerate(PLANTED)],
)
def test_an_override_planted_in_ci_is_found(
    tmp_path: Path, file: str, old: str, new: str
):
    for path in _ci_files(ROOT):
        copy = tmp_path / path.relative_to(ROOT)
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, copy)
    before = _ci_overrides(tmp_path)
    text = _read(tmp_path / file)
    assert old in text, f"{file} no longer has {old!r}: update the sample"
    (tmp_path / file).write_text(text.replace(old, new, 1), encoding="utf-8")
    new_found = [f for f in _ci_overrides(tmp_path) if f not in before]
    assert new_found, f"{new!r} in {file} isn't found"
    assert {f.file for f in new_found} == {file}


def test_a_local_action_a_workflow_uses_is_checked(tmp_path: Path):
    """A composite action outside .github/, found through `uses: ./path`."""
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text(
        "jobs:\n  a:\n    steps:\n      - uses: ./tools/setup\n", encoding="utf-8"
    )
    action = tmp_path / "tools" / "setup" / "action.yml"
    action.parent.mkdir(parents=True)
    action.write_text(
        "runs:\n  using: composite\n  steps:\n"
        "    - run: uv sync -p 3.13\n      shell: bash\n",
        encoding="utf-8",
    )
    assert _ci_overrides(tmp_path) == [
        Found("tools/setup/action.yml", "3.13", "uv -p 3.13")
    ]
