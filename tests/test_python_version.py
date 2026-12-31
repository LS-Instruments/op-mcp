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

The Claude Desktop extension (bundle/, #203) pins the same Python its own
way (ADR 0007, Q2): its .python-version, a `requires-python` capped at the
next minor version, and the manifest's `compatibility.runtimes.python`, with
no --python in the command Desktop runs.
"""

import ast
import copy
import functools
import json
import posixpath
import re
import shlex
import shutil
import subprocess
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


# Each file is parsed once per text, though several checks read it.
@functools.cache
def _load_yaml(text: str) -> object:
    return yaml.load(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))


@functools.cache
def _nodes(source: str) -> list[ast.AST]:
    """Every node of a Python source's tree."""
    return list(ast.walk(ast.parse(source)))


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
        # setup-uv / setup-python input, in any case
        if re.search(r"(?i)^\s*python-version\s*:", line)
        or re.search(r"--python[ =]+[\"']?\d", line)  # uv ... --python 3.x
        or re.search(r"(?i)\bpython[ :-]?v?3\.\d+", line)  # Python 3.x, python:3.x
    ]
    assert problems == [], f"{workflow.name} names a Python version: {problems}"


_NEXT = "${{ steps.next.outputs.next }}"


def _next_problems(workflow: dict) -> list[str]:
    """Where the canary's NEXT could come from, other than the `next` step
    that derives it from .python-version: ALLOWED lets `--python "$NEXT"`
    through whatever NEXT holds."""
    problems = (
        [] if "NEXT" not in (workflow.get("env") or {}) else ["the workflow's env"]
    )
    for job_id, job in workflow["jobs"].items():
        if "NEXT" in (job.get("env") or {}):
            problems.append(f"job {job_id}'s env")
        for step in job.get("steps", []):
            name = step.get("name", step.get("id", "a step"))
            env = step.get("env") or {}
            if env.get("NEXT", _NEXT) != _NEXT:
                problems.append(f"{name}: NEXT: {env['NEXT']!r}")
            code = _strip_comments(step.get("run", ""))
            if re.search(r"\$\{?NEXT\b", code) and "NEXT" not in env:
                problems.append(f"{name} uses NEXT without its env")
            if re.search(r"(?<![\w$])NEXT\+?=", code) or re.search(
                r"\b(?:read|for|select|mapfile|readarray|getopts|export|declare"
                r"|local|typeset)\b[^\n;|&]*\bNEXT\b",
                code,
            ):
                problems.append(f"{name} sets NEXT")
            if step.get("id") == "next" and not (
                "< .python-version" in code
                and "minor + 1" in code
                and "GITHUB_OUTPUT" in code
            ):
                problems.append(f"{name} doesn't derive next from .python-version")
    if not any(
        s.get("id") == "next" for j in workflow["jobs"].values() for s in j["steps"]
    ):
        problems.append("no step derives next")
    return problems


def test_the_canary_takes_next_only_from_python_version():
    canary = _load_yaml(_read(ROOT / ".github" / "workflows" / CANARY))
    assert _next_problems(canary) == []


def _set_step_env(canary: dict) -> None:
    canary["jobs"]["canary"]["steps"][-2]["env"]["NEXT"] = "3.13"


def _set_job_env(canary: dict) -> None:
    canary["jobs"]["canary"]["env"] = {"NEXT": "3.13"}


def _assign_in_run(canary: dict) -> None:
    step = canary["jobs"]["canary"]["steps"][-2]
    step["run"] = "NEXT=3.13\n" + step["run"]


def _write_to_github_env(canary: dict) -> None:
    step = canary["jobs"]["canary"]["steps"][2]
    step["run"] += 'echo "NEXT=3.13" >> "$GITHUB_ENV"\n'


def _hard_code_next(canary: dict) -> None:
    step = next(s for s in canary["jobs"]["canary"]["steps"] if s.get("id") == "next")
    step["run"] = 'echo "next=3.15" >> "$GITHUB_OUTPUT"'


@pytest.mark.parametrize(
    "mutate",
    [
        _set_step_env,
        _set_job_env,
        _assign_in_run,
        _write_to_github_env,
        _hard_code_next,
    ],
)
def test_a_next_set_elsewhere_is_found(mutate: Callable[[dict], None]):
    canary = copy.deepcopy(_load_yaml(_read(ROOT / ".github" / "workflows" / CANARY)))
    assert isinstance(canary, dict)
    mutate(canary)
    assert _next_problems(canary)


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


def _next_minor() -> str:
    major, minor = PYTHON.split(".")
    return f"{major}.{int(minor) + 1}"


def test_the_bundle_pins_the_supported_python():
    """The bundle's project picks the Python Claude Desktop's uv installs:
    its .python-version, and a cap in its private requires-python, so that no
    uv picks a newer one (ADR 0007, Q2). The cap is only there: the published
    package's requires-python stays a floor (above)."""
    bundle = ROOT / "bundle"
    assert _read(bundle / ".python-version").strip() == PYTHON
    project = tomllib.loads(_read(bundle / "pyproject.toml"))["project"]
    assert project["requires-python"] == f">={PYTHON},<{_next_minor()}"


def test_the_bundle_manifest_names_the_supported_python():
    """`compatibility.runtimes.python`, the same range (ADR 0007, Q2;
    Desktop reads it only for `python` bundles today), and no --python in
    the command: it would stop Desktop's frozen start."""
    manifest = json.loads(_read(ROOT / "bundle" / "manifest.json"))
    runtimes = manifest["compatibility"]["runtimes"]
    assert runtimes == {"python": f">={PYTHON} <{_next_minor()}"}
    config = manifest["server"]["mcp_config"]
    words = [*config["args"], *config.get("env", {}).values()]
    assert not any(re.match(r"-p$|--python", word) for word in words), words
    assert not any(_UV_PYTHON.search(name) for name in config.get("env", {}))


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
#   a Dockerfile ENV, a Python keyword argument), or setup-uv's
#   `python-version` input, which sets it (input names in any case: the
#   runner matches them case-insensitively);
# - `--python X` / `--python=X`, and `--python-version X` (the Python
#   `uv pip compile` resolves for), anywhere in a script or a value, so also
#   in a variable that a uv command expands later;
# - uv's short form `-p X`, `-pX`, `-p=X` or `-qp X`, in a uv command, up to
#   the command `uv run` or `uvx` starts (a later -p is that command's), and
#   in a value a uv command may expand later: `NAME=value`, `NAME=( ... )`,
#   `set -- ...`, an env: or with: value, or, in a Python script that runs
#   uv, a list that starts with a uv subcommand or an option. There a -p
#   after another command (`mkdir -p build`), or with a value no Python
#   request has (pytest's `-p no:cacheprovider`, docker's `-p 8080:80`), is
#   that command's;
# - `uv python install X` and `uv python pin X`, in a script or a value;
# - a Python request as the command, `uvx python@3.13`;
# - actions/setup-python's `python-version`, or a `python-version-file` other
#   than .python-version;
# - `requires-python` in a script's inline metadata (`# /// script`, PEP
#   723): `uv run scripts/x.py` picks a Python that satisfies it;
# - a step or a script that writes, moves or deletes .python-version, or
#   another .python-version file in the repository.
#
# Heredoc bodies are read as a script when a shell runs them (`bash <<EOF`,
# Dockerfile `RUN <<EOF`), and as text otherwise, so prose in a step summary
# isn't parsed as shell.
#
# X passes when it reads .python-version unchanged: it is
# `$(cat .python-version)`, `$(< .python-version)` or
# `$(tr -d '[:space:]' < .python-version)`, or a shell variable that every
# assignment in the same script (comments aside) sets to one of them, or a
# virtual environment the same script created with `uv venv` on such an X.
# Anything else is reported, so an override the checks can't follow fails
# the test rather than passing it: name it in ALLOWED, with the reason it
# must stay.

#: (file, value) -> why that override stays.
ALLOWED = {
    (
        ".github/workflows/python-canary.yml",
        "$NEXT",
    ): "the canary tries the next Python on purpose; the job derives NEXT from"
    " .python-version (test_the_canary_takes_next_only_from_python_version)",
    (
        ".github/workflows/newest-dependencies.yml",
        "$RUNNER_TEMP/newest",
    ): "the virtual environment the job's install step creates on"
    " .python-version; the steps after it use it",
    (
        "tests/test_release_candidate_script.py",
        "3.14",
    ): "test data: the release notes' install command, which pins the Python"
    ' as every uvx example does (CLAUDE.md, "Python"); CI names the file'
    " only to leave it out of the legacy-era run",
    # release_candidate.py test (#566) installs the published candidate as a
    # person would, pinned to the Python of the tag's .python-version, which
    # Session.python() reads (git show <tag>:.python-version).
    (
        "scripts/release_candidate_checks.py",
        "--python",
    ): "uvx and uv tool install of the candidate, pinned to Session.python(),"
    ' the tag\'s .python-version, as every uvx example is (CLAUDE.md, "Python")',
    (
        "scripts/release_candidate_checks.py",
        "`uvx --python ",
    ): "the report's note naming the command it ran, with the same pin",
    (
        "scripts/release_candidate_checks.py",
        "",
    ): "the same note's f-string: its value is Session.python()",
    (
        "scripts/release_candidate_checks.py",
        "UV_PYTHON",
    ): "child_env removes it, so the caller's environment can't override the pin",
    (
        "scripts/behaviour_check.py",
        "--python",
    ): "uvx of the candidate, pinned to .python-version, which it reads (#634)",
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
# A value no Python request has: pytest's -p no:cacheprovider, docker's
# -p 8080:80 (a Windows path, C:\ or C:/, doesn't match).
_NOT_A_PYTHON = re.compile(r"\w+:\w")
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


# The forms that read .python-version unchanged.
_READ_PYTHON_VERSION = (
    r"\$\((?:cat\s+|<\s*|tr\s+-d\s+(?P<q>['\"])\[:space:\](?P=q)\s*<\s*)"
    r"\.python-version\s*\)"
)


def _reads_python_version(value: str, script: str) -> bool:
    """Whether a value is .python-version, read unchanged in this script: it is
    `$(cat .python-version)`, `$(< .python-version)` or `$(tr -d '[:space:]'
    < .python-version)`, or a variable that every assignment in the script
    (comments aside) sets to one of them, and that read, for or the like
    don't set. A value derived from the file (`$(sed ... .python-version)`,
    `"${python}0"`) is another version."""
    if re.fullmatch(_READ_PYTHON_VERSION, value):
        return True
    variable = re.fullmatch(r"\$\{?(\w+)\}?", value)
    if not variable:
        return False
    name = variable[1]
    code = _strip_comments(script)
    # A lookahead, so a later assignment on the same line is seen too.
    assignments = re.findall(rf"(?<![\w$]){name}(\+?)=(?=(.*))", code)
    return (
        bool(assignments)
        and all(
            not plus
            and re.match(
                rf"(?P<o>[\"']?){_READ_PYTHON_VERSION}(?P=o)(?:$|[\s;&|])", assigned
            )
            for plus, assigned in assignments
        )
        and not re.search(
            rf"\b(?:read|for|select|mapfile|readarray|getopts|-v)\b[^\n;|&]*\b{name}\b",
            code,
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


# A heredoc operator, <<EOF, <<-'EOF' or <<"EOF", not a here-string (<<<).
_HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)\s*(['\"]?)([A-Za-z_]\w*)\2")
_SHELLS = {"sh", "bash", "dash", "zsh", "ksh", "eval"}


def _heredoc_operators(
    line: str, quote: str
) -> tuple[list[tuple[int, str, bool]], str]:
    """The heredoc operators in a line, outside quotes and comments (where it
    starts, its delimiter, whether <<- strips the body's tabs), and the quote
    still open at the line's end."""
    found: list[tuple[int, str, bool]] = []
    previous = " "
    i = 0
    while i < len(line):
        char = line[i]
        if quote == "'":
            quote = "" if char == "'" else quote
        elif char == "\\":
            i += 2
            previous = "x"
            continue
        elif quote == '"':
            quote = "" if char == '"' else quote
        elif char in "'\"":
            quote = char
        elif char == "#" and previous in " \t;&|()":
            break
        elif match := _HEREDOC.match(line, i):
            found.append((i, match[3], match[1] == "-"))
            i = match.end()
            previous = "x"
            continue
        previous = char
        i += 1
    return found, quote


def _heredocs(script: str) -> tuple[str, list[tuple[str, str]]]:
    """The script without its heredoc bodies, and each body with the text
    before its operator: an apostrophe in a step summary's prose isn't a
    quote. A body whose delimiter never comes stays in the script."""
    lines = script.split("\n")
    kept: list[str] = []
    bodies: list[tuple[str, str]] = []
    quote = ""
    i = 0
    while i < len(lines):
        line = lines[i]
        kept.append(line)
        i += 1
        operators, quote = _heredoc_operators(line, quote)
        for start, delimiter, strip_tabs in operators:
            end = next(
                (
                    j
                    for j in range(i, len(lines))
                    if (lines[j].lstrip("\t") if strip_tabs else lines[j]) == delimiter
                ),
                None,
            )
            if end is None:
                break
            bodies.append((line[:start], "\n".join(lines[i:end])))
            i = end + 1
    return "\n".join(kept), bodies


def _heredoc_overrides(
    before: str, body: str, allowed: frozenset[str]
) -> list[Override]:
    """A heredoc body: a script when a shell runs it (`bash <<EOF`, or nothing
    before it, as in a Dockerfile's `RUN <<EOF`), text otherwise."""
    try:
        words = [word for line in _lines(before) for word in line]
    except ValueError:
        words = before.split()
    commands = [w for w in words if not set(w) <= _SEPARATORS]
    if commands and not any(Path(w).name in _SHELLS for w in commands):
        return _text_overrides(body)
    try:
        return _shell_overrides(body, allowed)
    except ValueError:
        return [Override(body, "a script it can't read")]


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
        elif word == "--":  # the end of uv's options: `uv run -- ruff check`
            if run_like:
                if _VERSIONED_PYTHON.fullmatch(following):
                    yield Override(following, f"uv runs {following}")
                return
            positional += words[i + 1 : -1]
            break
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

    script, heredocs = _heredocs(script)
    found = [
        Override("UV_PYTHON", "UV_PYTHON")
        for _ in _UV_PYTHON.finditer(_strip_comments(script))
    ]
    for before, body in heredocs:
        found += _heredoc_overrides(before, body, allowed)
    for words in _lines(script):
        for i, word in enumerate(words[:-1]):  # > .python-version, >> .python-version
            if (
                set(word) <= _SEPARATORS
                and ">" in word
                and Path(words[i + 1]).name == ".python-version"
            ):
                found.append(Override(words[i + 1], f"{word} {words[i + 1]}"))
            # A bash array, args=(-p 3.13): its words, for a uv later.
            if re.fullmatch(r"\w+\+?=", word) and words[i + 1] == "(":
                rest = words[i + 2 :]
                end = next(
                    (
                        j
                        for j, w in enumerate(rest)
                        if set(w) <= _SEPARATORS and ")" in w
                    ),
                    len(rest),
                )
                array = rest[:end]
                found += _argv_overrides(array, accepted, options_only=False)
        for command in _commands(words):
            if command[0] == "set" and "--" in command:  # set -- -p 3.13; uv "$@"
                arguments = command[command.index("--") + 1 :]
                found += _argv_overrides(arguments, accepted, options_only=False)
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
                found += [
                    Override(v, f"--python {v}") for v in values if not accepted(v)
                ]
                # args=-p3.13 or args="-p 3.13", for a uv later
                if re.match(r"\w+\+?=", word):
                    found += _value_overrides(word.split("=", 1)[1], accepted)
                found += [
                    Override(m, f"Python request {m}")
                    for m in _PYTHON_REQUEST.findall(word)
                ]
            for i, word in enumerate(command):
                if _is_uv(word):
                    found += _uv_overrides(command, i, accepted, allowed, venvs)
    return found


def _argv_overrides(
    command: list[str], accepted: Callable[[str], bool], options_only: bool
) -> list[Override]:
    """The overrides in words a uv command may take: a uv command's own, an
    assignment's value, and -p. With options_only, -p counts only when the
    words start with an option or a variable (args: -p 3.13, $UV sync -p
    3.13), not after another command (mkdir -p build)."""
    if not command:
        return []
    uv = next((i for i, word in enumerate(command) if _is_uv(word)), None)
    if uv is not None:
        return list(_uv_overrides(command, uv, accepted, frozenset(), set()))
    found: list[Override] = []
    for word in command:
        if re.match(r"\w+\+?=", word):
            found += _value_overrides(word.split("=", 1)[1], accepted)
    if options_only and not command[0].startswith(("-", "$")):
        return found
    for word, following in zip(command, [*command[1:], ""], strict=True):
        value = _short_python(word, following)
        if (
            value  # not a lone -p, whose value is elsewhere
            and not accepted(value)
            and not _NOT_A_PYTHON.search(value)
        ):
            found.append(Override(value, f"-p {value}"))
    return found


def _value_overrides(value: str, accepted: Callable[[str], bool]) -> list[Override]:
    """The overrides in a value a uv command may expand later (args="-p
    3.13", an env: or with: value): -p in a list of options, and whatever a uv
    command in it overrides (`uv python install 3.13`). --python is found in
    every word, by the callers."""
    try:
        lines = list(_lines(value))
    except ValueError:  # prose, with an apostrophe: the words as they are
        lines = [value.split()]
    return [
        override
        for words in lines
        for command in _commands(words)
        for override in _argv_overrides(command, accepted, options_only=True)
    ]


def _text_overrides(text: str) -> list[Override]:
    """The overrides in a value that isn't a script: an env: or with: value,
    a Python string, a heredoc's text."""

    def accepted(value: str) -> bool:
        return _reads_python_version(value, text)

    found = [Override("UV_PYTHON", "UV_PYTHON") for _ in _UV_PYTHON.finditer(text)]
    found += [
        Override(value, f"--python {value}")
        for value in _EMBEDDED_PYTHON.findall(text)
        if not accepted(value)
    ]
    found += _value_overrides(text, accepted)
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
                # The runner matches input names case-insensitively
                # (INPUT_<NAME in upper case>): Python-Version sets python-version.
                inputs = {str(k).lower(): v for k, v in value.items()}
                if (
                    "python-version" in inputs
                ):  # setup-python's, or setup-uv's (UV_PYTHON)
                    found.append(
                        Override(str(inputs["python-version"]), "python-version input")
                    )
                file = inputs.get("python-version-file", ".python-version")
                if file != ".python-version":
                    found.append(Override(str(file), "python-version-file input"))
            found += _yaml_overrides(value, allowed)
    elif isinstance(node, list):
        for item in node:
            found += _yaml_overrides(item, allowed)
    elif isinstance(node, str):
        found += _text_overrides(node)
    return found


# A RUN instruction: instructions are case-insensitive, and may be indented.
_RUN = re.compile(r"(?i)\s*RUN\s")


def _is_dockerfile(path: Path) -> bool:
    name = path.name.lower()
    return name.startswith(("dockerfile", "containerfile")) or path.suffix.lower() in {
        ".dockerfile",
        ".containerfile",
    }


def _dockerfile_overrides(text: str) -> list[Override]:
    """The overrides in a Dockerfile: its RUN commands, with their heredoc
    bodies (RUN <<EOF), are scripts; the rest is text."""
    lines = text.replace("\\\n", " ").splitlines()
    other: list[str] = []
    found: list[Override] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if line.lstrip().startswith("#"):
            continue
        if not (run := _RUN.match(line)):
            other.append(line)
            continue
        command = line[run.end() :].strip()
        while flag := re.match(r"--\S+\s*", command):  # --mount=..., --network=...
            command = command[flag.end() :]
        if command.startswith("["):  # the exec form, RUN ["uv", "sync"]
            command = shlex.join(json.loads(command))
        else:
            for _, delimiter, _ in _heredoc_operators(command, "")[0]:
                while i < len(lines):  # the body, up to its delimiter
                    command += "\n" + lines[i]
                    i += 1
                    if lines[i - 1].lstrip("\t") == delimiter:
                        break
        found += _shell_overrides(command)
    return _text_overrides("\n".join(other)) + found


# PEP 723's reference regex for an inline metadata block.
_SCRIPT_BLOCK = re.compile(
    r"(?m)^# /// (?P<type>[a-zA-Z0-9-]+)$\s(?P<content>(^#(| .*)$\s)+)^# ///$"
)


def _script_metadata_overrides(source: str) -> list[Override]:
    """A `# /// script` block's requires-python, whatever it says: `uv run
    scripts/x.py` picks a Python that satisfies it, and ignores
    .python-version when that doesn't."""
    found: list[Override] = []
    for block in _SCRIPT_BLOCK.finditer(source):
        if block["type"] != "script":
            continue
        content = "".join(
            line[2:] if line.startswith("# ") else line[1:]
            for line in block["content"].splitlines(keepends=True)
        )
        try:
            metadata = tomllib.loads(content)
        except tomllib.TOMLDecodeError:
            found.append(Override(block[0], "inline metadata it can't read"))
            continue
        if "requires-python" in metadata:
            value = str(metadata["requires-python"])
            found.append(Override(value, "requires-python in the inline metadata"))
    return found


# Calls that write, move or delete the path they are called on.
_PATH_WRITES = {
    "write_text", "write_bytes", "unlink", "rename", "replace", "touch",
    "symlink_to", "hardlink_to",
}  # fmt: skip
# os and shutil functions that write, move or delete a path among their
# arguments, and its position (None: any).
_FILE_WRITES: dict[str, int | None] = {
    "copy": 1, "copy2": 1, "copyfile": 1, "move": None, "rename": None,
    "replace": None, "remove": 0, "unlink": 0, "symlink": 1, "link": 1,
}  # fmt: skip


def _is_python_version_path(node: ast.AST) -> bool:
    """A path to .python-version: the string, root / it, or Path(it)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return Path(node.value).name == ".python-version"
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return _is_python_version_path(node.right)
    if isinstance(node, ast.Call):
        function = node.func
        name = function.attr if isinstance(function, ast.Attribute) else None
        name = function.id if isinstance(function, ast.Name) else name
        if name in {"Path", "PurePath", "joinpath"}:
            return any(_is_python_version_path(arg) for arg in node.args[-1:])
    return False


def _writes_python_version_call(call: ast.Call) -> bool:
    function = call.func
    if isinstance(function, ast.Attribute):
        if function.attr in _PATH_WRITES and _is_python_version_path(function.value):
            return True
        if function.attr == "open" and _is_python_version_path(function.value):
            mode = call.args[0] if call.args else None  # Path(...).open("w")
            return _writing_mode(mode, call)
    name = function.attr if isinstance(function, ast.Attribute) else None
    name = function.id if isinstance(function, ast.Name) else name
    if name == "open" and call.args and _is_python_version_path(call.args[0]):
        return _writing_mode(call.args[1] if len(call.args) > 1 else None, call)
    if name in _FILE_WRITES:
        position = _FILE_WRITES[name]
        if isinstance(function, ast.Attribute) and not (
            isinstance(function.value, ast.Name)
            and function.value.id in {"os", "shutil"}
        ):  # a method of something else, such as text.replace(...)
            return False
        arguments = (
            call.args if position is None else call.args[position : position + 1]
        )
        return any(_is_python_version_path(arg) for arg in arguments)
    return False


def _writing_mode(mode: ast.AST | None, call: ast.Call) -> bool:
    mode = next((k.value for k in call.keywords if k.arg == "mode"), mode)
    if mode is None:
        return False
    if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
        return bool(set(mode.value) & set("wax+"))
    return True  # a mode it can't read


# uv's subcommands, but `python`, which is also a program (["python", "-m", ...]).
_UV_COMMANDS = {
    "add", "build", "cache", "export", "init", "lock", "pip", "publish", "remove",
    "run", "self", "sync", "tool", "tree", "venv", "version",
}  # fmt: skip


def _docstrings(nodes: list[ast.AST]) -> set[int]:
    return {
        id(node.body[0].value)
        for node in nodes
        if isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        )
        and node.body
        and isinstance(node.body[0], ast.Expr)
    }


def _python_overrides(source: str) -> list[Override]:
    """The overrides in a Python script CI runs: its inline metadata, its
    strings (not its docstrings), a UV_PYTHON keyword argument, the uv
    commands its lists hold, -p in any list when it runs uv, and a call that
    writes .python-version."""
    nodes = _nodes(source)
    docstrings = _docstrings(nodes)
    # The names of a command-line option: parser.add_argument("--python").
    option_names = {
        id(argument)
        for node in nodes
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"add_argument", "add_option"}
        for argument in node.args
    }
    runs_uv = any(
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and (
            _is_uv(node.value) or re.search(r"(?<![\w/.-])uvx?(?:\.exe)?\s", node.value)
        )
        for node in nodes
    )

    def accepted(value: str) -> bool:  # a list's words are passed as they are
        return False

    found = _script_metadata_overrides(source)
    for node in nodes:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
            if id(node) in docstrings:
                continue
            found += _text_overrides(text)
            # --python with its value elsewhere: a list's next item, or an
            # f-string's next part.
            if id(node) not in option_names and re.search(
                r"(?<![\w-])--python(?:-version)?(?:=|\s*$)", text
            ):
                found.append(Override(text, "--python in a command"))
            # A command line in a string ("uv run -p 3.13", f"uv run -p {v}").
            if re.search(r"(?<![\w/.-])uvx?(?:\.exe)?\s", text):
                try:
                    found += _shell_overrides(text)
                except ValueError:
                    found.append(Override(text, "a command it can't read"))
        elif isinstance(node, ast.keyword) and node.arg == "UV_PYTHON":
            # dict(os.environ, UV_PYTHON=...), os.environ.update(UV_PYTHON=...)
            found.append(Override("UV_PYTHON", "UV_PYTHON"))
        elif isinstance(node, ast.Call) and _writes_python_version_call(node):
            found.append(Override(".python-version", "writes .python-version"))
        elif isinstance(node, ast.List | ast.Tuple):
            # "$?": a word it can't read, kept so the positions don't shift.
            words = [
                e.value
                if isinstance(e, ast.Constant) and isinstance(e.value, str)
                else "$?"
                for e in node.elts
            ]
            if any(_is_uv(word) for word in words):
                found += _argv_overrides(words, accepted, options_only=False)
            elif runs_uv and words:
                # Words a uv command may be built from later (UV + [...]): a
                # uv subcommand and its options, or options. Another
                # program's list (["mkdir", "-p", "build"]) is its own.
                subcommand = words[0] in _UV_COMMANDS or words[:2] in (
                    ["python", "install"],
                    ["python", "pin"],
                )
                if subcommand:
                    found += _uv_overrides(
                        ["uv", *words], 0, accepted, frozenset(), set()
                    )
                elif words[0].startswith(("-", "$")):
                    found += _argv_overrides(words, accepted, options_only=False)
    return found


def _repo_files(root: Path) -> list[Path]:
    """The repository's files as git sees them: tracked, or new and not
    ignored, so not an agent's worktree under .claude/worktrees/, build/ or
    dist/. Outside a git checkout of its own (a copy in tmp_path), every
    file."""

    def git(*arguments: str) -> str:
        return subprocess.run(
            ["git", *arguments],
            cwd=root,
            capture_output=True,
            check=True,
            text=True,
            encoding="utf-8",
        ).stdout

    try:
        top = git("rev-parse", "--show-toplevel").strip()
        out = git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
    except OSError, subprocess.CalledProcessError:
        top, out = "", ""
    if not top or Path(top).resolve() != root.resolve():
        return sorted(_walk(root, _NOT_SOURCES))
    return sorted(
        root / name for name in out.split("\0") if name and (root / name).is_file()
    )


_SCRIPT_SUFFIXES = {".py", ".sh", ".bash"}


def _is_script(path: Path) -> bool:
    """A .py, .sh or .bash file, or one with no suffix that starts with #!."""
    if path.suffix:
        return path.suffix in _SCRIPT_SUFFIXES
    try:
        with path.open("rb") as file:
            return file.read(2) == b"#!"
    except OSError:
        return False


def _working_directories(node: object) -> Iterator[str]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "working-directory" and isinstance(value, str):
                yield value
            yield from _working_directories(value)
    elif isinstance(node, list):
        for item in node:
            yield from _working_directories(item)


def _named_scripts(
    text: str, bases: list[str], scripts: dict[str, Path], modules: dict[str, Path]
) -> set[Path]:
    """The scripts a text names: by a path, relative to any of the bases (the
    root, scripts/, a working-directory, the script's own directory), with
    or without a directory or an extension, or as `-m dotted.module`."""
    found = set()
    for token in re.findall(r"[\w./-]+", text):
        for base in bases:
            name = posixpath.normpath(posixpath.join(base, token.lstrip("/")))
            if name in scripts:
                found.add(scripts[name])
    for module in re.findall(
        r"(?<![\w-])-m[\"']?\s*,?\s*[\"']?([A-Za-z_][\w.]*)", text
    ):
        found |= {modules[m] for m in [module, f"src.{module}"] if m in modules}
    return found


def _code_text(path: Path) -> str:
    """The text a script runs, where the names of the scripts it runs are: a
    Python script's strings (not its docstrings or comments), a shell script
    without its comments, a Dockerfile without its comment lines."""
    text = _read(path)
    if _is_dockerfile(path):
        return "\n".join(
            line for line in text.splitlines() if not line.lstrip().startswith("#")
        )
    if path.suffix != ".py" and not re.match(r"#!.*python", text):
        return _strip_comments(text)
    try:
        nodes = _nodes(text)
    except SyntaxError:
        return text
    docstrings = _docstrings(nodes)
    return "\n".join(
        node.value
        for node in nodes
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    )


def _imported_scripts(path: Path, scripts: dict[str, Path], root: Path) -> set[Path]:
    """The modules next to a stand-alone Python script that it imports (not a
    package's: the package isn't a script CI runs)."""
    if (path.parent / "__init__.py").exists():
        return set()
    try:
        nodes = _nodes(_read(path))
    except SyntaxError:
        return set()
    found = set()
    for node in nodes:
        directory = path.parent
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            for _ in range(max(node.level - 1, 0)):
                directory = directory.parent
            modules = [node.module] if node.module else []
            modules += [
                f"{node.module or ''}.{alias.name}".lstrip(".") for alias in node.names
            ]
        else:
            continue
        for module in modules:
            candidate = directory / (module.replace(".", "/") + ".py")
            name = (
                candidate.relative_to(root).as_posix()
                if candidate.is_relative_to(root)
                else ""
            )
            if name in scripts:
                found.add(scripts[name])
    return found


def _ci_files(root: Path) -> list[Path]:
    """The workflows, the composite actions, the Dockerfiles, every script in
    scripts/, and the scripts any of them run: named by a path, run as a
    module, or imported from next to them."""
    files = _repo_files(root)
    github = root / ".github"
    yaml_files = sorted(
        path
        for path in files
        if path.suffix in {".yml", ".yaml"}
        and path.is_relative_to(github)
        and (path.parent == github / "workflows" or path.stem == "action")
    )
    # Local actions a workflow uses (uses: ./path), wherever they are.
    actions = list(yaml_files)
    while actions:
        for value in _strings(_load_yaml(_read(actions.pop()))).split("\n"):
            if not re.fullmatch(r"\./[\w./-]+", value.strip()):
                continue
            target = root / value.strip()
            for path in [target, target / "action.yml", target / "action.yaml"]:
                if path.is_file() and path not in yaml_files:
                    yaml_files.append(path)
                    actions.append(path)
    dockerfiles = sorted(path for path in files if _is_dockerfile(path))
    parsed = [_load_yaml(_read(path)) for path in yaml_files]
    bases = ["", "scripts"] + sorted(
        directory
        for workflow in parsed
        for directory in _working_directories(workflow)
        if (root / directory).is_dir()
    )
    commands = [_strings(workflow) for workflow in parsed]
    commands += [_code_text(path) for path in dockerfiles]
    relative = {path.relative_to(root).as_posix(): path for path in files}
    scripts_by_name = {
        name: path for name, path in relative.items() if _is_script(path)
    }
    modules = {
        name.removesuffix(".py").removesuffix("/__main__").replace("/", "."): path
        for name, path in relative.items()
        if name.endswith(".py")
    }
    found = {
        path for name, path in scripts_by_name.items() if name.startswith("scripts/")
    }
    pending: list[tuple[str, list[str], Path | None]] = [
        (text, bases, None) for text in commands
    ] + [(_code_text(path), bases, path) for path in found]
    while pending:
        text, text_bases, path = pending.pop()
        named = _named_scripts(text, text_bases, scripts_by_name, modules)
        if path is not None:
            own = path.parent.relative_to(root).as_posix()
            named |= _named_scripts(text, [own], scripts_by_name, modules)
            if path.suffix == ".py":
                named |= _imported_scripts(path, scripts_by_name, root)
        for script in named - found:
            found.add(script)
            pending.append((_code_text(script), bases, script))
    return [*yaml_files, *dockerfiles, *sorted(found)]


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
            overrides = _yaml_overrides(_load_yaml(text), allowed)
        elif _is_dockerfile(path):
            overrides = _dockerfile_overrides(text)
        elif path.suffix == ".py" or re.match(r"#!.*python", text):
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
    assert (
        {
            "Dockerfile",
            "scripts/plugin_constraints.py",
            "scripts/mcp_stdio_smoke.py",
            "scripts/run_evals.py",  # in scripts/, though no workflow runs it
            "openproject_mcp/utils/tool_sizes.py",  # python -m openproject_mcp.utils.tool_sizes
        }
        <= names
    )


def test_no_other_python_version_file():
    """uv reads the nearest .python-version (or .python-versions) up from the
    working directory: another one would override the root's for a job that
    runs below it. The bundle's (ADR 0007, Q2) is the one other: it pins the
    Python Claude Desktop's uv picks, and holds the root's version."""
    found = [
        path.relative_to(ROOT).as_posix()
        for path in _repo_files(ROOT)
        if path.name in {".python-version", ".python-versions"}
    ]
    assert found == [".python-version", "bundle/.python-version"]
    assert _read(ROOT / "bundle" / ".python-version").strip() == PYTHON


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
    # A value derived from .python-version is another version.
    'prev=$(awk -F. \'{print $1"."$2-1}\' .python-version); uv sync -p "$prev"',
    'uv sync -p "$(sed s/14/13/ .python-version)"',
    'uv sync --python "$(sed s/14/13/ .python-version)"',
    'uv sync --python "3.13.python-version"',
    'py=$(echo 3.13) # .python-version\nuv sync -p "$py"',
    'py=$(cat .python-version); py+=0; uv sync -p "$py"',
    'py=$(cat .python-version); py=3.13; uv sync -p "$py"',
    'v=$(cat .python-version)-x; uv sync -p "$v"',
    # -p in a value for a uv later: any spacing, an array, set --.
    "args=-p3.13; uvx $args op-mcp",
    "args='-p3.13'; uvx $args op-mcp",
    'echo "args=-p3.13" >> "$GITHUB_OUTPUT"',
    'args=(-p 3.13); uv sync "${args[@]}"',
    'args+=(-qp3.13); uv sync "${args[@]}"',
    'set -- -p 3.13; uv sync "$@"',
    # Heredocs: prose doesn't hide what follows; a shell's body is a script.
    "cat <<'EOF'\nit's here\nEOF\nuv sync -p 3.13",
    "cat <<'EOF' > x\nit's\nEOF\nuv sync -p 3.13\ncat <<'EOF' > y\nisn't\nEOF",
    "bash <<'EOF'\nuv sync -p 3.13\nEOF",
    "cat <<EOF\n$(uv sync -p 3.13)\nEOF",
    'cat >> "$GITHUB_ENV" <<EOF\nUV_PYTHON=3.13\nEOF',
    "cat <<-EOF > setup.sh\n\tuv python install 3.13\n\tEOF",
    "uv run -- python3.13 -V",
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
    'uv sync -p "$(< .python-version)"',
    'pinned=$(cat .python-version); args=(-p "$pinned"); uv sync "${args[@]}"',
    'args=(-p "$(cat .python-version)"); uv sync "${args[@]}"',
    "set -e -o pipefail",
    'PYTEST_ADDOPTS="-p no:cacheprovider" uv run pytest',
    "cat >> \"$GITHUB_STEP_SUMMARY\" <<'EOF'\nThe wheel doesn't install.\nEOF",
    'cat <<< "$text"; uv sync --locked',
    "uv run -- ruff check",
    "uvx -- ruff check",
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
    {"steps": [{"uses": "x/y@v", "with": {"cmd": "uv python install 3.13"}}]},
    {"env": {"SETUP": "uv python pin 3.13"}},
    {"env": {"SETUP": "set -e; uv python install 3.13"}},
    {"steps": [{"uses": "astral-sh/setup-uv@x", "with": {"Python-Version": "3.13"}}]},
    {"steps": [{"uses": "actions/setup-python@x", "with": {"PYTHON-VERSION": "3.13"}}]},
    {"steps": [{"uses": "actions/setup-python@x", "with": {"Python-Version-File": "pyproject.toml"}}]},
    {"steps": [{"run": "cat >> \"$GITHUB_STEP_SUMMARY\" <<'EOF'\nThe wheel doesn't install.\nEOF\nuv sync -p 3.13"}]},
]  # fmt: skip
YAML_ALLOWED = [
    {"steps": [{"uses": "actions/setup-python@x"}]},
    {"steps": [{"uses": "actions/setup-python@x", "with": {"python-version-file": ".python-version"}}]},
    {"steps": [{"uses": "astral-sh/setup-uv@x", "with": {"enable-cache": False}}]},
    {"env": {"UV_PYTHON_PREFERENCE": "only-managed"}},
    {"env": {"ARGS": "--from op-mcp -q"}, "name": "mkdir-p and pip"},
    {"steps": [{"run": "uv sync --locked"}]},
    {"defaults": {"run": {"shell": "bash"}}},
    {"jobs": {"a": {"env": {"PYTEST_ADDOPTS": "-p no:cacheprovider"}}}},
    {"services": {"web": {"options": "-p 8080:80"}}},
    {"steps": [{"uses": "./x", "with": {"args": "mkdir -p build"}}]},
    {"steps": [{"uses": "./x", "with": {"cmd": "uv python install"}}]},
    {"steps": [{"run": "cat >> \"$GITHUB_STEP_SUMMARY\" <<'EOF'\nThe wheel doesn't install.\nEOF"}]},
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
        "run uv python install 3.13",
        "  RUN uv python install 3.13",
        "RUN\tuv python install 3.13",
        "RUN <<EOF\nuv python install 3.13\nEOF",
        "RUN --mount=type=cache,target=/root/.cache/uv <<EOF\nset -e\nuv sync -p 3.13\nEOF",
    ],
)
def test_an_override_in_a_dockerfile_is_found(dockerfile: str):
    assert _dockerfile_overrides(dockerfile)


def test_a_dockerfile_without_an_override_passes():
    text = (
        "# uv sync -p 3.13\nENV UV_PYTHON_DOWNLOADS=never\nRUN uv sync --locked --no-dev\n"
        "RUN <<EOF\nuv sync --locked\nEOF\nCOPY --from=uv /uv /uvx /bin/"
    )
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
        '# /// script\n# requires-python = "==3.13.*"\n# ///\nimport sys\n',
        '# /// script\n# requires-python = ">=3.12"\n# dependencies = []\n# ///\n',
        "# /// script\n# requires-python = \n# ///\n",
        'ENV = dict(os.environ, UV_PYTHON="3.13")',
        'os.environ.update(UV_PYTHON="3.13")',
        'UV = ["uv", "run"]\nUV += ["-p", "3.13"]',
        'UV = ["uv", "run"]\nUV += ["-p", version]',
        'UV = ["uv"]\nsubprocess.run([*UV, "sync", "-p", "3.13"])',
        'UV = ["uv"]\nsubprocess.run(UV + ["python", "install", "3.13"])',
        'subprocess.run(["uv", "run", "python3.13", "-V"])',
        'subprocess.run(["uv", "run", "--", "python3.13", "-V"])',
        'Path(".python-version").write_text("3.13")',
        '(ROOT / ".python-version").unlink()',
        'open(".python-version", "w").write("3.13")',
        'Path(".python-version").open(mode="a")',
        'shutil.copy("/tmp/x", ".python-version")',
        'os.replace(".python-version", "/tmp/x")',
    ],
)
def test_an_override_in_a_python_script_is_found(source: str):
    assert _python_overrides(source)


@pytest.mark.parametrize(
    "source",
    [
        '"""Runs `uvx --python 3.13 op-mcp`."""\nPYTHON = open(".python-version").read()\n',
        'PYTHON = Path(".python-version").read_text().replace("\\n", "")',
        'PYTHON = (ROOT / ".python-version").read_text(encoding="utf-8").strip()',
        'with Path(".python-version").open() as file:\n    PYTHON = file.read()',
        'shutil.copy(".python-version", "/tmp/x")',
        'text = text.replace(".python-version", "the file")',
        'subprocess.run(["uv", "run", "pytest", "-p", "no:cacheprovider"])',
        'subprocess.run(["uv", "run", "--", "ruff", "check"])',
        'parser.add_argument("--python")',
        '# /// script\n# dependencies = ["httpx"]\n# ///\nimport httpx\n',
        'subprocess.run(["docker", "run", "-p", "8080:80", "x"])\nuv = "uv"',
        'subprocess.run(["mkdir", "-p", "build"])\nsubprocess.run(["uv", "sync"])',
        'subprocess.run(["python", "-m", "pytest", "-p", "x"])\nUV = "uv"',
    ],
)
def test_a_python_script_without_an_override_passes(source: str):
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
    ("scripts/canaries.py", '"""The nightly canaries',
     '# /// script\n# requires-python = "==3.13.*"\n# ///\n"""The nightly canaries'),
    ("scripts/run_evals.py", "\nimport ", '\nENV = dict(os.environ, UV_PYTHON="3.13")\nimport '),
    (".github/workflows/ci.yml", '          "$claude" --version\n',
     "          cat >> \"$GITHUB_STEP_SUMMARY\" <<'EOF'\n          It doesn't.\n          EOF\n"
     '          uv sync -p 3.13\n          "$claude" --version\n'),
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


def _plant(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


def _workflow(*steps: dict) -> str:
    return yaml.safe_dump({"jobs": {"a": {"runs-on": "x", "steps": list(steps)}}})


OVERRIDE_SH = "uv sync -p 3.13\n"
OVERRIDE_PY = 'import subprocess\nsubprocess.run(["uv", "sync", "-p", "3.13"])\n'


@pytest.mark.parametrize(
    ("files", "where"),
    [
        (  # a script named without a directory
            {"ci.yml": _workflow({"run": "bash ci_setup.sh"}), "ci_setup.sh": OVERRIDE_SH},
            "ci_setup.sh",
        ),
        (  # relative to the step's working-directory
            {
                "ci.yml": _workflow({"run": "bash setup.sh", "working-directory": "tools"}),
                "tools/setup.sh": OVERRIDE_SH,
            },
            "tools/setup.sh",
        ),
        (  # no extension, a shebang
            {"ci.yml": _workflow({"run": "tools/setup"}), "tools/setup": "#!/bin/sh\n" + OVERRIDE_SH},
            "tools/setup",
        ),
        (  # run as a module
            {
                "ci.yml": _workflow({"run": "uv run python -m tools.ci_setup"}),
                "tools/ci_setup.py": OVERRIDE_PY,
            },
            "tools/ci_setup.py",
        ),
        (  # imported from next to the script
            {
                "ci.yml": _workflow({"run": "python tools/smoke.py"}),
                "tools/smoke.py": "import _uvhelp\n",
                "tools/_uvhelp.py": OVERRIDE_PY,
            },
            "tools/_uvhelp.py",
        ),
        (  # named by a script in scripts/, outside scripts/
            {
                "ci.yml": _workflow({"run": "python scripts/smoke.py"}),
                "scripts/smoke.py": 'import subprocess\nsubprocess.run(["bash", "tools/s.sh"])\n',
                "tools/s.sh": OVERRIDE_SH,
            },
            "tools/s.sh",
        ),
        (  # in scripts/, named by nothing
            {"ci.yml": _workflow({"run": "true"}), "scripts/unused.py": OVERRIDE_PY},
            "scripts/unused.py",
        ),
        (  # a Dockerfile whose name isn't capitalised
            {"ci.yml": _workflow({"run": "true"}), "docker/ci.dockerfile": "RUN " + OVERRIDE_SH},
            "docker/ci.dockerfile",
        ),
    ],
    ids=["bare-name", "working-directory", "no-extension", "module", "import", "outside-scripts",
         "unnamed", "dockerfile-case"],
)  # fmt: skip
def test_a_script_ci_runs_is_found(tmp_path: Path, files: dict[str, str], where: str):
    _plant(
        tmp_path,
        {f".github/workflows/{k}" if k == "ci.yml" else k: v for k, v in files.items()},
    )
    assert {f.file for f in _ci_overrides(tmp_path)} == {where}


def test_a_script_named_only_in_a_comment_is_not_followed(tmp_path: Path):
    """Prose isn't a command: a test file a script mentions holds samples."""
    _plant(
        tmp_path,
        {
            ".github/workflows/ci.yml": _workflow({"run": "true"}),
            "scripts/x.py": '"""Checked by tests/test_x.py."""\n# and tests/test_y.py\n',
            "scripts/y.sh": "# see tests/test_y.sh\ntrue\n",
            "tests/test_x.py": OVERRIDE_PY,
            "tests/test_y.sh": OVERRIDE_SH,
        },
    )
    names = {path.relative_to(tmp_path).as_posix() for path in _ci_files(tmp_path)}
    assert names == {".github/workflows/ci.yml", "scripts/x.py", "scripts/y.sh"}


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_ignored_files_are_not_the_repositorys(tmp_path: Path):
    """An agent's worktree under .claude/worktrees/ (ignored) holds its own
    .python-version and Dockerfile; neither is the repository's."""
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    _plant(
        tmp_path,
        {
            ".gitignore": ".claude/worktrees/\nbuild/\n",
            ".python-version": "3.14\n",
            "Dockerfile": "FROM x\n",
            ".claude/worktrees/x/.python-version": "3.14\n",
            ".claude/worktrees/x/Dockerfile": "RUN " + OVERRIDE_SH,
            "build/lib/setup.sh": OVERRIDE_SH,
        },
    )
    names = {path.relative_to(tmp_path).as_posix() for path in _repo_files(tmp_path)}
    assert names == {".gitignore", ".python-version", "Dockerfile"}
    assert [p.relative_to(tmp_path).as_posix() for p in _ci_files(tmp_path)] == [
        "Dockerfile"
    ]
