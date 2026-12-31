"""tests/docs_only.py: a pull request that changes only docs and the site runs
only the tests that read them (#542)."""

from pathlib import Path

import pytest
import yaml
from docs_only import DOCS_ONLY_PATTERNS, names_docs, reads_docs

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
CI = yaml.safe_load(
    (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
)


@pytest.mark.parametrize(
    "module",
    [
        "test_build_site.py",  # the site
        "test_docs_links.py",  # every link in the docs
        "test_tool_docs.py",  # docs/tools.md against the code
        "test_compat_docs.py",  # docs/compatibility.md against the code
        "test_skill.py",  # the skill's text
        "test_adr.py",  # the decision records
        "test_horizon_check.py",  # reads the records through scripts/horizon_check.py
        "test_parity.py",  # reads the skill through tests/parity.py
        "test_tool_contract.py",  # imports tool_docs, which writes docs/tools.md
        "test_docs_tool_count.py",  # the hand-written tool counts
    ],
)
def test_the_tests_that_read_docs_are_in_the_group(module):
    assert reads_docs(TESTS / module)


@pytest.mark.parametrize(
    "module", ["test_settings.py", "test_hang_guard.py", "test_tool_errors.py"]
)
def test_tests_that_read_no_docs_are_not(module):
    path = TESTS / module
    if not path.exists():
        pytest.skip(f"{module} is gone; pick another")
    assert not reads_docs(path)


@pytest.mark.parametrize(
    "source",
    [
        'ROOT / "docs" / "tools.md"',
        'ROOT / "landing"',
        'Path("docs/versioning.md")',
        '"README.md"',
        'f"{ROOT}/CONTRIBUTING.md#releasing"',
        '"landing/style.css"',
    ],
)
def test_a_string_in_code_that_names_docs_counts(source):
    assert names_docs(f"x = {source}\n")


def test_a_docstring_or_a_comment_doesnt():
    source = '''"""See docs/versioning.md."""

def f():
    """The README.md says so."""
    return 1  # docs/tools.md
'''
    assert not names_docs(source)


def test_ci_runs_the_docs_tests_alone_only_on_a_docs_only_pull_request():
    gate = CI["jobs"]["unit-changes"]
    assert gate["uses"] == CI["jobs"]["bundle-changes"]["uses"]
    assert gate["with"]["outside"] is True
    assert tuple(gate["with"]["patterns"].split()) == DOCS_ONLY_PATTERNS
    windows = ROOT / ".github" / "workflows" / "windows-tests.yml"  # the same gate
    jobs = yaml.safe_load(windows.read_text(encoding="utf-8"))["jobs"]
    assert jobs["changes"]["with"] == gate["with"]
    assert "outputs.run != 'false'" in jobs["test"]["if"]
    test = CI["jobs"]["test"]
    assert test["name"] == "Unit tests (current era)"
    assert test["needs"] == "unit-changes"
    assert test["if"] == "always()"
    steps = {step.get("name"): step for step in test["steps"]}
    docs = steps["Run the docs and site tests only"]
    assert docs["if"] == "needs.unit-changes.outputs.run == 'false'"
    assert "--docs-only" in docs["run"]
    # Anything but an explicit "false" (a failed gate too) runs everything.
    # The parity check runs alone first (#584), and the rest after it, even
    # when it failed.
    parity = steps["Run the parity check alone"]
    assert parity["if"] == "needs.unit-changes.outputs.run != 'false'"
    full = steps["Run tests with coverage"]
    assert full["if"] == (
        "${{ !cancelled() && needs.unit-changes.outputs.run != 'false' }}"
    )
    assert (
        "steps.coverage.outcome != 'skipped'" in steps["Upload coverage report"]["if"]
    )
    # The legacy era's job (#543) is skipped on the same explicit "false".
    legacy = CI["jobs"]["test-legacy"]
    assert legacy["needs"] == "unit-changes"
    assert legacy["if"] == "always() && needs.unit-changes.outputs.run != 'false'"
