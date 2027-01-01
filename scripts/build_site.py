"""Build the landing page, https://ls-instruments.github.io/op-mcp/ (#346).

The page is static: `landing/` holds the template and its assets, and this
script copies them to an output directory (default `build/landing`, which git
ignores), filling the `{{placeholders}}` of the HTML, XML and text files with
facts read from the repository. Every fact that changes with a release (the
version, the tool count and areas, the supported OpenProject majors, the
Python version, the number of error categories) comes from its one source,
so the page can't drift from it (ENGINEERING.md, principle 2):

| Fact | Source |
|---|---|
| version | `.release-please-manifest.json` |
| Python | `.python-version` |
| tools and areas | `docs/tools.md` (generated from the registered tools) |
| tools only op-mcp has | `docs/native-mcp.md` beside the template, counted if the facts have them |
| OpenProject majors | `OLDEST_SUPPORTED_MAJOR`, `NEWEST_TESTED_MAJOR` in `openproject_mcp/compat.py` |
| error categories | `CATEGORIES` in `openproject_mcp/tool_errors.py` |

The facts are read from the working tree, or with `--facts-from REF` from a
git ref. The Pages workflow passes the latest published release's tag, so
the page describes what `uvx op-mcp==<version>` installs, not `main` between
releases. Text about a feature no release has yet goes between
`{{#with <tool>}}` and `{{/with}}`, or `{{#with X.Y.Z}}` when it is no new
tool: the page leaves it out until the facts have that tool or version. Between releases the working tree has the last release's version
with main's other facts, a pairing no release has: build from it to check the
template, and with `--facts-from` to see the page as deployed. The script reads files and parses Python with `ast`; it imports
nothing from op-mcp, so it works on any release's files.

    uv run python scripts/build_site.py                       # facts from the working tree
    uv run python scripts/build_site.py --facts-from vX.Y.Z   # facts from a release
    uv run python -m http.server -d build/landing             # look at it

`--out` is emptied first. The build refuses a directory that holds the
checkout or the template, and one outside `build/` that holds anything an
earlier build didn't write.
`tests/test_build_site.py` builds the page and checks it.
"""

from __future__ import annotations

import argparse
import ast
import html
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "landing"
DEFAULT_OUT = ROOT / "build" / "landing"

SITE_URL = "https://ls-instruments.github.io/op-mcp/"
REPO_URL = "https://github.com/LS-Instruments/op-mcp"
PYPI_URL = "https://pypi.org/project/op-mcp/"
IMAGE = "ghcr.io/ls-instruments/op-mcp"
IMAGE_URL = f"{REPO_URL}/pkgs/container/op-mcp"

# Files whose placeholders are filled; everything else is copied as it is.
FILLED = {".html", ".xml", ".txt"}
PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
# Text left out of the page until a release has the tool, or is that version.
WITH = re.compile(r"\{\{#with ([a-z_]+|\d+\.\d+\.\d+)\}\}(.*?)\{\{/with\}\}", re.DOTALL)

# OpenProject's own MCP server is in the Community edition from this major on
# (docs/native-mcp.md); the page names the supported majors before it.
NATIVE_COMMUNITY_MAJOR = 18

# The page says "the last four majors" (docs/versioning.md); a build with
# another number of majors fails rather than say something false.
SUPPORTED_MAJORS = 4

NUMBER_WORDS: tuple[str, ...] = (
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
)

Reader = Callable[[str], str]


@dataclass(frozen=True)
class Facts:
    """What the page states that changes from release to release."""

    version: str
    python: str
    tool_count: int
    areas: tuple[tuple[str, int], ...]
    tools: frozenset[str]
    oldest_major: int
    newest_major: int
    error_categories: int

    @property
    def tag(self) -> str:
        """The release tag the page's documentation links point at."""
        return f"v{self.version}"

    @property
    def majors(self) -> list[int]:
        return list(range(self.oldest_major, self.newest_major + 1))


def tree_reader(root: Path = ROOT) -> Reader:
    def read(path: str) -> str:
        return (root / path).read_text(encoding="utf-8")

    return read


def git_reader(ref: str, root: Path = ROOT) -> Reader:
    def read(path: str) -> str:
        return subprocess.run(
            ["git", "show", f"{ref}:{path}"],
            cwd=root,
            capture_output=True,
            check=True,
            text=True,
            encoding="utf-8",
        ).stdout

    return read


def _module_constant(source: str, name: str, path: str) -> ast.expr:
    """The value assigned to `name` at the top level of a module."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        if any(isinstance(t, ast.Name) and t.id == name for t in targets):
            return value
    raise ValueError(f"{path}: no module-level {name}")


def _int_constant(source: str, name: str, path: str) -> int:
    value = _module_constant(source, name, path)
    if not (isinstance(value, ast.Constant) and type(value.value) is int):
        raise ValueError(f"{path}: {name} is not an integer literal")
    return value.value


TOOL_COUNT = re.compile(r"The server offers \*\*(\d+) tools\*\*")
TOOL_HEADING = re.compile(r"^### `([a-z_]+)`$", re.MULTILINE)
AREA_LINE = re.compile(r"^- \[(?P<title>[^\]]+)\]\(#[^)]+\) \((?P<count>\d+)\)$")


def read_facts(read: Reader) -> Facts:
    version = json.loads(read(".release-please-manifest.json"))["."]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError(f".release-please-manifest.json: odd version {version!r}")

    python = read(".python-version").strip()
    if not re.fullmatch(r"3\.\d+", python):
        raise ValueError(f".python-version: odd version {python!r}")

    tools = read("docs/tools.md")
    count = TOOL_COUNT.search(tools)
    if not count:
        raise ValueError("docs/tools.md: no tool count")
    areas = tuple(
        (match["title"], int(match["count"]))
        for match in map(AREA_LINE.match, tools.splitlines())
        if match
    )
    if sum(n for _, n in areas) != int(count[1]):
        raise ValueError("docs/tools.md: the areas don't add up to the tool count")
    names = frozenset(TOOL_HEADING.findall(tools))
    if len(names) != int(count[1]):
        raise ValueError("docs/tools.md: the tools' headings don't match the count")

    compat = read("openproject_mcp/compat.py")
    oldest = _int_constant(compat, "OLDEST_SUPPORTED_MAJOR", "compat.py")
    newest = _int_constant(compat, "NEWEST_TESTED_MAJOR", "compat.py")
    if newest - oldest + 1 != SUPPORTED_MAJORS:
        raise ValueError(
            f"compat.py supports {oldest}-{newest}, not the last "
            f"{SUPPORTED_MAJORS} majors the page promises: update the page"
        )

    errors = _module_constant(
        read("openproject_mcp/tool_errors.py"), "CATEGORIES", "tool_errors.py"
    )
    if not isinstance(errors, ast.Tuple):
        raise ValueError("tool_errors.py: CATEGORIES is not a tuple literal")

    return Facts(
        version=version,
        python=python,
        tool_count=int(count[1]),
        areas=areas,
        tools=names,
        oldest_major=oldest,
        newest_major=newest,
        error_categories=len(errors.elts),
    )


def _words(number: int) -> str:
    return NUMBER_WORDS[number] if number < len(NUMBER_WORDS) else str(number)


def _series(items: list[str]) -> str:
    return ", ".join(items[:-1]) + " and " + items[-1] if len(items) > 1 else items[0]


def description(facts: Facts) -> str:
    """The meta description, also used for Open Graph and the JSON-LD.

    It opens with the words people search for (#646).
    """
    return (
        "OpenProject MCP server and Claude project management skill: "
        f"{facts.tool_count} tools, against 25 in the built-in server, and every "
        f"change shown first. OpenProject {facts.oldest_major}–{facts.newest_major}."
    )


def json_ld(facts: Facts) -> str:
    """SoftwareApplication and SoftwareSourceCode (schema.org) for the page.

    Google shows no rich result for a SoftwareApplication without ratings or
    reviews, which op-mcp doesn't have (and won't make up); the markup still
    describes the software to search engines and other crawlers."""
    publisher = {
        "@type": "Organization",
        "name": "LS Instruments AG",
        "url": "https://github.com/LS-Instruments",
    }
    license_url = f"{REPO_URL}/blob/{facts.tag}/LICENSE"
    data = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "SoftwareApplication",
                "@id": f"{SITE_URL}#software",
                "name": "op-mcp",
                "description": description(facts),
                "url": SITE_URL,
                "applicationCategory": "DeveloperApplication",
                "applicationSubCategory": "MCP server",
                "operatingSystem": "Windows, macOS (Apple Silicon), Linux",
                "softwareVersion": facts.version,
                "softwareRequirements": (
                    f"Python {facts.python}; OpenProject "
                    f"{facts.oldest_major}–{facts.newest_major}"
                ),
                "downloadUrl": f"{PYPI_URL}{facts.version}/",
                "installUrl": f"{SITE_URL}#quick-start",
                "license": license_url,
                "isAccessibleForFree": True,
                "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
                "publisher": publisher,
                "sameAs": [REPO_URL, PYPI_URL, IMAGE_URL],
            },
            {
                "@type": "SoftwareSourceCode",
                "name": "op-mcp",
                "codeRepository": REPO_URL,
                "programmingLanguage": "Python",
                "runtimePlatform": f"Python {facts.python}",
                "license": license_url,
                "publisher": publisher,
                "targetProduct": {"@id": f"{SITE_URL}#software"},
            },
        ],
    }
    # "</" can't end the <script> element early.
    return json.dumps(data, indent=2, ensure_ascii=False).replace("</", "<\\/")


ONLY_ROW = re.compile(
    r"^\| \*\*(?P<area>[^|*]+)\*\* \| [^|]+ \| \d+ \| (?P<tools>[^|]+) \|$",
    re.MULTILINE,
)


def only_here() -> dict[str, frozenset[str]]:
    """The tools OpenProject's own MCP server has no counterpart for, by area:
    the table "Only with op-mcp" in docs/native-mcp.md. It is read beside the
    template, not from the release: the page's rows are the template's."""
    text = (ROOT / "docs" / "native-mcp.md").read_text(encoding="utf-8")
    section = text.split("\n## Only with op-mcp\n", 1)[-1].split("\n## ", 1)[0]
    areas = {
        row["area"]: frozenset(re.findall(r"`([a-z_]+)`", row["tools"]))
        for row in ONLY_ROW.finditer(section)
    }
    if not areas:
        raise ValueError('docs/native-mcp.md: no table under "Only with op-mcp"')
    return areas


def values(facts: Facts) -> dict[str, str]:
    """Every placeholder the template uses, with its text."""
    before_native = [str(m) for m in facts.majors if m < NATIVE_COMMUNITY_MAJOR]
    if not before_native:
        raise ValueError(
            "every supported major has OpenProject's own MCP server: update the "
            "comparison on the page"
        )
    # Only what the release has: a tool added on main isn't counted yet.
    only = {area: len(tools & facts.tools) for area, tools in only_here().items()}
    areas = "\n".join(
        f'          <li>{html.escape(title)} <span class="count">({count})</span></li>'
        for title, count in facts.areas
    )
    return {
        "site_url": SITE_URL,
        "repo_url": REPO_URL,
        "pypi_url": PYPI_URL,
        "image": IMAGE,
        "image_url": IMAGE_URL,
        "docs_url": f"{REPO_URL}/blob/{facts.tag}",
        "version": facts.version,
        "python": facts.python,
        "tool_count": str(facts.tool_count),
        "only_count": str(sum(only.values())),
        **{
            f"only_{area.lower().replace(' ', '_')}": str(count)
            for area, count in only.items()
        },
        "area_count_words": _words(len(facts.areas)),
        "areas": areas.strip(),
        "op_range": f"{facts.oldest_major}–{facts.newest_major}",
        "op_majors": _series([str(major) for major in facts.majors]),
        "before_native": _series(before_native),
        "error_categories": _words(facts.error_categories),
        "description": html.escape(description(facts)),
        "json_ld": json_ld(facts),
    }


def only_released(text: str, facts: Facts) -> str:
    """The text without the passages about what the facts don't have yet."""

    def numbers(version: str) -> tuple[int, ...]:
        return tuple(int(part) for part in version.split("."))

    def released(what: str) -> bool:
        if what[0].isdigit():
            return numbers(what) <= numbers(facts.version)
        return what in facts.tools

    return WITH.sub(lambda m: m[2] if released(m[1]) else "", text)


def fill(text: str, table: dict[str, str], name: str) -> str:
    unknown = sorted({m[1] for m in PLACEHOLDER.finditer(text)} - set(table))
    if unknown:
        raise ValueError(f"{name}: unknown placeholders {unknown}")
    return PLACEHOLDER.sub(lambda m: table[m[1]], text)


def check_out(out: Path, template: Path = TEMPLATE) -> None:
    """Refuse an output directory whose emptying would lose anything: the
    checkout or a directory holding it, the template or anything inside it,
    and an existing directory that isn't an earlier build (one holding only
    paths the template has). Anything below `build/`, which git ignores, may
    be emptied."""
    resolved, source = out.resolve(), template.resolve()
    for protected in (ROOT, source):
        if protected.is_relative_to(resolved):
            raise ValueError(f"--out {out} holds {protected}: refusing to empty it")
    if resolved.is_relative_to(source):
        raise ValueError(f"--out {out} is inside the template {source}")
    if not out.exists():
        return
    if not out.is_dir():
        raise ValueError(f"--out {out} is not a directory")
    scratch = DEFAULT_OUT.parent.resolve()
    if resolved != scratch and resolved.is_relative_to(scratch):
        return
    ours = {path.relative_to(source) for path in source.rglob("*")}
    theirs = {path.relative_to(out) for path in out.rglob("*")}
    if not theirs <= ours:
        raise ValueError(
            f"--out {out} holds files the build doesn't write: empty it or "
            f"choose another directory"
        )


def build(out: Path, facts: Facts, template: Path = TEMPLATE) -> list[Path]:
    """Write the page into `out` (emptied first, if `check_out` allows it);
    returns the files written."""
    check_out(out, template)
    if out.exists():
        shutil.rmtree(out)
    table = values(facts)
    written = []
    for source in sorted(template.rglob("*")):
        if source.is_dir() or source.name.startswith("."):
            continue
        target = out / source.relative_to(template)
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix in FILLED:
            text = only_released(source.read_text(encoding="utf-8"), facts)
            text = fill(text, table, source.name)
            if "{{" in text or "}}" in text:
                raise ValueError(f"{source.name}: a {{{{...}}}} mark is malformed")
            target.write_text(text, encoding="utf-8")
        else:
            shutil.copyfile(source, target)
        written.append(target)
    return written


def missing_docs(out: Path, facts: Facts, read: Reader) -> list[str]:
    """The files the page links at the release tag that the facts' source
    doesn't have (the template on main may name a newer document)."""
    prefix = re.escape(f"{REPO_URL}/blob/{facts.tag}/")
    paths = set(
        re.findall(prefix + r'([^"#]+)', (out / "index.html").read_text("utf-8"))
    )
    missing = []
    for path in sorted(paths):
        try:
            read(path)
        except OSError, subprocess.CalledProcessError:
            missing.append(path)
    return missing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--facts-from",
        metavar="REF",
        help="read the facts from this git ref (a release tag) instead of the "
        "working tree",
    )
    args = parser.parse_args(argv)
    read = git_reader(args.facts_from) if args.facts_from else tree_reader()
    source = args.facts_from or "the working tree"
    try:
        facts = read_facts(read)
    except subprocess.CalledProcessError as error:
        raise SystemExit(
            f"Can't read the facts from {source}: {error.stderr.strip()}"
        ) from None
    except (OSError, ValueError) as error:
        raise SystemExit(f"Can't read the facts from {source}: {error}") from None
    try:
        written = build(args.out, facts)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    missing = missing_docs(args.out, facts, read)
    if missing:
        raise SystemExit(f"The page links files {facts.tag} doesn't have: {missing}")
    print(
        f"Built {len(written)} files into {args.out}: op-mcp {facts.version}, "
        f"{facts.tool_count} tools, OpenProject {facts.oldest_major}-"
        f"{facts.newest_major}, Python {facts.python} "
        f"(facts from {source})."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
