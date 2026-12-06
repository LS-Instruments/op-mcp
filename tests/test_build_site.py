"""The landing page builds, states the repository's facts, and is well formed (#346).

scripts/build_site.py fills landing/ with the facts that change per release;
these tests build it into a temporary directory (no network) and check what
a reader and a crawler get: the facts against their sources, the head tags
and the JSON-LD, the links, and the install commands' Python pin.
scripts/lighthouse_check.py, which the Pages workflow runs on Lighthouse's
reports, is checked at the end.
"""

import importlib.util
import json
import re
import struct
import subprocess
import sys
import tomllib
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

import pytest
import yaml

from openproject_mcp import compat, tool_errors

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


site = _load("build_site")
lighthouse = _load("lighthouse_check")
og_image = _load("render_og_image")

PYTHON = (ROOT / ".python-version").read_text(encoding="utf-8").strip()


class Page(HTMLParser):
    """What the tests need from the built HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_attrs: dict[str, str | None] = {}
        self.title = ""
        self.meta: dict[str, str] = {}
        self.links: list[dict[str, str | None]] = []
        self.hrefs: list[str] = []
        self.srcs: list[str] = []
        self.ids: list[str] = []
        self.headings: list[int] = []
        self.images: list[dict[str, str | None]] = []
        self.scripts: list[tuple[str | None, str]] = []
        self.code_blocks: list[str] = []
        self._in: list[str] = []
        self._script_type: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if attributes.get("id"):
            self.ids.append(attributes["id"])
        if tag == "html":
            self.html_attrs = attributes
        elif tag == "meta":
            key = attributes.get("name") or attributes.get("property")
            if key:
                self.meta[key] = attributes.get("content") or ""
        elif tag == "link":
            self.links.append(attributes)
        elif tag == "a":
            self.hrefs.append(attributes.get("href") or "")
        elif tag == "img":
            self.images.append(attributes)
            self.srcs.append(attributes.get("src") or "")
        elif re.fullmatch(r"h[1-6]", tag):
            self.headings.append(int(tag[1]))
        elif tag == "script":
            self._script_type = attributes.get("type")
        if tag in {"title", "script", "pre"}:
            self._in.append(tag)
            self._text = []

    def handle_endtag(self, tag):
        if self._in and tag == self._in[-1]:
            self._in.pop()
            text = "".join(self._text)
            if tag == "title":
                self.title = text.strip()
            elif tag == "script":
                self.scripts.append((self._script_type, text))
            elif tag == "pre":
                self.code_blocks.append(text)

    def handle_data(self, data):
        if self._in:
            self._text.append(data)


@pytest.fixture(scope="module")
def facts():
    return site.read_facts(site.tree_reader())


@pytest.fixture(scope="module")
def built(tmp_path_factory, facts) -> Path:
    out = tmp_path_factory.mktemp("landing")
    site.build(out, facts)
    return out


@pytest.fixture(scope="module")
def page(built) -> Page:
    parser = Page()
    parser.feed((built / "index.html").read_text(encoding="utf-8"))
    parser.close()
    return parser


# --- the facts -------------------------------------------------------------------


def test_the_facts_match_their_sources(facts):
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    snapshot = json.loads(
        (ROOT / "tests" / "snapshots" / "tools_list.json").read_text(encoding="utf-8")
    )
    from openproject_mcp.utils import tool_docs

    assert facts.version == pyproject["project"]["version"]
    assert facts.python == PYTHON
    assert facts.tool_count == len(snapshot)
    assert [title for title, _ in facts.areas] == list(tool_docs.sections().values())
    assert facts.oldest_major == compat.OLDEST_SUPPORTED_MAJOR
    assert facts.newest_major == compat.NEWEST_TESTED_MAJOR
    assert facts.error_categories == len(tool_errors.CATEGORIES)


def test_the_facts_can_come_from_a_git_ref():
    """The Pages workflow reads them from the latest release's tag."""
    try:
        subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            check=True,
        )
    except OSError, subprocess.CalledProcessError:
        pytest.skip("not a git checkout")
    from_head = site.read_facts(site.git_reader("HEAD"))
    assert from_head.tool_count > 0
    assert from_head.version.count(".") == 2


def _fake(files: dict[str, str]):
    real = site.tree_reader()

    def read(path: str) -> str:
        return files[path] if path in files else real(path)

    return read


def test_a_supported_range_other_than_four_majors_fails_the_build():
    compat_source = (ROOT / "openproject_mcp" / "compat.py").read_text(encoding="utf-8")
    widened = re.sub(
        r"^OLDEST_SUPPORTED_MAJOR = \d+",
        f"OLDEST_SUPPORTED_MAJOR = {compat.OLDEST_SUPPORTED_MAJOR - 1}",
        compat_source,
        flags=re.M,
    )
    with pytest.raises(ValueError, match="last 4 majors"):
        site.read_facts(_fake({"openproject_mcp/compat.py": widened}))


def test_areas_that_dont_add_up_fail_the_build():
    tools = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    broken = re.sub(r"offers \*\*\d+ tools", "offers **1 tools", tools)
    with pytest.raises(ValueError, match="add up"):
        site.read_facts(_fake({"docs/tools.md": broken}))


def test_an_unknown_placeholder_fails_the_build():
    with pytest.raises(ValueError, match="unknown placeholders"):
        site.fill("{{version}} {{nonsense}}", {"version": "1.0.0"}, "x.html")


def test_the_build_fails_once_every_major_has_a_native_server(facts):
    later = site.Facts(**{**facts.__dict__, "oldest_major": 18, "newest_major": 21})
    with pytest.raises(ValueError, match="comparison"):
        site.values(later)


# --- the built files -------------------------------------------------------------


def test_every_template_file_is_built_and_every_placeholder_filled(built):
    sources = {
        path.relative_to(site.TEMPLATE)
        for path in site.TEMPLATE.rglob("*")
        if path.is_file() and not path.name.startswith(".")
    }
    assert {path.relative_to(built) for path in built.rglob("*") if path.is_file()} == (
        sources
    )
    for path in built.rglob("*"):
        if path.suffix in site.FILLED:
            text = path.read_text(encoding="utf-8")
            assert "{{" not in text and "}}" not in text, path.name


def test_the_page_states_the_facts(page, built, facts):
    text = (built / "index.html").read_text(encoding="utf-8")
    assert f"<strong>{facts.tool_count}</strong> MCP tools" in text
    assert (
        f"OpenProject <strong>{facts.oldest_major}–{facts.newest_major}</strong>"
        in (text)
    )
    assert f"Release <strong>{facts.version}</strong>" in text
    assert f"/blob/v{facts.version}/docs/tools.md" in text
    for title, count in facts.areas:
        assert f'{title} <span class="count">({count})</span>' in text


def test_the_head_has_the_seo_tags(page, built):
    assert page.html_attrs.get("lang") == "en"
    assert 50 <= len(page.title) <= 60, page.title
    assert "OpenProject MCP server" in page.title
    description = page.meta["description"]
    assert 120 <= len(description) <= 160, (len(description), description)
    canonical = [link["href"] for link in page.links if link.get("rel") == "canonical"]
    assert canonical == [site.SITE_URL]
    assert site.SITE_URL == "https://ls-instruments.github.io/op-mcp/"
    for key in (
        "og:type",
        "og:title",
        "og:description",
        "og:url",
        "og:image",
        "og:image:alt",
        "twitter:card",
        "twitter:title",
        "twitter:description",
        "twitter:image",
    ):
        assert page.meta.get(key), key
    assert page.meta["og:url"] == site.SITE_URL
    assert page.meta["og:description"] == description
    assert page.meta["twitter:card"] == "summary_large_image"
    for key in ("og:image", "twitter:image"):
        image = page.meta[key]
        assert image.startswith(site.SITE_URL), image
        assert (built / image.removeprefix(site.SITE_URL)).is_file(), image
    assert (page.meta["og:image:width"], page.meta["og:image:height"]) == (
        "1200",
        "630",
    )
    icons = [link["href"] for link in page.links if link.get("rel") == "icon"]
    assert icons and all((built / icon).is_file() for icon in icons)


def test_the_json_ld_describes_the_software(page, facts):
    blocks = [text for kind, text in page.scripts if kind == "application/ld+json"]
    assert len(blocks) == 1
    data = json.loads(blocks[0])
    assert data["@context"] == "https://schema.org"
    by_type = {node["@type"]: node for node in data["@graph"]}
    app = by_type["SoftwareApplication"]
    assert app["name"] == "op-mcp"
    assert app["description"] == site.description(facts)
    assert app["applicationCategory"] == "DeveloperApplication"
    assert app["operatingSystem"]
    assert app["softwareVersion"] == facts.version
    assert app["offers"]["price"] == "0"
    assert app["license"].endswith(f"/blob/v{facts.version}/LICENSE")
    assert app["downloadUrl"] == f"https://pypi.org/project/op-mcp/{facts.version}/"
    assert app["installUrl"] == f"{site.SITE_URL}#quick-start"
    assert site.REPO_URL in app["sameAs"]
    assert "aggregateRating" not in app and "review" not in app  # none exist
    source = by_type["SoftwareSourceCode"]
    assert source["codeRepository"] == site.REPO_URL
    assert source["targetProduct"] == {"@id": app["@id"]}


def test_the_headings_are_in_order(page):
    assert page.headings.count(1) == 1
    assert page.headings[0] == 1
    for before, after in zip(page.headings, page.headings[1:], strict=False):
        assert after <= before + 1, page.headings


def test_ids_are_unique_and_images_have_alt_text(page):
    assert len(page.ids) == len(set(page.ids))
    assert page.images
    assert all(image.get("alt") is not None for image in page.images)
    assert "main" in page.ids


def test_the_links_resolve(page, built):
    """In-page anchors exist, relative files were built, and links into the
    repository at the release tag name files that exist (the build from the
    working tree links its own version, whose files are these)."""
    blob = re.compile(
        re.escape(site.REPO_URL) + r"/blob/(?P<ref>[^/]+)/(?P<path>[^#]+)"
    )
    broken = []
    for href in page.hrefs + page.srcs + [link["href"] or "" for link in page.links]:
        if href.startswith("#"):
            if href[1:] not in page.ids:
                broken.append(href)
        elif not re.match(r"[a-z]+:", href):
            if not (built / href).is_file():
                broken.append(href)
        elif (match := blob.match(href)) and not (ROOT / match["path"]).exists():
            broken.append(href)
    assert broken == []


def test_no_link_uses_plain_http(built):
    for path in built.rglob("*"):
        if path.suffix in site.FILLED:
            text = path.read_text(encoding="utf-8")
            attributes = re.findall(r'(?:href|src|content)="(http://[^"]*)"', text)
            assert attributes == [], path.name
            if path.suffix != ".html":  # the HTML's code samples name local servers
                assert "http://" not in text.replace(
                    "http://www.sitemaps.org/schemas/sitemap/0.9", ""
                ), path.name


def test_every_uv_example_pins_the_supported_python(page):
    """CLAUDE.md, "Python": every uvx / uv tool example has --python."""
    commands = 0
    for block in page.code_blocks:
        if '"args"' in block:
            args = json.loads(block)["mcpServers"]["openproject"]["args"]
            assert args[:2] == ["--python", PYTHON], args
            commands += 1
            continue
        for line in block.splitlines():
            if re.search(r"\buvx\b|\buv tool (?:install|run)\b", line):
                assert re.search(rf"--python {re.escape(PYTHON)}(?:\s|$)", line), line
                commands += 1
    assert commands >= 4


def test_examples_use_placeholder_instances_only(built):
    text = (built / "index.html").read_text(encoding="utf-8")
    instances = set(re.findall(r"https?://([\w.-]+\.\w+)", text))
    allowed = {
        "ls-instruments.github.io",
        "github.com",
        "pypi.org",
        "docs.astral.sh",
        "schema.org",
        "openproject.example.com",
    }
    assert instances <= allowed, instances - allowed


def test_the_comparison_quotes_docs_native_mcp(built):
    """The page's facts about OpenProject's server come from docs/native-mcp.md."""
    native = (ROOT / "docs" / "native-mcp.md").read_text(encoding="utf-8")
    page_text = (built / "index.html").read_text(encoding="utf-8")
    for fact in ("25 tools", "18.0.1", "17.2", "December 2026"):
        assert fact in page_text and fact in native, fact


def test_sitemap_and_robots(built):
    sitemap = ElementTree.parse(built / "sitemap.xml").getroot()
    namespace = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    assert [loc.text for loc in sitemap.iter(f"{namespace}loc")] == [site.SITE_URL]
    robots = (built / "robots.txt").read_text(encoding="utf-8")
    assert f"Sitemap: {site.SITE_URL}sitemap.xml" in robots.splitlines()
    assert "Disallow: /" not in robots


def test_the_preview_image_is_1200_by_630():
    assert og_image.png_size(og_image.PNG) == og_image.SIZE == (1200, 630)
    svg = og_image.SVG.read_text(encoding="utf-8")
    assert 'width="1200" height="630"' in svg


def test_png_size_refuses_other_files(tmp_path):
    path = tmp_path / "x.png"
    path.write_bytes(b"GIF89a" + bytes(30))
    with pytest.raises(ValueError, match="not a PNG"):
        og_image.png_size(path)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", 2, 3)
    )
    assert og_image.png_size(path) == (2, 3)


def test_links_into_the_release_must_exist_there(built, facts):
    assert site.missing_docs(built, facts, site.tree_reader()) == []

    def without_versioning(path: str) -> str:
        if path == "docs/versioning.md":
            raise FileNotFoundError(path)
        return site.tree_reader()(path)

    assert site.missing_docs(built, facts, without_versioning) == ["docs/versioning.md"]


def test_main_builds_into_the_given_directory(tmp_path, capsys):
    assert site.main(["--out", str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / "index.html").is_file()
    assert "facts from the working tree" in capsys.readouterr().out


# --- the workflow ---------------------------------------------------------------


def test_the_workflow_deploys_the_latest_releases_facts():
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    )
    triggers = workflow.pop(True, workflow.get("on"))
    for path in ("landing/**", "scripts/build_site.py"):
        assert path in triggers["push"]["paths"], path
        assert path in triggers["pull_request"]["paths"], path
    build = "\n".join(
        step.get("run", "") for step in workflow["jobs"]["build"]["steps"]
    )
    assert 'build_site.py --facts-from "$TAG"' in build
    assert workflow["permissions"] == {"contents": "read"}
    deploy = workflow["jobs"]["deploy"]
    assert deploy["permissions"] == {"pages": "write", "id-token": "write"}
    assert deploy["environment"]["name"] == "github-pages"


# --- the Lighthouse check -------------------------------------------------------


def _report(only=None, **scores):
    names = {"best_practices": "best-practices"}
    return {
        "finalDisplayedUrl": "http://127.0.0.1:8000/",
        "configSettings": {"onlyCategories": only},
        "categories": {
            names.get(key, key): {"score": value} for key, value in scores.items()
        },
    }


def test_lighthouse_scores_at_the_thresholds_pass():
    found = lighthouse.scores(
        _report(performance=0.9, accessibility=0.95, best_practices=0.95, seo=1)
    )
    assert found == {
        "performance": 90,
        "accessibility": 95,
        "best-practices": 95,
        "seo": 100,
    }
    assert lighthouse.failures(found) == []


def test_lighthouse_scores_below_or_missing_fail():
    found = lighthouse.scores(
        _report(performance=0.89, accessibility=None, best_practices=1, seo=0.92)
    )
    assert lighthouse.failures(found) == [
        "performance: 89 < 90",
        "accessibility: no score < 95",
        "seo: 92 < 100",
    ]
    assert lighthouse.failures(lighthouse.scores(_report())) != []


def test_lighthouse_checks_only_the_categories_a_run_asked_for():
    found = lighthouse.scores(_report(only=["accessibility"], accessibility=1))
    assert found == {"accessibility": 100}
    with pytest.raises(ValueError, match="no threshold"):
        lighthouse.scores(_report(only=["pwa"]))


def test_lighthouse_main_reports_and_fails(tmp_path, capsys):
    good = tmp_path / "good.json"
    good.write_text(
        json.dumps(_report(performance=1, accessibility=1, best_practices=1, seo=1))
    )
    dark = tmp_path / "dark.json"
    dark.write_text(json.dumps(_report(only=["accessibility"], accessibility=0.9)))
    assert lighthouse.main([str(good)]) == 0
    assert "| seo | 100 | 100 |" in capsys.readouterr().out
    assert lighthouse.main([str(good), str(dark)]) == 1
    assert "::error::Lighthouse dark.json: accessibility: 90 < 95" in (
        capsys.readouterr().out
    )
    assert lighthouse.main([]) == 2
