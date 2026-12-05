"""The Claude plugin and its skills are well formed (#186).

- The skills name only real tools, parameters and values (tests/tool_names.py),
  so a tool renamed or removed in a later major fails here, with the file and
  line, instead of misleading the agent.
- Each SKILL.md has the frontmatter claude.ai accepts on upload and Claude
  Code loads: the Agent Skills rules for ``name`` and ``description``, and
  only the keys a skill zip may carry.
- The marketplace and plugin manifests are valid JSON and every path in them
  exists. CI also runs ``claude plugin validate --strict`` (ci.yml).
"""

import asyncio
import json
import re
from pathlib import Path

import pytest
import yaml
from tool_names import Tools, registered_tools, stale_lines

ROOT = Path(__file__).resolve().parent.parent
MARKETPLACE = ROOT / ".claude-plugin" / "marketplace.json"
PLUGINS = ROOT / "plugins"
SKILLS = sorted(PLUGINS.glob("*/skills/*/SKILL.md"))
SKILL_TEXTS = sorted(PLUGINS.glob("*/skills/**/*.md"))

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


@pytest.mark.parametrize("text", SKILL_TEXTS, ids=_rel)
def test_skill_names_only_registered_tools_and_parameters(text, registered):
    assert stale_lines(text.read_text(encoding="utf-8"), registered, _rel(text)) == []


@pytest.mark.parametrize("skill", SKILLS, ids=_rel)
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
