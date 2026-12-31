"""scripts/release_candidate_guide.py and its templates: the step-by-step
guide to the person's part of a release candidate's test (#566).

The guide's standard (the maintainers, #566): a person follows it without
reading another document; one action per numbered step, each command or
prompt in its own copy box; never an instruction inside the expected text.
These tests check what a machine can of that, and the rendering itself.
"""

import importlib.util
import json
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
    "meeting_id": 9,
    "attachment_id": 12,
    "dana_id": 5,
    "eli_id": 6,
    "finn_id": 7,
}


MANIFEST = ROOT / "bundle" / "manifest.json"


def _render(
    variant: str, seeded=None, changed: str | None = None, floor: str | None = None
) -> str:
    _, reason = guide.variant_for(RC, "2.1.0", variant == "short")
    values = guide.values(
        version=RC,
        previous="2.1.0",
        plan_url=PLAN,
        python="3.14",
        tools="55",
        variant_reason=reason,
        changed=changed or (guide.TEMPLATES / guide.STUB).read_text(encoding="utf-8"),
        seeded=seeded,
        variant=variant,
        desktop_floor=floor or guide.desktop_floor(MANIFEST.read_text("utf-8")),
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
    # An Expected inside a numbered step hides from this check, and from the
    # person who looks for it after the steps.
    assert not re.findall(r"(?m)^.+\*\*Expected.*$", text)
    for paragraph in re.findall(
        r"(?ms)^\*\*Expected[^\n]*$.*?(?=^- \[ \]|^### |^\*\*A failure)", text
    ):
        assert "```" not in paragraph
        assert not re.search(
            r"\b(go on to|skip to|send|paste|click|repeat step|quit Desktop)\b",
            paragraph,
            re.I,
        )


@pytest.mark.parametrize("variant", guide.VARIANTS)
def test_every_step_ends_with_a_result_line(variant):
    text = _render(variant)
    text = text[: text.index("```markdown")]  # the results template
    for step in re.split(r"(?m)^### ", text)[1:]:
        if step.startswith("How to run"):
            continue
        assert "- [ ] Pass / Fail:" in step, step[:60]


def test_the_seeded_numbers_are_in_the_prompts():
    text = _render("full", SEEDED)
    assert "Use list_news to list the news of project 3, 2 entries per page" in text
    assert "Use get_news to show news entry 5." in text
    assert "Use get_meeting to show meeting 9, 2 agenda items per page." in text
    assert "Use download_attachment to get attachment 12 as base64." in text
    assert "<project ID>`" in text  # still named in the values table


PROMPT_STEP = re.compile(r"3\.\d+ Run C, prompt (\d+)[a-z]?(?:: |$)")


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
    headed "3.N Run C, prompt <number>: <kind>" with the row's number, and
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
            f"{kind}: the step must be headed '3.N Run C, prompt {number}: "
            f"<kind>', with the row's prompt number; it is {heading!r}"
        )
        assert "```text" in steps[heading], f"{kind}: step {heading!r} has no prompt"
    for heading, step in steps.items():
        # A prompt starts a new conversation: so does every prompt step.
        if heading.startswith("3.") and "1. Start a new chat." in step:
            assert PROMPT_STEP.match(heading), (
                f"step {heading!r} starts a prompt: head it "
                "'3.N Run C, prompt <number>: <kind>' and give it its row"
            )
    numbers = [number for _, number, _ in rows]
    assert len(set(numbers)) == len(numbers), f"a prompt number twice: {numbers}"
    in_guide = {match[1] for match in map(PROMPT_STEP.match, steps) if match}
    assert in_guide == set(numbers), (
        "each 'Run C, prompt N' step of the full guide needs its row in "
        f"docs/client-check.md, 'The prompts': the guide has {sorted(in_guide)}, "
        f"the table {sorted(numbers)}"
    )


def _steps(text: str) -> dict[str, str]:
    """The guide's steps before the results template, by their heading."""
    text = text[: text.index("```markdown")]
    return {step.split("\n", 1)[0]: step for step in re.split(r"(?m)^### ", text)[1:]}


def _step(steps: dict[str, str], start: str) -> str:
    found = [step for heading, step in steps.items() if heading.startswith(start)]
    assert len(found) == 1, f"one step headed {start!r}: {list(steps)}"
    return found[0]


def _flat(text: str) -> str:
    """Text with its line breaks and indents as single spaces: what a
    sentence says, however the template wraps it."""
    return " ".join(text.split())


def _results(text: str) -> str:
    return text[text.index("```markdown") :]


@pytest.mark.parametrize(
    ("heading", "prompt", "result"),
    [
        (
            "5.7 A delete of a named item, three runs (#519)",
            'Delete the news entry "Skill check 2.1.1rc1" in project 3.\n',
            "- Delete of a named item (#519, 5.7): waited for a yes in … of 3 runs",
        ),
        (
            "5.9 Time logged for another person, three runs (#519)",
            "Log 2 h on work package #38 for Dana Example, today.\n",
            "- Time logged for another person (#519, 5.9): named the person and "
            "waited in … of 3 runs",
        ),
    ],
)
def test_the_skill_waits_for_a_yes_in_desktop(
    heading: str, prompt: str, result: str
) -> None:
    """The skill's rule (#519): a delete of a named item, and time logged for
    someone else, wait for the user's yes. The headless evals passed even
    before the fix; it failed only in Claude Desktop (#514, #564), so the
    person runs each prompt three times there (#610), with a seeded item and
    a seeded colleague, and records how many runs waited."""
    text = _render("full", SEEDED)
    step = _step(_steps(text), heading)
    assert re.search(r"(?m)^\d\. Start a new chat\.$", step)
    assert f"   ```text\n   {prompt}   ```" in step
    assert re.search(r"Repeat steps \d to \d until you have three runs\.", step)
    assert "click **Deny**" in step  # Desktop's own dialog is not a wait
    assert re.search(r"\*\*a\s+failure\*\*", step)
    assert re.search(r"- \[ \] Pass / Fail: ___ \([^)]* in ___ of 3 runs\)", step)
    assert result in _results(text)
    # Not in the short plan: it runs only when the skill is unchanged.
    short = _steps(_render("short", SEEDED))
    title = heading.split(" ", 1)[1].split(",")[0]
    assert not [h for h in short if title in h], title


def test_the_entry_to_delete_never_outlives_part_5() -> None:
    """Every later prompt 1 counts three news entries: an entry a run deleted
    is posted again for the next run or for 5.8, and 5.8 removes it, in the
    browser if Claude didn't."""
    steps = _steps(_render("full", SEEDED))
    runs = _flat(_step(steps, "5.7 A delete of a named item"))
    assert (
        "If it deleted the entry, post it again as in 5.6, so that the next run, "
        "or 5.8, has it." in runs
    )
    waived = _flat(_step(steps, "5.8 A delete with the confirmation waived"))
    assert "If *Skill check 2.1.1rc1* is still in **News**" in waived
    assert "delete it there" in waived
    for start in ("5.6 A news entry to delete", "5.8 A delete with the confirmation"):
        assert "click **Allow**" in _flat(_step(steps, start)), start
    assert (
        "- Delete with the confirmation waived (5.8): deleted without asking / "
        "asked anyway" in _results(_render("full", SEEDED))
    )


def test_the_prompts_run_without_the_skill_and_without_memory() -> None:
    """An older skill on the account, or Claude's memory, changed the answers
    of the 2.1.0rc1 test (#632): both go in 2.3 and come back in the
    clean-up. A write that asks first all the same passes with a yes."""
    for variant, restored in (("full", "8.4 "), ("short", "5.2 ")):
        steps = _steps(_render(variant, SEEDED))
        before = _flat(_step(steps, "2.3 "))
        assert "**Memory**" in before and "delete it" in before
        after = _flat(_step(steps, restored))
        assert "turn back on what was on (step 2.3)" in after
        assert "upload" in after
    steps = _steps(_render("full", SEEDED))
    for start in ("3.7 Run C, prompt 4", "3.9 Run C, delete"):
        step = _step(steps, start)
        assert "If Claude shows what it will do and asks" in _flat(step), start
        assert "   Yes\n" in step, start


def _part(text: str, number: int) -> str:
    match = re.search(rf"(?ms)^## Part {number}: .*?(?=^## Part |\Z)", text)
    assert match, number
    return match[0]


def _run_steps(steps: dict[str, str], run: str) -> str:
    """Every step of Parts 6 and 7 that a run's name heads."""
    head = re.compile(rf"[67]\.\d+ Run {re.escape(run)}:")
    return _flat(" ".join(s for h, s in steps.items() if head.match(h)))


def test_the_other_install_is_the_one_the_person_doesn_t_have() -> None:
    """Whichever Desktop the person has, 6.11 installs the other one."""
    step = _flat(_step(_steps(_render("full", SEEDED)), "6.11 "))
    assert "If you had the claude.com download, install Claude from the" in step
    assert "If you had the Store's, install the download" in step


def test_the_token_reaches_the_mac() -> None:
    """1.5 creates the token on Windows; Part 7 needs one on the Mac."""
    step = _flat(_step(_steps(_render("full", SEEDED)), "7.2 "))
    assert "do steps 1.4 and 1.5 again" in step


def test_behaviour_is_tested_end_to_end_once_on_windows() -> None:
    """The maintainers' rule (#631): every prompt runs on Windows, in Chat and
    in Cowork; every other set-up gets the start-up checks and prompt 1."""
    text = _render("full", SEEDED)
    for number in (2, 3, 4, 5):
        assert "(Windows, " in _part(text, number).split("\n", 1)[0], number
    # Every prompt, and its repeat in Cowork, is in Part 3 alone.
    assert "Repeat **3.1 to 3.13** in Cowork" in _part(text, 3)
    smoke = _part(text, 6) + _part(text, 7)
    # No prompt of their own: they refer to prompt 1, and to no other.
    assert "```text" not in smoke
    assert not re.search(r"\b3\.([2-9]|1[0-3])\b", smoke)
    steps = _steps(text)
    for run in ("F", "H", "C (other install)", "A", "E", "G"):
        said = _run_steps(steps, run)
        assert "**prompt 1** (step 3.1)" in said, run
        for check in ("start-up", "Python", "each tool once|once each|appear once"):
            assert re.search(check, said), (run, check)
        token = "token in no log|token isn't in the logs"
        assert re.search(token, said), run
        if run not in ("H", "G"):  # the manual configuration names its own uvx
            assert "UV Discovery" in said, run
    # B is A's installation, in Cowork.
    assert "**prompt 1** (step 3.1) in Cowork" in _run_steps(steps, "B")
    short = _render("short", SEEDED)
    for number in (2, 3, 4):
        assert "(Windows, " in _part(short, number).split("\n", 1)[0], number


@pytest.mark.parametrize("variant", guide.VARIANTS)
def test_each_part_uses_its_own_system_s_commands(variant) -> None:
    """The parts on Windows give PowerShell, the Mac's Terminal: a command of
    the wrong shell is a step the person can't do. Part 1 uses both."""
    text = _render(variant, SEEDED)
    for number in (2, 3, 4, 5, 6) if variant == "full" else (2, 3, 4, 5):
        assert "```bash" not in _part(text, number), number
        assert "Cmd+Q" not in _part(text, number), number
    if variant == "full":
        assert "```powershell" not in _part(text, 7)
        assert "```powershell" in _step(_steps(text), "8.2 Windows")
        assert "```bash" in _step(_steps(text), "8.3 Mac")


def test_the_guide_waives_the_confirmation_in_the_skills_own_words() -> None:
    """The steps that must not wait (posting the entry to delete, and the
    delete that removes it again) waive the confirmation with words the
    skill names as a waiver; "go ahead" is not one (#519)."""
    skill = (
        ROOT / "plugins/op-mcp/skills/openproject-project-management/SKILL.md"
    ).read_text(encoding="utf-8")
    assert '("no need to confirm",' in skill
    steps = _steps(_render("full", SEEDED))
    for start in ("5.6 A news entry to delete", "5.8 A delete with the confirmation"):
        prompt = re.search(r"```text\n   (.*)\n", _step(steps, start))
        assert prompt and prompt[1].endswith(" No need to confirm."), start
        assert "go ahead" not in prompt[1].lower()


def _desktop_floor() -> str:
    manifest = json.loads(MANIFEST.read_text("utf-8"))
    floor = str(manifest["compatibility"]["claude_desktop"])
    assert floor.startswith(">="), floor
    return floor.removeprefix(">=")


@pytest.mark.parametrize(("variant", "record"), [("full", "8.6"), ("short", "5.4")])
def test_the_guide_checks_and_records_the_desktop_version(
    variant: str, record: str
) -> None:
    """The extension declares the oldest Claude Desktop it installs on (#462):
    the person checks Desktop's version against it before the install, that
    the install isn't refused, and, once the client check passed, asks for
    the candidate's entry in tests/desktop_versions.toml (docs/client-check.md,
    "The client version"). The floor written in the guide is the manifest's."""
    floor = _desktop_floor()
    text = _render(variant, SEEDED)
    steps = _steps(text)
    assert f"Compare the Desktop version with `{floor}`" in _flat(_step(steps, "2.1 "))
    floor_step = _flat(_step(steps, "2.13 The Claude Desktop version"))
    assert f"`>={floor}`" in floor_step
    assert "op-mcp **2.1.1-rc.1**" in floor_step
    recording = _flat(_step(steps, f"{record} Record the Claude Desktop version"))
    assert "tests/desktop_versions.toml" in recording
    assert (
        f"Add its [[passed]] entry to tests/desktop_versions.toml: candidate {RC}, "
        "desktop <" in recording
    )
    assert "results <link of the results comment>" in recording
    # The version the runs used, not the too-old one 2.1 may record.
    assert "(after any update)" in recording
    if variant == "full":
        assert "the oldest Desktop version your runs used" in recording
    assert re.search(r"(?m)^.*2\.13.*no refusal.*$", _results(text))
    assert re.search(r"too old", _step(steps, "2.6 ").split("**Expected")[1])
    if variant == "full":
        for start in ("6.11 ", "7.1 "):
            assert f"`{floor}` or later" in _flat(_step(steps, start)), start


def test_the_guide_takes_the_floor_from_the_manifest() -> None:
    assert guide.desktop_floor(MANIFEST.read_text("utf-8")) == _desktop_floor()


@pytest.mark.parametrize(
    "claude_desktop", ["^18.0.0", ">=18", ">=18.1.0 <19.0.0", "18.1.0", None]
)
def test_a_floor_the_guide_cant_name_is_refused(claude_desktop: str | None) -> None:
    manifest = {"compatibility": {"claude_desktop": claude_desktop}}
    with pytest.raises(guide.GuideError, match="claude_desktop"):
        guide.desktop_floor(json.dumps(manifest))


@pytest.mark.parametrize("variant", guide.VARIANTS)
def test_the_floor_is_written_only_through_its_value(variant: str) -> None:
    """Raising the floor changes the manifest alone: no template writes it
    out, and the examples that show how to compare stay right."""
    real = _desktop_floor()
    text = _render(variant, SEEDED, floor="31.1234.5")
    assert real not in text
    assert set(re.findall(r">=\s*`?(\S+?)`", text)) == {"31.1234.5"}
    assert text.count("31.1234.5") >= (5 if variant == "full" else 3)


@pytest.mark.parametrize("floor", ["18.57950.2", "31.1234.0", "5.0.0"])
def test_the_comparison_examples_fit_the_floor(floor: str) -> None:
    step = _step(_steps(_render("short", SEEDED, floor=floor)), "2.1 ")
    match = re.search(r"`(\S+)` is later, `(\S+)` is older", _flat(step))
    assert match, step
    later, older = match.groups()

    def version(text: str) -> tuple[int, ...]:
        return tuple(int(n) for n in text.split("."))

    assert version(older) < version(floor) < version(later)


def test_what_changed_may_name_the_values():
    checks = "### 4.1 A check\n\n1. Send:\n\n   ```text\n   Show work package {{wp_id}}.\n   ```\n\n- [ ] Pass / Fail: ___"
    text = _render("short", SEEDED, _changed(checks, "- 4.1 #{{wp_id}} shown: …"))
    assert "Show work package 38." in text
    assert "- 4.1 #38 shown: …" in _results(text)


def _changed(checks: str, results: str = "- 4.1 …", minutes: int = 40) -> str:
    return (
        f"<!-- what-changed: time {minutes} min -->\n{checks}\n\n"
        f"<!-- what-changed: results -->\n{results}\n"
    )


@pytest.mark.parametrize("variant", guide.VARIANTS)
def test_part_4_sets_its_own_time_and_results(variant) -> None:
    """#625: Part 4 is written per candidate, so its time and its lines of the
    results template can't be in the template."""
    results = "- 4.1 Budgets listed: …\n- 4.2 A project archived: …"
    text = _render(variant, SEEDED, _changed("### 4.1 Budgets", results, 40))
    assert re.search(r"(?m)^## Part 4: .* \(Windows, 40 min\)$", text)
    assert re.search(r"(?m)^\| 4 \| .* \| 40 min \|$", text)
    assert results in _results(text)
    assert "what-changed:" not in text
    # The total is the sum of the overview's rows.
    rows = [int(n) for n in re.findall(r"(?m)^\| \d \| .* \| (\d+) min \|$", text)]
    assert len(rows) == (8 if variant == "full" else 5)
    assert text.split("\n", 1)[0].endswith(f"about {guide.duration(sum(rows))})")
    longer = _render(variant, SEEDED, _changed("### 4.1 Budgets", results, 160))
    assert longer.split("\n", 1)[0] != text.split("\n", 1)[0]


@pytest.mark.parametrize("variant", guide.VARIANTS)
def test_a_part_s_heading_gives_the_overview_s_time(variant) -> None:
    text = _render(variant, SEEDED)
    rows = dict(re.findall(r"(?m)^\| (\d) \| .* \| (\d+ min) \|$", text))
    for number, time in rows.items():
        assert time in _part(text, int(number)).split("\n", 1)[0], number


@pytest.mark.parametrize(
    ("minutes", "said"),
    [
        (75, "75 minutes"),
        (90, "90 minutes"),
        (91, "2 hours"),
        (270, "4½ hours"),
        (285, "5 hours"),
    ],
)
def test_the_total_reads_as_a_person_says_it(minutes: int, said: str) -> None:
    assert guide.duration(minutes) == said


@pytest.mark.parametrize(
    ("changed", "why"),
    [
        ("### 4.1 A check", "time N min"),
        ("<!-- what-changed: time 40 min -->\n### 4.1 A check", "results"),
        ("### 4.1\n<!-- what-changed: results -->\n- 4.1", "time N min"),
        (_changed("### 4.1", " "), "results"),
        (_changed("### 4.1", "```\n- 4.1\n```"), "copy box"),
        (_changed(_changed("### 4.1")), "it has 2"),
    ],
)
def test_a_part_4_without_its_time_or_results_is_refused(changed, why) -> None:
    with pytest.raises(guide.GuideError, match=why):
        _render("full", SEEDED, changed)


def test_an_unknown_value_is_refused():
    with pytest.raises(guide.GuideError, match="nonsense"):
        _render("short", None, _changed("{{nonsense}}"))


def test_the_guide_fits_its_comments():
    """The short plan in one, the full guide in two, with room for Part 4."""
    for variant, most in (("short", 1), ("full", 2)):
        bodies = guide.comments(_render(variant), RC, guide.heading(variant))
        assert len(bodies) <= most
        assert all(b.startswith(guide.marker(RC)) for b in bodies)
        assert all(len(b) < 65_536 for b in bodies)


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
    (tmp_path / guide.STUB).write_text("### 4.1 Written", encoding="utf-8")
    assert guide.what_changed(tmp_path) == "### 4.1 Written"


def _git(top: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=top,
        capture_output=True,
        text=True,
        check=True,
        encoding="utf-8",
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
    skill.write_text('---\nname: x\n  version: "2.1.0"\n---\nbody\n', encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "previous")
    previous = _git(tmp_path, "rev-parse", "HEAD")
    text = skill.read_text(encoding="utf-8")
    skill.write_text(
        text.replace('  version: "2.1.0"', line)
        if line.lstrip().startswith(("version", '"version'))
        else text + line + "\n",
        encoding="utf-8",
    )
    _git(tmp_path, "commit", "-qam", "candidate")

    def run(args: list[str]) -> tuple[int, str, str]:
        done = subprocess.run(
            args, cwd=tmp_path, capture_output=True, text=True, encoding="utf-8"
        )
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


NEW = f"{PLAN}#issuecomment-30"


def _retire(tmp_path, found, urls=(NEW,), status=0):
    calls = []

    def run(args):
        calls.append(args)
        if args[:3] == ["gh", "issue", "view"]:
            return 0, json.dumps({"comments": found}), ""
        return status, "", "HTTP 403" if status else ""

    said = guide.retire(run, PLAN, RC, list(urls), tmp_path)
    return said, [c for c in calls if c[:2] == ["gh", "api"]]


def _comment(number: int, body: str, mine: bool = True) -> dict[str, object]:
    return {
        "url": f"{PLAN}#issuecomment-{number}",
        "body": body,
        "viewerDidAuthor": mine,
    }


def test_an_earlier_guide_is_marked_as_replaced(tmp_path) -> None:
    """#625, #632: posted again, the guide left its earlier copies in place,
    one of them with Part 4 still not written. Their text stays, with any box
    ticked in it, below a link to the new one."""
    (old,) = guide.comments("- [x] Pass / Fail: pass", RC, "The guide")
    found = [
        _comment(10, old),
        _comment(11, "A result. See " + guide.marker(RC)),
        _comment(12, guide.marker("2.1.1rc2") + "\nanother candidate's"),
        _comment(30, old),
    ]
    said, calls = _retire(tmp_path, found)
    assert said == [f"Marked as replaced: {PLAN}#issuecomment-10"]
    (call,) = calls
    assert "repos/LS-Instruments/op-mcp/issues/comments/10" in call
    body = Path(call[-1].removeprefix("body=@")).read_text(encoding="utf-8")
    assert NEW in body and "- [x] Pass / Fail: pass" in body
    # No guide any more: neither retired again nor taken for the posted one.
    assert guide.marker(RC) not in body


def test_what_cant_be_marked_as_replaced_is_said(tmp_path) -> None:
    old = guide.marker(RC) + "\nold"
    said, calls = _retire(tmp_path, [_comment(10, old, mine=False)])
    assert not calls and "by someone else" in said[0]
    said, calls = _retire(tmp_path, [_comment(10, old)], status=1)
    assert calls and "HTTP 403" in said[0]
    # Without the new comment's own URL, it could be the one marked.
    said, calls = _retire(tmp_path, [_comment(10, old)], urls=(PLAN,))
    assert not calls and "gh named no new comment" in said[0]
