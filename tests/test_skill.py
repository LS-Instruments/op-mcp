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
  beyond a pattern; review catches those. The examples stay out of the plugin, which would install them for
  every user (docs/skill-overlays.md).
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
