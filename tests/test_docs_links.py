"""Nothing links to ROADMAP.md, doc links resolve, and the agents and
commands CLAUDE.md names exist (#200, #215, #239).

There is no plan document: the plan is the GitHub issues, release milestones
and project, and the rules live in CONTRIBUTING.md, ENGINEERING.md and
docs/versioning.md. ROADMAP.md was deleted, so nothing may cite it and it must
not come back.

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

# Files allowed to mention ROADMAP.md: the changelog (history) and this test.
ROADMAP_EXEMPT = {"CHANGELOG.md", "tests/test_docs_links.py"}

# Case-sensitive, so "the op-mcp roadmap project" and pyproject's "Roadmap ="
# URL key don't count.
ROADMAP_MENTION = re.compile(r"\bROADMAP\b")

CHECKED_DOCS = [
    "ENGINEERING.md",
    "docs/versioning.md",
    "docs/adr/README.md",
    "docs/adr/0001-platform-baseline.md",
    "docs/adr/0002-output-contract.md",
    "docs/adr/0003-output-schema-corrections.md",
    "docs/adr/0004-render-only-hidden-fields.md",
    "docs/adr/template.md",
    "CONTRIBUTING.md",
    "CLAUDE.md",
    "README.md",
    "docs/manual-testing.md",
    "docs/release-candidate-testing.md",
    ".github/ISSUE_TEMPLATE/release-candidate-test-plan.md",
    "docs/client-check.md",
    "docs/native-mcp.md",
    "docs/http-server.md",
    "docs/upgrading-to-2.md",
    "docs/skill-acceptance.md",
    "docs/agent-evals.md",
    "docs/skill-overlays.md",
    "docs/examples/skills/acme-openproject-conventions/SKILL.md",
    "plugins/op-mcp/skills/openproject-project-management/SKILL.md",
    "plugins/op-mcp/skills/openproject-project-management/references/requests.md",
    "plugins/op-mcp/skills/openproject-project-management/references/reporting.md",
    "plugins/op-mcp/skills/openproject-project-management/references/versions.md",
    "plugins/op-mcp/skills/openproject-project-management/references/projects.md",
    "docs/how-it-is-built.md",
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
    except OSError, subprocess.CalledProcessError:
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
        except UnicodeDecodeError, FileNotFoundError, IsADirectoryError:
            continue  # binary, or deleted but not yet staged
        for number, line in enumerate(text.splitlines(), start=1):
            if ROADMAP_MENTION.search(line):
                offenders.append(f"{name}:{number}: {line.strip()}")
    assert not offenders, (
        "ROADMAP.md is gone (#239). Link the release milestones "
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


def test_no_plan_document():
    # The plan is the GitHub milestones and project (CONTRIBUTING.md, "Before
    # you start"); a plan document drifts from them (#239).
    assert not (ROOT / "ROADMAP.md").exists(), (
        "ROADMAP.md was retired in #239: put plans in issues and milestones, "
        "rules in CONTRIBUTING.md or ENGINEERING.md."
    )


# CLAUDE.md sends Claude to project agents and slash commands where they are
# needed (#200): "the `mcp-reviewer` agent", "follow `/add-tool`". A rename or
# deletion must fail here, not leave a rule pointing at nothing.
CLAUDE_AGENT = re.compile(r"`([a-z][a-z0-9-]*)`\s+agents?\b")
CLAUDE_COMMAND = re.compile(r"`/([a-z][a-z0-9-]*)`")
CLAUDE_PATH = re.compile(r"`(\.claude/[^`\s]+)`")
AGENT_NAME = re.compile(r"^name:\s*(\S+)\s*$", re.MULTILINE)


def claude_md_references(text: str) -> tuple[set[str], set[str], set[str]]:
    """The agents, slash commands and .claude/ paths a CLAUDE.md names."""
    prose = " ".join(_prose_lines(text))  # a name and "agent" may wrap
    return (
        set(CLAUDE_AGENT.findall(prose)),
        set(CLAUDE_COMMAND.findall(prose)),
        set(CLAUDE_PATH.findall(prose)),
    )


def test_claude_md_reference_patterns():
    agents, commands, paths = claude_md_references(
        "- Review it with the `mcp-reviewer`\n  agent "
        "(`.claude/agents/mcp-reviewer.md`).\n"
        "- Follow `/add-tool`; see `docs/tools.md` and the `uv` docs.\n"
        "```\n`/not-prose` and the `fenced` agent\n```\n"
    )
    assert agents == {"mcp-reviewer"}
    assert commands == {"add-tool"}
    assert paths == {".claude/agents/mcp-reviewer.md"}


def test_claude_md_names_only_existing_agents_and_commands():
    agents, commands, paths = claude_md_references(
        (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    )
    assert agents and commands, "CLAUDE.md names no agent or command any more"
    missing = []
    for agent in sorted(agents):
        path = ROOT / ".claude" / "agents" / f"{agent}.md"
        if not path.is_file():
            missing.append(f"agent {agent}: no {path.relative_to(ROOT)}")
            continue
        declared = AGENT_NAME.search(path.read_text(encoding="utf-8"))
        if not declared or declared.group(1) != agent:
            missing.append(f"agent {agent}: {path.name} declares another name")
    for command in sorted(commands):
        path = ROOT / ".claude" / "commands" / f"{command}.md"
        if not path.is_file():
            missing.append(f"/{command}: no {path.relative_to(ROOT)}")
    missing += [f"{p}: no such file" for p in sorted(paths) if not (ROOT / p).exists()]
    assert not missing, "CLAUDE.md names agents or commands that don't exist:\n" + (
        "\n".join(missing)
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
