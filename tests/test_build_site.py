"""The landing page builds, states the repository's facts, and is well formed (#346).

scripts/build_site.py fills landing/ with the facts that change per release;
these tests build it into a temporary directory (no network) and check what
a reader and a crawler get: the facts against their sources, the head tags
and the JSON-LD, the links, and the install commands' Python pin.
scripts/lighthouse_check.py, which the Pages workflow runs on Lighthouse's
reports, is checked at the end.
"""

import dataclasses
import html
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
        self.pre_attrs: list[dict[str, str | None]] = []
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
        elif tag == "pre":
            self.pre_attrs.append(attributes)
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

    # The page describes the last release, so its version is the manifest's.
    # pyproject.toml agrees between releases; a release candidate's version
    # commit sets it to X.Y.ZrcN and leaves the manifest as it is (#504).
    manifest = json.loads(
        (ROOT / ".release-please-manifest.json").read_text(encoding="utf-8")
    )
    assert facts.version == manifest["."]
    version = pyproject["project"]["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+rc\d+", version):
        assert facts.version == version
    assert facts.python == PYTHON
    assert facts.tool_count == len(snapshot)
    assert [title for title, _ in facts.areas] == list(tool_docs.sections().values())
    assert facts.oldest_major == compat.OLDEST_SUPPORTED_MAJOR
    assert facts.newest_major == compat.NEWEST_TESTED_MAJOR
    assert facts.error_categories == len(tool_errors.CATEGORIES)


def test_the_facts_can_come_from_a_git_ref(facts):
    """The Pages workflow reads them from the latest release's tag: read at
    HEAD, they are the working tree's when their sources are unchanged."""
    try:
        subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            check=True,
        )
    except OSError, subprocess.CalledProcessError:
        pytest.skip("not a git checkout")
    sources: list[str] = []
    tree = site.tree_reader()

    def recording(path: str) -> str:
        sources.append(path)
        return tree(path)

    site.read_facts(recording)
    from_head = site.read_facts(site.git_reader("HEAD"))
    unchanged = (
        subprocess.run(
            ["git", "diff", "--quiet", "HEAD", "--", *sources], cwd=ROOT
        ).returncode
        == 0
    )
    if unchanged:
        assert from_head == facts
    else:
        manifest = site.git_reader("HEAD")(".release-please-manifest.json")
        assert from_head.version == json.loads(manifest)["."]
    with pytest.raises(subprocess.CalledProcessError):
        site.git_reader("no-such-ref")(".python-version")


def test_an_unreadable_ref_fails_with_a_message(tmp_path):
    with pytest.raises(SystemExit, match="no-such-ref.*fatal"):
        site.main(["--facts-from", "no-such-ref", "--out", str(tmp_path / "out")])
    assert not (tmp_path / "out").exists()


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


def test_values_escape_html_and_the_json_ld_cant_end_its_script(facts, monkeypatch):
    """No real title or description has a character to escape yet."""
    odd = 'Say "hi" & <b>bye</b></script><script>alert(1)</script>'
    monkeypatch.setattr(site, "description", lambda _facts: odd)
    (_, count), *rest = facts.areas
    tricky = dataclasses.replace(facts, areas=(("Users & <roles>", count), *rest))
    table = site.values(tricky)
    assert '<li>Users &amp; &lt;roles&gt; <span class="count">' in table["areas"]
    assert table["description"] == html.escape(odd)
    assert '"' not in table["description"] and "<" not in table["description"]
    assert "</" not in table["json_ld"]
    graph = json.loads(table["json_ld"])["@graph"]
    assert graph[0]["description"] == odd
    page = Page()
    page.feed(f"<ul>{table['areas']}</ul>")
    page.feed(f'<meta name="description" content="{table["description"]}">')
    page.feed(f'<script type="application/ld+json">{table["json_ld"]}</script>')
    page.close()
    assert page.meta["description"] == odd
    assert [kind for kind, _ in page.scripts] == ["application/ld+json"]
    assert json.loads(page.scripts[0][1])["@graph"][0]["description"] == odd


def test_every_value_is_used_by_the_template(facts):
    used = {
        match[1]
        for path in site.TEMPLATE.rglob("*")
        if path.is_file() and path.suffix in site.FILLED
        for match in site.PLACEHOLDER.finditer(path.read_text(encoding="utf-8"))
    }
    assert set(site.values(facts)) == used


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
        assert f'{html.escape(title)} <span class="count">({count})</span>' in text


def test_the_head_has_the_seo_tags(page, built):
    assert page.html_attrs.get("lang") == "en"
    assert 50 <= len(page.title) <= 60, page.title
    assert "OpenProject MCP server" in page.title
    description = page.meta["description"]
    assert 120 <= len(description) <= 160, (len(description), description)
    # Google shows the opening words; lead with what people search for (#646).
    assert description.startswith(
        "OpenProject MCP server and Claude project management skill"
    )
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
    # language_TERRITORY (Open Graph); the page is in British English
    assert page.meta["og:locale"] == "en_GB"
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
    # Google Search Console verifies the property by this tag; without it the
    # property loses its verification (#644).
    assert (
        page.meta.get("google-site-verification")
        == "6_Cniy6O_PYZFAkdeMjfiHzm7STrV8yVd4AenivkHfM"
    )


def test_every_listing_opens_with_the_pitch(facts):
    """The maintainers chose one pitch for every listing (#523): the README,
    the site, PyPI's summary (#535), the image's label, the extension and the
    plugin. What search engines read leads with the words people search for
    (#646): PyPI's summary and the image's label are that lead and the pitch,
    the site's description starts with the lead (it has to fit 160
    characters). GitHub's repository description, which the release's image
    labels take over the Dockerfile's, is set by hand to the same text."""
    readme = (ROOT / "README.md").read_text("utf-8")
    pitch = re.search(r"^\*\*(Let Claude .+)\*\*$", readme, re.MULTILINE)
    assert pitch, "the README's bold opening line"
    pitch = pitch[1]
    lead = "OpenProject MCP server and Claude project management skill: "
    searched = lead + pitch[0].lower() + pitch[1:]
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))
    assert pyproject["project"]["description"] == searched
    dockerfile = (ROOT / "Dockerfile").read_text("utf-8").splitlines()
    instructions = "\n".join(
        line for line in dockerfile if not line.lstrip().startswith("#")
    )
    labels = re.findall(
        r'org\.opencontainers\.image\.description="([^"]*)"', instructions
    )
    assert labels == [searched]
    assert site.description(facts).startswith(lead)
    listings = {
        "the extension": json.loads(
            (ROOT / "bundle" / "manifest.json").read_text(encoding="utf-8")
        )["description"],
        "the plugin": json.loads(
            (ROOT / "plugins" / "op-mcp" / ".claude-plugin" / "plugin.json").read_text(
                encoding="utf-8"
            )
        )["description"],
        "the marketplace": json.loads(
            (ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8")
        )["plugins"][0]["description"],
    }
    for name, text in listings.items():
        assert text.startswith(pitch.removesuffix(".")), name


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
    assert "macOS (Apple Silicon)" in app["operatingSystem"]  # no Intel Macs (#230)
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


def test_code_blocks_are_named_and_reachable_by_keyboard(page):
    """They scroll sideways; Safari only scrolls them by keyboard when they
    take the focus."""
    assert page.pre_attrs
    for attributes in page.pre_attrs:
        assert attributes.get("tabindex") == "0", attributes
        assert attributes.get("role") == "region", attributes
        assert attributes.get("aria-label"), attributes


def test_ids_are_unique_and_images_have_alt_text(page):
    assert len(page.ids) == len(set(page.ids))
    assert page.images
    assert all(image.get("alt") is not None for image in page.images)
    assert "main" in page.ids


def test_the_links_resolve(page, built):
    """In-page anchors exist, relative files were built, and links into the
    repository name files that exist. The build from the working tree links
    the manifest's release tag; the paths are checked in the working tree,
    which between releases is main, not the tagged files."""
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
    # The site shows one uvx command, Claude Code's; the README has the
    # others (#531).
    assert commands >= 1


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


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_the_comparison_quotes_docs_native_mcp(built):
    """The page's facts about OpenProject's server come from docs/native-mcp.md."""
    native = (ROOT / "docs" / "native-mcp.md").read_text(encoding="utf-8")
    page_text = (built / "index.html").read_text(encoding="utf-8")
    for fact in ("25 tools", "18.0.3", "17.2", "January 2027"):
        assert fact in page_text and fact in native, fact
    major = site.NATIVE_COMMUNITY_MAJOR
    assert f"Since {major}.0 it is part of the Community edition" in _flat(native)
    assert f"part of the Community edition since {major}.0" in _flat(page_text)


def _native_table() -> list[tuple[str, str]]:
    native = (ROOT / "docs" / "native-mcp.md").read_text(encoding="utf-8")
    section = native.split("## Which one to use", 1)[1].split("\n## ", 1)[0]
    rows = []
    for line in section.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if cells != ["You need", "Use"] and not set("".join(cells)) <= {"-"}:
            rows.append((cells[0], cells[1]))
    return rows


def test_the_comparison_table_is_docs_native_mcps(built):
    """Row for row, but for the one whose majors the build fills in."""
    text = html.unescape((built / "index.html").read_text(encoding="utf-8"))
    # The comparison's own table, not the example conversation's (#523).
    section = text.split('<table class="which-one"', 1)[1].split("</table>", 1)[0]
    page_rows = re.findall(r"<tr><td>(.*?)</td><td>(.*?)</td></tr>", section)
    doc_rows = _native_table()
    assert len(page_rows) == len(doc_rows) > 1
    older = [n for n, row in enumerate(doc_rows) if row[0].startswith("OpenProject ")]
    assert len(older) == 1
    (page_need, page_use), (_, doc_use) = (
        page_rows.pop(older[0]),
        doc_rows.pop(older[0]),
    )
    assert page_rows == doc_rows
    assert page_use == doc_use == "op-mcp"
    assert page_need.startswith("OpenProject ")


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
    assert site.main(["--out", str(tmp_path / "out")]) == 0  # over an earlier build


@pytest.mark.parametrize(
    "out",
    [ROOT, ROOT.parent, site.TEMPLATE, site.TEMPLATE / "x"],
    ids=["checkout", "above-checkout", "template", "in-template"],
)
def test_the_build_refuses_to_empty_the_checkout_or_the_template(out, facts):
    with pytest.raises(ValueError, match="--out"):
        site.build(out, facts)
    assert (site.TEMPLATE / "index.html").is_file()
    assert (ROOT / "pyproject.toml").is_file()


def test_the_build_refuses_a_directory_it_didnt_write(tmp_path, facts):
    out = tmp_path / "out"
    out.mkdir()
    (out / "notes.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(SystemExit, match="doesn't write"):
        site.main(["--out", str(out)])
    assert (out / "notes.txt").read_text(encoding="utf-8") == "mine"
    (out / "notes.txt").unlink()
    site.build(out, facts)  # empty: fine


# --- the workflow ---------------------------------------------------------------


def test_the_workflow_deploys_the_latest_releases_facts():
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    )
    triggers = workflow.pop(True, workflow.get("on"))
    for path in ("landing/**", "scripts/build_site.py"):
        assert path in triggers["push"]["paths"], path
        assert path in triggers["pull_request"]["paths"], path
    steps = workflow["jobs"]["build"]["steps"]
    build = "\n".join(step.get("run", "") for step in steps)
    assert 'build_site.py --facts-from "$TAG"' in build
    # Standard library only: nothing locked is installed where the page is built.
    assert "uv sync" not in build and "--locked" not in build
    # A scheduled run compares the live site with the release's build.
    names = [step.get("name") for step in steps]
    assert names.index("Build with the latest release's facts") < names.index("Deploy?")
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["jobs"]["build"]["permissions"] == {
        "contents": "read",
        "pages": "read",
    }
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
        json.dumps(_report(performance=1, accessibility=1, best_practices=1, seo=1)),
        encoding="utf-8",
    )
    dark = tmp_path / "dark.json"
    dark.write_text(
        json.dumps(_report(only=["accessibility"], accessibility=0.9)), encoding="utf-8"
    )
    assert lighthouse.main([str(good)]) == 0
    assert "| seo | 100 | 100 |" in capsys.readouterr().out
    assert lighthouse.main([str(good), str(dark)]) == 1
    assert "::error::Lighthouse dark.json: accessibility: 90 < 95" in (
        capsys.readouterr().out
    )
    assert lighthouse.main([]) == 2
