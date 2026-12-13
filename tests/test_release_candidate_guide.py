"""scripts/release_candidate_guide.py and its templates: the step-by-step
guide to the person's part of a release candidate's test (#566).

The guide's standard (the maintainers, #566): a person follows it without
reading another document; one action per numbered step, each command or
prompt in its own copy box; never an instruction inside the expected text.
These tests check what a machine can of that, and the rendering itself.
"""

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        f"_test_{name}", ROOT / "scripts" / f"{name}.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


guide = _load("release_candidate_guide")
RC = "2.1.1rc1"
PLAN = "https://github.com/LS-Instruments/op-mcp/issues/700"
SEEDED = {
    "address": "127.0.0.1",
    "openproject_version": "18.0.2",
    "project_id": 3,
    "target_project_id": 4,
    "entry_id": 5,
    "wp_id": 38,
    "dana_id": 5,
    "eli_id": 6,
    "finn_id": 7,
}


def _render(variant: str, seeded=None, changed: str | None = None) -> str:
    _, reason = guide.variant_for(RC, "2.1.0", variant == "short")
    values = guide.values(
        version=RC,
        previous="2.1.0",
        plan_url=PLAN,
        python="3.14",
        tools="55",
        variant_reason=reason,
        changed=changed or (guide.TEMPLATES / guide.STUB).read_text(),
        seeded=seeded,
        variant=variant,
    )
    return guide.render(variant, values)


@pytest.mark.parametrize("variant", guide.VARIANTS)
@pytest.mark.parametrize("seeded", [None, SEEDED])
def test_every_value_is_filled_in(variant, seeded):
    text = _render(variant, seeded)
    assert "{{" not in text
    assert f"op-mcp=={RC}" in text or f"v{RC}/op-mcp.mcpb" in text
    assert "#700" in text


@pytest.mark.parametrize("variant", guide.VARIANTS)
def test_each_copy_box_belongs_to_a_numbered_step(variant):
    """A command or prompt in an "Expected" paragraph is easy to miss (the
    2.0.1rc1 run, step 4.4): every copy box but the results template's is
    indented under a numbered step."""
    text = _render(variant)
    results = text.index("```markdown")
    for match in re.finditer(
        r"(?m)^( *)```(text|bash|powershell|json)$", text[:results]
    ):
        assert match[1] == "   ", text[match.start() - 200 : match.end()]


@pytest.mark.parametrize("variant", guide.VARIANTS)
def test_expected_text_gives_no_instruction(variant):
    """What to see, never what to do: no prompt to send in an Expected
    paragraph."""
    text = _render(variant)
    for paragraph in re.findall(
        r"(?ms)^\*\*Expected[^\n]*$.*?(?=^- \[ \]|^### |^\*\*A failure)", text
    ):
        assert "```" not in paragraph
        assert not re.search(
            r"\b(go on to|skip to|send|paste|click)\b", paragraph, re.I
        )


@pytest.mark.parametrize("variant", guide.VARIANTS)
def test_every_step_ends_with_a_result_line(variant):
    text = _render(variant)
    text = text[: text.index("```markdown")]  # the results template
    for step in re.split(r"(?m)^### ", text)[1:]:
        if step.startswith(("How to run", "1.3 Nothing to do")):
            continue
        assert "- [ ] Pass / Fail:" in step, step[:60]


def test_the_seeded_numbers_are_in_the_prompts():
    text = _render("full", SEEDED)
    assert "Use list_news to list the news of project 3, 2 entries per page" in text
    assert "Use get_news to show news entry 5." in text
    assert "<project ID>`" in text  # still named in the values table


PROMPT_STEP = re.compile(r"3\.\d+ Run A, prompt (\d+)[a-z]?(?:: |$)")


def _answer_kinds() -> list[tuple[str, str, str]]:
    """docs/client-check.md's table of the kinds of answer, "The prompts":
    (kind, prompt number, the full guide's step), each cell stripped."""
    doc = (ROOT / "docs" / "client-check.md").read_text(encoding="utf-8")
    section = doc.split("\n## The prompts\n", 1)[1].split("\n## ", 1)[0]
    lines = [line for line in section.splitlines() if line.startswith("|")]
    rows = []
    for line in lines[2:]:  # past the header and its rule
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        assert len(cells) == 3, f"not a row of kind, prompt and step: {line!r}"
        rows.append((cells[0], cells[1], cells[2]))
    return rows


def test_every_kind_of_answer_has_its_prompt_in_the_guide() -> None:
    """docs/client-check.md lists each kind of answer the client check
    covers, with its prompt's number and the full guide's step for it; the
    guide is where the prompts live (#471). Each step is in the guide, is
    headed "3.N Run A, prompt <number>: <kind>" with the row's number, and
    has a prompt; and each of the guide's prompt steps has its row."""
    rows = _answer_kinds()
    assert len(rows) >= 4
    steps = {
        step.split("\n", 1)[0]: step
        for step in re.split(r"(?m)^### ", _render("full"))[1:]
    }
    for kind, number, heading in rows:
        assert heading in steps, f"{kind}: no step {heading!r} in the full guide"
        match = PROMPT_STEP.match(heading)
        assert match and match[1] == number, (
            f"{kind}: the step must be headed '3.N Run A, prompt {number}: "
            f"<kind>', with the row's prompt number; it is {heading!r}"
        )
        assert "```text" in steps[heading], f"{kind}: step {heading!r} has no prompt"
    for heading, step in steps.items():
        # A prompt starts a new conversation: so does every prompt step.
        if heading.startswith("3.") and "1. Start a new chat." in step:
            assert PROMPT_STEP.match(heading), (
                f"step {heading!r} starts a prompt: head it "
                "'3.N Run A, prompt <number>: <kind>' and give it its row"
            )
    numbers = [number for _, number, _ in rows]
    assert len(set(numbers)) == len(numbers), f"a prompt number twice: {numbers}"
    in_guide = {match[1] for match in map(PROMPT_STEP.match, steps) if match}
    assert in_guide == set(numbers), (
        "each 'Run A, prompt N' step of the full guide needs its row in "
        f"docs/client-check.md, 'The prompts': the guide has {sorted(in_guide)}, "
        f"the table {sorted(numbers)}"
    )


def test_what_changed_may_name_the_values():
    changed = "### 4.1 A check\n\n1. Send:\n\n   ```text\n   Show work package {{wp_id}}.\n   ```\n\n- [ ] Pass / Fail: ___"
    assert "Show work package 38." in _render("short", SEEDED, changed)


def test_an_unknown_value_is_refused():
    with pytest.raises(guide.GuideError, match="nonsense"):
        _render("short", None, "{{nonsense}}")


def test_the_guide_fits_one_comment():
    for variant in guide.VARIANTS:
        bodies = guide.comments(_render(variant), RC, guide.heading(variant))
        assert len(bodies) == 1
        assert bodies[0].startswith(guide.marker(RC))


def test_a_long_guide_is_split_before_a_part(monkeypatch):
    monkeypatch.setattr(guide, "LIMIT", 20_000)
    bodies = guide.comments(_render("full"), RC, "The guide")
    assert len(bodies) > 1
    assert all(len(b) < 20_500 for b in bodies)
    assert all(b.startswith(guide.marker(RC)) for b in bodies)
    assert "(part 2 of" in bodies[1]


@pytest.mark.parametrize(
    "version, previous, unchanged, variant",
    [
        ("2.1.1rc1", "2.1.0", True, "short"),
        ("2.1.1rc1", "2.1.0", False, "full"),
        ("2.1.1rc1", "2.1.0", None, "full"),
        ("2.1.0rc1", "2.0.1", True, "full"),  # not a patch release
        ("2.1.1rc1", None, True, "full"),
    ],
)
def test_the_short_plan_only_for_an_unchanged_patch_release(
    version, previous, unchanged, variant
):
    assert guide.variant_for(version, previous, unchanged)[0] == variant


@pytest.mark.parametrize(
    "issue",
    [
        "https://github.com/AndyEverything/openproject-mcp-server/issues/1",
        "https://github.com/LS-Instruments/op-mcp/pull/700",
        "https://github.com/LS-Instruments/op-mcp/issues/700/../../../x",
        "700",
    ],
)
def test_the_guide_is_posted_on_a_plan_of_this_repository_only(tmp_path, issue):
    calls = []

    def run(args):
        calls.append(args)
        return 0, "", ""

    with pytest.raises(guide.GuideError, match="not an issue of"):
        guide.post(run, issue, ["body"], tmp_path)
    assert calls == []


def test_the_stub_is_copied_once_for_whoever_writes_part_4(tmp_path):
    first = guide.what_changed(tmp_path)
    assert guide.NOT_WRITTEN in first
    (tmp_path / guide.STUB).write_text("### 4.1 Written")
    assert guide.what_changed(tmp_path) == "### 4.1 Written"


def _git(top: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=top,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


@pytest.mark.parametrize(
    ("line", "same"),
    [('  version: "2.1.1"', True), ('"version": "2.1.1",', True), ("new step", False)],
)
def test_only_version_lines_leave_the_extension_unchanged(tmp_path, line, same):
    """With the git this machine has: Apple's git reads no ``\\s`` in ``-I``."""
    skill = tmp_path / "plugins" / "op-mcp" / "skills" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text('---\nname: x\n  version: "2.1.0"\n---\nbody\n')
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "previous")
    previous = _git(tmp_path, "rev-parse", "HEAD")
    text = skill.read_text()
    skill.write_text(
        text.replace('  version: "2.1.0"', line)
        if line.lstrip().startswith(("version", '"version'))
        else text + line + "\n"
    )
    _git(tmp_path, "commit", "-qam", "candidate")

    def run(args: list[str]) -> tuple[int, str, str]:
        done = subprocess.run(args, cwd=tmp_path, capture_output=True, text=True)
        return done.returncode, done.stdout, done.stderr

    assert guide.unchanged(run, previous, "HEAD") is same


def test_a_network_address_is_never_posted():
    shown = guide.public({**SEEDED, "address": "192.168.1.50"})
    assert "192.168.1.50" not in str(shown)
    assert shown["address"] == "<address>"
    assert guide.public(SEEDED) is SEEDED


def test_a_network_url_without_an_address_is_never_posted():
    """N2: the URL's own host is checked too, not only the address."""
    shown = guide.public({"url": "http://192.168.1.50:8080", "project_id": 3})
    assert "192.168.1.50" not in str(shown)


def test_a_private_registry_is_never_posted():
    """N1: a registry host names the organisation's network."""
    shown = guide.public({**SEEDED, "image": "registry.corp.internal/m/op:18.0.2"})
    assert "registry.corp.internal" not in str(shown)
    assert shown["image"] == "<registry>/m/op:18.0.2"
    assert guide.public({**SEEDED, "image": "openproject/openproject:18.0.2"})[
        "image"
    ] == ("openproject/openproject:18.0.2")
