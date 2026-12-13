"""The Claude plugin and its skills are well formed (#186).

- The skills name only real tools, parameters and values (tests/tool_names.py),
  so a tool renamed or removed in a later major fails here, with the file and
  line, instead of misleading the agent.
- Each SKILL.md has the frontmatter claude.ai accepts on upload and Claude
  Code loads: the Agent Skills rules for ``name`` and ``description``, and
  only the keys a skill zip may carry.
- The marketplace and plugin manifests are valid JSON and every path in them
  exists. CI also runs ``claude plugin validate --strict`` (ci.yml).
- The example overlay skills in docs/examples/skills/ (#187) pass the same
  checks, defer to the general skill by its current name, and name only
  reserved example hosts (RFC 2606) and public services such as claude.ai: in
  URLs, as bare hostnames and in email addresses. People's names and IDs are
  beyond a pattern; review catches those. The examples stay out of the
  plugin, which would install them for every user (docs/skill-overlays.md).
- The recipe tests (tests/test_integration_skill_recipes.py, #191) stay in
  step with the skill: every section a recipe names exists, and names every
  tool the recipe calls.
- Every registered tool has a decided place in the skill (#601): the skill
  names it, a recipe section implies it (IMPLIED_TOOLS), or it is left to its
  description (LEFT_TO_DESCRIPTION), with the reason.
"""

import ast
import asyncio
import json
import re
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml
from tool_names import Tools, registered_tools, stale_lines

from openproject_mcp.utils.compat_docs import NOT_COVERED

ROOT = Path(__file__).resolve().parent.parent
MARKETPLACE = ROOT / ".claude-plugin" / "marketplace.json"
PLUGINS = ROOT / "plugins"
SKILLS = sorted(PLUGINS.glob("*/skills/*/SKILL.md"))
SKILL_TEXTS = sorted(PLUGINS.glob("*/skills/**/*.md"))
# Example overlays: an organisation's conventions on top of the general skill.
EXAMPLES = ROOT / "docs" / "examples" / "skills"
EXAMPLE_SKILLS = sorted(EXAMPLES.glob("*/SKILL.md"))
EXAMPLE_TEXTS = sorted(EXAMPLES.glob("**/*.md"))
GENERAL_SKILL = PLUGINS / "op-mcp" / "skills" / "openproject-project-management"
# A hostname, with or without a scheme, or the domain of an email address.
HOST = re.compile(
    r"(?<![\w/.-])(?:https?://|\w+@)?((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})\b"
)
# Dotted words that are file names, not hosts.
FILE_SUFFIXES = (".md", ".py", ".json", ".yml", ".yaml", ".toml", ".txt", ".zip")
EXAMPLE_DOMAINS = ("example.com", "example.net", "example.org")
EXAMPLE_TLDS = ("example", "test", "invalid")
# Public services an overlay may name; never an organisation's own.
PUBLIC_HOSTS = ("claude.ai",)

# The keys a skill uploaded to claude.ai may have in its frontmatter.
ALLOWED_KEYS = {
    "name",
    "description",
    "license",
    "compatibility",
    "metadata",
    "allowed-tools",
}
# Agent Skills: lowercase letters, digits and single hyphens; at most 64.
NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
RESERVED = ("anthropic", "claude")
# A body this long belongs in references/ files, loaded when needed.
MAX_BODY_LINES = 500


def _rel(path: Path) -> str:
    return str(path.relative_to(ROOT))


def _split(skill: Path) -> tuple[dict[str, object], str]:
    match = re.match(
        r"---\n(.*?)\n---\n(.*)", skill.read_text(encoding="utf-8"), re.DOTALL
    )
    assert match, f"{_rel(skill)} should start with a --- frontmatter block"
    frontmatter = yaml.safe_load(match.group(1))
    assert isinstance(frontmatter, dict), f"{_rel(skill)}: frontmatter is not a mapping"
    return frontmatter, match.group(2)


@pytest.fixture(scope="module")
def registered() -> Tools:
    return asyncio.run(registered_tools())


def test_there_is_a_skill():
    assert SKILLS, "no plugins/*/skills/*/SKILL.md"


def test_the_general_skill_keeps_its_name():
    """Renaming the skill is breaking (docs/versioning.md, "The plugin and
    the skill"; #404): overlays name it. A rename edits this test in a
    `feat!:` change."""
    frontmatter, _ = _split(GENERAL_SKILL / "SKILL.md")
    assert frontmatter["name"] == "openproject-project-management"


@pytest.mark.parametrize("text", SKILL_TEXTS + EXAMPLE_TEXTS, ids=_rel)
def test_skill_names_only_registered_tools_and_parameters(text, registered):
    assert stale_lines(text.read_text(encoding="utf-8"), registered, _rel(text)) == []


@pytest.mark.parametrize("skill", SKILLS + EXAMPLE_SKILLS, ids=_rel)
def test_skill_frontmatter(skill):
    frontmatter, body = _split(skill)
    assert set(frontmatter) <= ALLOWED_KEYS, set(frontmatter) - ALLOWED_KEYS

    name = frontmatter.get("name")
    assert isinstance(name, str), "name is required"
    assert name == skill.parent.name, "name must be the skill's folder name"
    assert len(name) <= 64 and NAME.match(name), name
    assert not any(word in name for word in RESERVED), name

    description = frontmatter.get("description")
    assert isinstance(description, str) and description.strip(), (
        "description is required"
    )
    assert len(description) <= 1024, len(description)
    # claude.ai's upload, and skill-creator's validator, refuse any < or >.
    assert "<" not in description and ">" not in description, (
        "no < or > in the description"
    )

    compatibility = frontmatter.get("compatibility")
    if compatibility is not None:
        assert isinstance(compatibility, str) and len(compatibility) <= 500

    metadata = frontmatter.get("metadata", {})
    assert isinstance(metadata, dict)
    assert all(isinstance(v, str) for v in metadata.values()), (
        "metadata values are strings"
    )

    assert len(body.splitlines()) < MAX_BODY_LINES


def test_there_is_an_example_overlay():
    assert EXAMPLE_SKILLS, "no docs/examples/skills/*/SKILL.md"


@pytest.mark.parametrize("skill", EXAMPLE_SKILLS, ids=_rel)
def test_example_overlay_defers_to_the_general_skill(skill):
    general, _ = _split(GENERAL_SKILL / "SKILL.md")
    plugin = json.loads(
        (GENERAL_SKILL.parent.parent / ".claude-plugin" / "plugin.json").read_text(
            encoding="utf-8"
        )
    )
    frontmatter, body = _split(skill)
    assert frontmatter["name"] not in {s.parent.name for s in SKILLS}, (
        "an overlay needs a name of its own"
    )
    # It loads alongside the general skill and points to it, under the name
    # claude.ai uses and the one the plugin gives it in Claude Code.
    assert general["name"] in str(frontmatter["description"])
    assert f"{plugin['name']}:{general['name']}" in body


def _is_example_host(host: str) -> bool:
    if host in PUBLIC_HOSTS:
        return True
    return host.rsplit(".", 1)[-1] in EXAMPLE_TLDS or any(
        host == domain or host.endswith("." + domain) for domain in EXAMPLE_DOMAINS
    )


def _hosts(text: str) -> list[str]:
    return [
        host
        for host in (h.lower() for h in HOST.findall(text))
        if not host.endswith(FILE_SUFFIXES)
    ]


def test_the_host_check_sees_bare_hosts_and_addresses():
    text = (
        "See https://op.someorg.ch, openproject.someorg.internal or pm@someorg.ch;"
        " SKILL.md and plugin.json are files; https://openproject.example.com."
    )
    hosts = _hosts(text)
    assert hosts == [
        "op.someorg.ch",
        "openproject.someorg.internal",
        "someorg.ch",
        "openproject.example.com",
    ]
    assert [h for h in hosts if _is_example_host(h)] == ["openproject.example.com"]


@pytest.mark.parametrize("text", EXAMPLE_TEXTS, ids=_rel)
def test_example_overlay_names_only_example_hosts(text):
    hosts = _hosts(text.read_text(encoding="utf-8"))
    assert all(_is_example_host(h) for h in hosts), hosts


def test_the_marketplace_lists_existing_plugins():
    marketplace = json.loads(MARKETPLACE.read_text(encoding="utf-8"))
    assert marketplace["name"] and marketplace["owner"]["name"]
    names = [entry["name"] for entry in marketplace["plugins"]]
    assert len(names) == len(set(names)), names
    listed = set()
    for entry in marketplace["plugins"]:
        source = (ROOT / entry["source"]).resolve()
        assert source.is_relative_to(PLUGINS), entry["source"]
        manifest = source / ".claude-plugin" / "plugin.json"
        assert manifest.is_file(), _rel(manifest)
        assert json.loads(manifest.read_text(encoding="utf-8"))["name"] == entry["name"]
        listed.add(source)
    # Every plugin in the repository is installable.
    assert {
        p.parent.parent for p in PLUGINS.glob("*/.claude-plugin/plugin.json")
    } == listed


@pytest.mark.parametrize(
    "manifest", sorted(PLUGINS.glob("*/.claude-plugin/plugin.json")), ids=_rel
)
def test_plugin_paths_and_settings_exist(manifest):
    plugin = manifest.parent.parent
    config = json.loads(manifest.read_text(encoding="utf-8"))
    settings = set(config.get("userConfig", {}))
    for server in config.get("mcpServers", {}).values():
        text = json.dumps(server)
        for path in re.findall(r"\$\{CLAUDE_PLUGIN_ROOT\}/([^\s\"]+)", text):
            assert (plugin / path).exists(), path
        for key in re.findall(r"\$\{user_config\.([^}]+)\}", text):
            assert key in settings, f"${{user_config.{key}}} is not in userConfig"
    for key, setting in config.get("userConfig", {}).items():
        assert setting.get("type") and setting.get("description"), key
    for skill in (plugin / "skills").glob("*/"):
        assert (skill / "SKILL.md").is_file(), f"{_rel(skill)} has no SKILL.md"


# --- the recipe tests and the skill (#191) ------------------------------------

RECIPES = ROOT / "tests" / "test_integration_skill_recipes.py"
PM_SKILL = PLUGINS / "op-mcp" / "skills" / "openproject-project-management"


# A recipe names a section by a "## " heading: a document's title (#) holds the
# whole file, and a deeper one belongs to a section it would hide.
SECTION_LEVEL = 2
# Implied tools: tool -> (the sections that ask for the step, where).
Implied = dict[str, tuple[tuple[str, ...], str]]


def _skill_sections() -> dict[str, list[tuple[int, str]]]:
    """Heading -> its level and the text under it, to the next heading of the
    same or a higher level, from the skill's SKILL.md and references (fenced
    code blocks are not headings). A heading found twice has two texts."""
    sections: dict[str, list[tuple[int, str]]] = {}
    for path in sorted(PM_SKILL.rglob("*.md")):
        headings: list[tuple[int, int, str]] = []
        lines = path.read_text(encoding="utf-8").splitlines()
        fenced = False
        for number, line in enumerate(lines):
            if line.startswith("```"):
                fenced = not fenced
            elif not fenced and (match := re.match(r"(#{1,6}) (.+)$", line)):
                headings.append((number, len(match.group(1)), match.group(2).strip()))
        for index, (start, level, title) in enumerate(headings):
            end = next(
                (n for n, lvl, _ in headings[index + 1 :] if lvl <= level), len(lines)
            )
            sections.setdefault(title, []).append(
                (level, "\n".join(lines[start + 1 : end]))
            )
    return sections


@dataclass
class _Recipe:
    name: str
    sections: tuple[str, ...]
    tools: set[str]
    docstring: str

    @property
    def headings(self) -> set[str]:
        return {reference.partition(" > ")[0] for reference in self.sections}


def _recipes() -> tuple[list[_Recipe], Implied]:
    """The module-level functions of the recipe tests that name skill sections
    or call ``agent``, and the module's IMPLIED_TOOLS."""
    tree = ast.parse(RECIPES.read_text(encoding="utf-8"))
    implied: Implied = {}
    recipes = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "IMPLIED_TOOLS" for t in node.targets
        ):
            implied = ast.literal_eval(node.value)
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        sections: tuple[str, ...] = ()
        for decorator in node.decorator_list:
            if (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Name)
                and decorator.func.id == "skill_section"
            ):
                sections = tuple(ast.literal_eval(arg) for arg in decorator.args)
        tools = {
            call.args[0].value
            for call in ast.walk(node)
            if isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "agent"
            and call.args
            and isinstance(call.args[0], ast.Constant)
        }
        if sections or tools or node.name.startswith("test_"):
            recipes.append(
                _Recipe(node.name, sections, tools, ast.get_docstring(node) or "")
            )
    return recipes, implied


def _item_text(reference: str, item: str, text: str) -> str:
    """The bullet ("- **Item**: ...", with its indented lines) or the
    paragraph ("**Item** ...") that a bold item heads."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        bullet = line.startswith(f"- **{item}**")
        if bullet or line.startswith(f"**{item}**"):
            block = [line]
            for following in lines[index + 1 :]:
                if not following.strip() or (bullet and not following.startswith(" ")):
                    break
                block.append(following)
            return "\n".join(block)
    raise AssertionError(
        f"{reference!r}: no bullet or paragraph starts with **{item}**"
    )


def _section_text(reference: str, sections: dict[str, list[tuple[int, str]]]) -> str:
    """The text of "Heading", or of "Heading > Item": the bullet or
    paragraph a bold item heads in it."""
    heading, _, item = reference.partition(" > ")
    found = sections.get(heading, [])
    assert len(found) == 1, (
        f"{reference!r}: {len(found)} skill sections called {heading!r}"
    )
    level, text = found[0]
    assert level == SECTION_LEVEL, (
        f"{reference!r}: {heading!r} is a level-{level} heading, not a section "
        f"({'#' * SECTION_LEVEL} {heading})"
    )
    return _item_text(reference, item, text) if item else text


def _names(tool: str, text: str) -> bool:
    return re.search(rf"(?<![\w]){re.escape(tool)}(?![\w])", text) is not None


def test_there_are_recipe_tests():
    recipes, _ = _recipes()
    assert sum(r.name.startswith("test_") for r in recipes) >= 5


def test_each_recipe_names_existing_skill_sections():
    sections = _skill_sections()
    recipes, _ = _recipes()
    for recipe in recipes:
        assert recipe.sections, f"{recipe.name} names no skill section (skill_section)"
        for reference in recipe.sections:
            _section_text(reference, sections)
        if recipe.name.startswith("test_"):
            docstring = " ".join(recipe.docstring.split())
            for heading in recipe.headings:
                assert f'"{heading}"' in docstring, (
                    f"{recipe.name}'s docstring doesn't name the section \"{heading}\""
                )


def test_each_recipe_calls_only_tools_its_sections_name():
    """A tool a recipe calls is named in one of its sections (for "Heading >
    Item", in that item), or listed in IMPLIED_TOOLS for one of its
    sections: a step the skill asks for without naming the tool."""
    sections = _skill_sections()
    recipes, implied = _recipes()
    for recipe in recipes:
        text = "\n".join(_section_text(ref, sections) for ref in recipe.sections)
        for tool in sorted(recipe.tools):
            asked = set(implied.get(tool, ((), ""))[0])
            assert _names(tool, text) or asked & recipe.headings, (
                f"{recipe.name} calls {tool}, which its sections "
                f"{list(recipe.sections)} don't name"
            )


def test_delete_a_work_package_names_the_relation_step():
    """#385: OpenProject before 16 fails deleting an item that follows
    another one that also goes (OpenProject bug 63831), so "Delete > A work
    package" says to delete that relation first. The delete recipe gets
    delete_work_package_relation through "Change work" in IMPLIED_TOOLS, so
    the check above wouldn't notice the step going."""
    text = _section_text("Delete > A work package", _skill_sections())
    assert _names("delete_work_package_relation", text), (
        '"Delete > A work package" no longer says to delete a relation between '
        "two items that both go before the delete (#385)"
    )


def test_move_a_date_in_a_chain_reads_each_successors_relations():
    """#427: list_work_package_relations shows only the relations of the
    item it was called for, so the walk calls it on each successor too: its
    other predecessors show only there. The chain recipe already calls the
    tool and the item names it elsewhere, so the check above wouldn't notice
    the step going."""
    text = " ".join(
        _section_text("Change work > Move a date in a chain", _skill_sections()).split()
    )
    assert re.search(
        r"`list_work_package_relations`, and call it on each successor", text
    ), (
        '"Change work > Move a date in a chain" no longer says to call '
        "list_work_package_relations on each successor (#427)"
    )


def test_move_a_date_in_a_chain_reads_through_parents():
    """#433: a successor scheduled automatically is also held back by the
    predecessors of each parent above it scheduled automatically, stopping
    before the first one scheduled manually (OpenProject's
    Relations::Scopes::UsedForSchedulingOf and
    WorkPackages::ScheduleDependency#automatically_scheduled_ancestors,
    15-18). An item that moves puts every parent above it up for
    rescheduling, past one scheduled manually
    (WorkPackages::Scopes::ForScheduling), and a parent scheduled
    automatically spans all its descendants, not only its children
    (WorkPackages::SetScheduleService#reschedule_by_descendants). So the
    walk reads the parents to the top, counts their predecessors only up to
    the first one scheduled manually, and lists each such parent's
    children, and those of a child scheduled manually. The recipe already
    calls these tools and the item names them elsewhere, so the generic
    checks wouldn't notice a step going."""
    text = " ".join(
        _section_text("Change work > Move a date in a chain", _skill_sections()).split()
    )
    steps = {
        "reads the parents of each successor scheduled automatically": (
            r"read the parent of each successor scheduled automatically and of "
            r"each item that moves, then every parent above it, to the top"
        ),
        "counts a parent's predecessors only below a parent scheduled manually": (
            r"its predecessors include those of each parent above it scheduled "
            r"automatically, stopping before the first one scheduled manually"
        ),
        "counts the parents' predecessors with the successor's own": (
            r"also show its predecessors\. They hold back each successor "
            r"scheduled automatically below it, unless a parent scheduled "
            r"manually stands between them"
        ),
        "says a parent spans all its descendants": (
            r"A parent scheduled automatically isn't placed by its predecessors: "
            r"it spans all its descendants"
        ),
        "lists the children of each parent scheduled automatically": (
            r"list the children of each parent scheduled automatically that "
            r"the walk reaches with `list_work_package_children`"
        ),
        "lists the children of a child scheduled manually for the span": (
            r"list the children of each one scheduled manually, and go on down"
        ),
        "places each child of a successor by its own predecessors": (
            r"treat each child as a successor: read it with `get_work_package`, "
            r"call `list_work_package_relations` on each one scheduled "
            r"automatically for its own predecessors"
        ),
    }
    for step, pattern in steps.items():
        assert re.search(pattern, text, re.I), (
            f'"Change work > Move a date in a chain" no longer {step} (#433)'
        )
    # A successor's children are placed one by one, not moved as a block.
    assert "move with it, and their children with them" not in text


def test_reparent_and_delete_follow_the_chain_walk():
    """#433: a re-parent or a delete reschedules the child or the deleted
    item's survivors, both parents and every parent above them
    (WorkPackages::UpdateService and DeleteService#reschedule_related), so
    both items walk on as "Move a date in a chain" does. A parent that keeps
    no child becomes a leaf, placed by its predecessors or switched to
    manual (SetScheduleService#reschedule, 15.5-18), and a survivor with
    children keeps its mode: its children lose the predecessor."""
    sections = _skill_sections()
    reparent = " ".join(_section_text("Change work > Re-parent", sections).split())
    delete = " ".join(_section_text("Delete > A work package", sections).split())
    relation = " ".join(_section_text("Delete > A relation", sections).split())
    checks = {
        ("Change work > Re-parent", "walks on as in the chain"): (
            reparent,
            r'walk on as in "Move a date in a chain"',
        ),
        ("Change work > Re-parent", "counts a manual new parent's predecessors"): (
            reparent,
            r"read the new parent's relations with `list_work_package_relations`, "
            r"whatever its scheduling mode",
        ),
        ("Change work > Re-parent", "handles an old parent left with no child"): (
            reparent,
            r"An old parent scheduled automatically that keeps no child becomes "
            r"a leaf",
        ),
        ("Delete > A work package", "reads the parents to the top"): (
            delete,
            r"read that parent and every parent above it, to the top",
        ),
        ("Delete > A work package", "handles a parent left with no child"): (
            delete,
            r'one that keeps no child becomes a leaf, as in "Re-parent"',
        ),
        ("Delete > A work package", "lists a surviving parent's children"): (
            delete,
            r"A survivor with children keeps its mode and spans its descendants: "
            r"the predecessor is lost by each child below it .*?"
            r"`list_work_package_children`",
        ),
        ("Delete > A relation", "says a successor with children keeps its mode"): (
            relation,
            r"A successor with children keeps its mode and spans its descendants",
        ),
    }
    for (item, step), (text, pattern) in checks.items():
        assert re.search(pattern, text), f'"{item}" no longer {step} (#433)'


def test_implied_tools_are_still_unnamed_where_they_are_used(registered):
    """Each IMPLIED_TOOLS entry is a real tool, its sections exist and don't
    name it, and a recipe that lists one of them calls it: once the skill
    names the tool, or no recipe needs the entry, it goes."""
    sections = _skill_sections()
    recipes, implied = _recipes()
    for tool, (asked, where) in implied.items():
        assert tool in registered.params, tool
        assert asked and where, tool
        for heading in asked:
            assert not _names(tool, _section_text(heading, sections)), (
                f"the skill's {heading!r} names {tool}: remove it from IMPLIED_TOOLS"
            )
        assert any(tool in r.tools and set(asked) & r.headings for r in recipes), (
            f"no recipe that names {list(asked)} calls {tool}: "
            "remove it from IMPLIED_TOOLS"
        )


# --- every tool has a decided place in the skill (#601) ------------------------

# Tools the skill doesn't name, on purpose: tool -> why. The skill teaches a
# method, not a catalogue; an agent finds these by their descriptions. A tool
# goes here only when none of the four questions in /add-tool ("The skill's
# part") is a yes. Tools a recipe section asks for without naming them are in
# IMPLIED_TOOLS (tests/test_integration_skill_recipes.py), not here. Every tool
# a reason names (a partner) must be one the skill names.
LEFT_TO_DESCRIPTION = {
    "delete_attachment": "the partner of upload_attachment; deleting is proposed first like every write",
    "delete_membership": "the partner of create_membership; removing is proposed first like every write",
    "delete_time_entry": "the partner of create_time_entry; deleting is proposed first like every write",
    "download_attachment": "reads an attachment; with save_path it writes a local file, and its description says it replaces one there",
    "get_membership": "a plain read; the skill reads members with list_memberships",
    "get_role": "a plain read; the skill reads roles with list_roles",
    "get_sprint": "a plain read; the skill reads sprints with list_sprints",
    "get_user": "a plain read; the skill reads users with list_users",
    "get_work_package_relation": "a plain read; the skill reads relations with list_work_package_relations",
    "list_relation_candidates": "a plain read; create_work_package_relation's description points to it",
    "list_attachments": "a plain read; the skill reads one with get_attachment",
    "update_membership": "the partner of create_membership; changing roles is proposed first like every write",
    "update_time_entry": "the partner of create_time_entry; changing it is proposed first like every write",
}

ADD_TOOL_STEP = (
    '/add-tool (.claude/commands/add-tool.md), "The skill\'s part": teach it in '
    "the skill, or add it to LEFT_TO_DESCRIPTION in tests/test_skill.py with "
    "the reason"
)


def _skill_text() -> str:
    return "\n".join(
        p.read_text(encoding="utf-8") for p in sorted(PM_SKILL.rglob("*.md"))
    )


def test_every_tool_is_taught_or_left_to_its_description(registered):
    """A new tool fails here until someone decides the skill's part in it."""
    text = _skill_text()
    _, implied = _recipes()
    undecided = sorted(
        tool
        for tool in registered.params
        if not _names(tool, text)
        and tool not in implied
        and tool not in LEFT_TO_DESCRIPTION
    )
    assert undecided == [], (
        f"the skill's part is undecided for {undecided}: {ADD_TOOL_STEP}"
    )


def test_tools_left_to_their_description_are_current(registered):
    """An entry goes once its tool is gone, the skill names it, or a recipe
    section implies it; each says why in one line."""
    text = _skill_text()
    _, implied = _recipes()
    for tool, why in LEFT_TO_DESCRIPTION.items():
        assert tool in registered.params, (
            f"{tool} is no tool: remove it from LEFT_TO_DESCRIPTION"
        )
        assert not _names(tool, text), (
            f"the skill names {tool}: remove it from LEFT_TO_DESCRIPTION"
        )
        assert tool not in implied, (
            f"{tool} is in IMPLIED_TOOLS: remove it from LEFT_TO_DESCRIPTION"
        )
        assert why.strip() and "\n" not in why, tool
        for partner in re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", why):
            if partner in registered.params:
                assert _names(partner, text), (
                    f"{tool}'s reason names {partner}, which the skill doesn't"
                )


# --- where to click when the connector can't do a step (#538) -----------------

UI_PATHS = PM_SKILL / "references" / "ui-paths.md"
NOT_IN_THE_API = "Not in the API"
NOT_IN_OP_MCP_YET = "Not in op-mcp yet"


def _ui_rows(section: str) -> dict[str, str]:
    """Step -> its text, for each "### " step under the "## " section."""
    text = UI_PATHS.read_text(encoding="utf-8")
    match = re.search(rf"^## {re.escape(section)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert match, f"{_rel(UI_PATHS)} has no section {section!r}"
    parts = re.split(r"^### (.+)\n", match.group(1), flags=re.M)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def _field(step: str, body: str, name: str) -> str:
    """The text of the "- **Name**" bullet of a step, on one line."""
    match = re.search(rf"^- \*\*{name}\*\*(.*?)(?=^- \*\*|\Z)", body, re.M | re.S)
    assert match, f"{_rel(UI_PATHS)}: {step!r} has no **{name}** bullet"
    return " ".join(match.group(1).split())


def test_the_skill_links_the_click_paths():
    assert "references/ui-paths.md" in (PM_SKILL / "SKILL.md").read_text(
        encoding="utf-8"
    )


def test_each_step_the_api_lacks_has_a_click_path():
    """The "Not in the API" steps are compatibility.md's "Not covered" list:
    a row added to NOT_COVERED needs a click path for the skill, and a step
    the API comes to offer leaves both."""
    rows = set(_ui_rows(NOT_IN_THE_API))
    covered = {what for what, _ in NOT_COVERED}
    assert covered - rows == set(), "NOT_COVERED rows without a click path"
    assert rows - covered == set(), "click paths for steps not in NOT_COVERED"


def test_each_click_path_says_where_it_comes_from_and_how_to_read_it_back(
    registered,
):
    """Every row gives a path (checked on a server, or from OpenProject's
    user guide), a registered tool that reads the result back or "no
    read-back yet", and its issue: "not in the API", or the op-mcp issue
    that adds the tool (/add-tool removes the row when it ships)."""
    for section in (NOT_IN_THE_API, NOT_IN_OP_MCP_YET):
        rows = _ui_rows(section)
        assert rows, f"no steps under {section!r}"
        for step, body in rows.items():
            where = _field(step, body, "Where")
            assert "checked" in where or "user guide" in where, (
                f"{step!r}: say whether the path was checked or comes from "
                "OpenProject's user guide"
            )
            read_back = _field(step, body, "Read back")
            tools = set(re.findall(r"`([a-z_]+)(?:\(|`)", read_back))
            assert tools & set(registered.params) or "no read-back yet" in read_back, (
                f"{step!r}: name a tool that reads it back, or say no read-back yet"
            )
            issue = _field(step, body, "Issue")
            if section == NOT_IN_THE_API:
                assert "not in the API" in issue, step
            else:
                assert re.search(r"#\d+", issue), f"{step!r}: name its issue"
