"""Nothing links to ROADMAP.md, and doc links resolve (#215, #239).

ROADMAP.md is only a pointer now: the plan is the GitHub issues, release
milestones and project, and the rules that outlast any plan live in
ENGINEERING.md, docs/versioning.md and CONTRIBUTING.md. The file stays only
because released packages link to it, so nothing in the repository may cite it,
and it must stay a short pointer.

The second half checks that the relative links in the main documents reach a
file that exists and, for a ``#anchor`` into a markdown file, a heading that
exists (GitHub's slug rules).
"""

import re
import subprocess
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# Files allowed to mention ROADMAP.md: the stub itself, the changelog (history),
# and this test.
ROADMAP_EXEMPT = {"ROADMAP.md", "CHANGELOG.md", "tests/test_docs_links.py"}

# Case-sensitive, so "the op-mcp roadmap project" and pyproject's "Roadmap ="
# URL key don't count.
ROADMAP_MENTION = re.compile(r"\bROADMAP\b")

# The stub is a pointer; a plan growing back in it would fail this.
ROADMAP_MAX_LINES = 20

CHECKED_DOCS = [
    "ENGINEERING.md",
    "docs/versioning.md",
    "CONTRIBUTING.md",
    "CLAUDE.md",
    "README.md",
    "ROADMAP.md",
]

# README.md links to repository files by absolute URL, because PyPI shows it too.
REPO_URL = re.compile(r"https://github\.com/LS-Instruments/op-mcp/(?:blob|tree)/main/")

FENCE = re.compile(r"^\s*(```|~~~)")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")
HTML_ANCHOR = re.compile(r"<a\s+(?:name|id)=\"([^\"]+)\"")
INLINE_CODE = re.compile(r"`[^`]*`")
INLINE_LINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
REFERENCE_LINK = re.compile(r"^\s*\[[^\]]+\]:\s*<?(\S+?)>?(?:\s|$)")


def _tracked_files() -> list[str]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=ROOT,
            capture_output=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [name for name in out.decode().split("\0") if name]


def _prose_lines(text: str) -> list[str]:
    """The lines outside fenced code blocks."""
    lines, fenced = [], False
    for line in text.splitlines():
        if FENCE.match(line):
            fenced = not fenced
            continue
        if not fenced:
            lines.append(line)
    return lines


def github_slug(heading: str) -> str:
    """The anchor GitHub gives a heading (before de-duplication)."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", heading)  # links -> their text
    text = text.replace("`", "").replace("*", "").strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def anchors(path: Path) -> set[str]:
    """Every anchor a markdown file offers: headings (with GitHub's -1, -2
    suffixes for repeats) and explicit HTML anchors."""
    found: set[str] = set()
    seen: Counter[str] = Counter()
    for line in _prose_lines(path.read_text(encoding="utf-8")):
        match = HEADING.match(line)
        if match:
            slug = github_slug(match.group(2))
            found.add(f"{slug}-{seen[slug]}" if seen[slug] else slug)
            seen[slug] += 1
        found.update(HTML_ANCHOR.findall(line))
    return found


def links(path: Path) -> list[str]:
    targets = []
    for line in _prose_lines(path.read_text(encoding="utf-8")):
        line = INLINE_CODE.sub("", line)
        targets += INLINE_LINK.findall(line)
        targets += REFERENCE_LINK.findall(line)
    return targets


@pytest.mark.parametrize(
    ("heading", "slug"),
    [
        ("Before you start", "before-you-start"),
        ("Compatibility rules for API work", "compatibility-rules-for-api-work"),
        (
            "Connecting an MCP client (Claude Code, Claude Desktop)",
            "connecting-an-mcp-client-claude-code-claude-desktop",
        ),
        ("Run it from PyPI (recommended)", "run-it-from-pypi-recommended"),
        ("The `op-mcp` command", "the-op-mcp-command"),
        ("🚀 Quick start", "-quick-start"),
        ("Python 3.14 – one version", "python-314--one-version"),
    ],
)
def test_github_slug(heading, slug):
    assert github_slug(heading) == slug


def test_nothing_cites_roadmap():
    offenders = []
    for name in _tracked_files():
        if name in ROADMAP_EXEMPT or name.startswith(".claude/worktrees/"):
            continue
        try:
            text = (ROOT / name).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue  # binary, or deleted but not yet staged
        for number, line in enumerate(text.splitlines(), start=1):
            if ROADMAP_MENTION.search(line):
                offenders.append(f"{name}:{number}: {line.strip()}")
    assert not offenders, (
        "ROADMAP.md is a pointer, not a plan (#239). Link the release milestones "
        "or the op-mcp roadmap project for plans, ENGINEERING.md, "
        "docs/versioning.md or CONTRIBUTING.md for rules:\n" + "\n".join(offenders)
    )


def test_roadmap_check_catches_the_old_forms():
    for old in [
        "(ROADMAP §4a)",
        "[ROADMAP.md §10](ROADMAP.md#10-tracking-on-github)",
        "see ROADMAP.md.",
        "https://github.com/LS-Instruments/op-mcp/blob/main/ROADMAP.md",
    ]:
        assert ROADMAP_MENTION.search(old), old
    for fine in [
        "the [op-mcp roadmap](https://github.com/orgs/LS-Instruments/projects/1)",
        'Roadmap = "https://github.com/orgs/LS-Instruments/projects/1"',
        "ROADMAPS",
    ]:
        assert not ROADMAP_MENTION.search(fine), fine


def test_roadmap_stays_a_pointer():
    lines = (ROOT / "ROADMAP.md").read_text(encoding="utf-8").splitlines()
    assert len(lines) <= ROADMAP_MAX_LINES, (
        f"ROADMAP.md has {len(lines)} lines; it is a pointer to GitHub (#239). "
        "Put plans in issues and milestones, rules in CONTRIBUTING.md or "
        "ENGINEERING.md."
    )


@pytest.mark.parametrize("doc", CHECKED_DOCS)
def test_relative_links_resolve(doc):
    source = ROOT / doc
    broken = []
    for target in links(source):
        repo_url = REPO_URL.match(target)
        if repo_url:
            path_part, _, anchor = target[repo_url.end() :].partition("#")
            path = ROOT / path_part
        elif re.match(r"[a-z][a-z0-9+.-]*:", target, re.IGNORECASE):
            continue  # another site, mailto:, ...
        else:
            path_part, _, anchor = target.partition("#")
            path = (source.parent / path_part).resolve() if path_part else source
        if not path.exists():
            broken.append(f"{target}: no such file")
        elif anchor and path.suffix == ".md" and anchor not in anchors(path):
            broken.append(f"{target}: no heading with that anchor")
    assert not broken, f"Broken links in {doc}:\n" + "\n".join(broken)
