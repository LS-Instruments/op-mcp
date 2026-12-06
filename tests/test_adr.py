"""The architecture decision records are well formed and indexed (#268).

CONTRIBUTING.md, "Architecture decisions": each record in docs/adr/ is
numbered in order, names its status, its issue and when it is revisited, and
is listed in docs/adr/README.md with the same title and status. An accepted
or rejected record carries the maintainers' decision, and an accepted one links
the issue that revisits it. Only an accepted record's Status line (kept if it
is later superseded) may say "Amended by ADR NNNN", naming other records that
exist.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ADR_DIR = ROOT / "docs" / "adr"
INDEX = ADR_DIR / "README.md"
TEMPLATE = ADR_DIR / "template.md"
RECORDS = sorted(ADR_DIR.glob("[0-9][0-9][0-9][0-9]-*.md"))

FILE_NAME = re.compile(r"^(\d{4})-[a-z0-9]+(?:-[a-z0-9]+)*\.md$")
TITLE = re.compile(r"^# ADR (\d{4}|NNNN): (.+)$", re.MULTILINE)
FIELD = re.compile(r"^- \*\*(Status|Issue|Revisit):\*\* (.+)$", re.MULTILINE)
STATUS = re.compile(
    r"^(Proposed|Accepted|Rejected|Superseded by ADR (\d{4}))(?:, \d{4}-\d{2}-\d{2})?\b"
)
AMENDED = re.compile(r"\bAmended by (.+)$")
ISSUE = re.compile(
    r"^\[#(\d+)\]\(https://github\.com/LS-Instruments/op-mcp/issues/(\d+)\)"
)
REVISIT_ISSUE = re.compile(
    r"\[#(\d+)\]\(https://github\.com/LS-Instruments/op-mcp/issues/\1\)"
)
# The template's Decision text, which an accepted record must have replaced.
PLACEHOLDER = "Empty while the status is Proposed"
DECISION = re.compile(r"^## (?:\d+\. )?Decisions?\s*$", re.MULTILINE)
INDEX_ROW = re.compile(
    r"^\| \[(\d{4})\]\(([^)]+)\) \| (.+?) \| (.+?) \|$", re.MULTILINE
)


def _rel(path: Path) -> str:
    return str(path.relative_to(ROOT))


def _header(path: Path) -> tuple[str, str, dict[str, str]]:
    text = path.read_text(encoding="utf-8")
    title = TITLE.search(text)
    assert title, f"{_rel(path)} should start with '# ADR NNNN: Title'"
    return title.group(1), title.group(2), dict(FIELD.findall(text))


def _status(fields: dict[str, str]) -> str:
    match = STATUS.match(fields.get("Status", ""))
    assert match, f"unknown status: {fields.get('Status')!r}"
    return match.group(1)


def test_there_are_records():
    assert RECORDS, "no docs/adr/NNNN-*.md"


def test_records_are_numbered_in_order():
    numbers = []
    for record in RECORDS:
        match = FILE_NAME.match(record.name)
        assert match, f"{_rel(record)}: name it NNNN-short-title.md"
        numbers.append(int(match.group(1)))
    assert numbers == list(range(1, len(numbers) + 1)), numbers


@pytest.mark.parametrize("record", RECORDS, ids=_rel)
def test_record_header(record):
    number, _, fields = _header(record)
    assert record.name.startswith(number + "-"), "title number != file number"
    assert set(fields) == {"Status", "Issue", "Revisit"}, fields

    status = _status(fields)
    superseded = re.match(r"Superseded by ADR (\d{4})", status)
    if superseded:
        target = superseded.group(1)
        assert list(ADR_DIR.glob(f"{target}-*.md")), f"no ADR {target}"

    amended = AMENDED.search(fields["Status"])
    if amended:
        assert status == "Accepted" or superseded, "only an accepted record is amended"
        targets = re.findall(r"\bADR (\d{4})\b", amended.group(1))
        assert targets, "'Amended by' names the amending records (ADR NNNN)"
        for target in targets:
            assert target != number, "a record doesn't amend itself"
            assert list(ADR_DIR.glob(f"{target}-*.md")), f"no ADR {target}"

    issue = ISSUE.match(fields["Issue"])
    assert issue and issue.group(1) == issue.group(2), fields["Issue"]
    if status in ("Proposed", "Accepted"):
        assert re.search(r"\b\d{4}-\d{2}\b", fields["Revisit"]), (
            "Revisit names a month (YYYY-MM)"
        )
    if status == "Accepted":
        assert REVISIT_ISSUE.search(fields["Revisit"]), (
            "an accepted record links its revisit issue"
        )

    if status != "Proposed":
        text = record.read_text(encoding="utf-8")
        decision = DECISION.search(text)
        assert decision, f"a {status} record has a Decision section"
        body = re.split(r"^## ", text[decision.end() :], maxsplit=1, flags=re.M)[0]
        assert body.strip(), "the Decision section is empty"
        assert PLACEHOLDER not in body, "the Decision section is the template's"


def test_index_lists_every_record_with_its_title_and_status():
    rows = {
        number: (link, title, status)
        for number, link, title, status in INDEX_ROW.findall(
            INDEX.read_text(encoding="utf-8")
        )
    }
    expected = {}
    for record in RECORDS:
        number, title, fields = _header(record)
        expected[number] = (record.name, title, _status(fields))
    assert rows == expected


def test_template_has_the_header_fields():
    _, _, fields = _header(TEMPLATE)
    assert set(fields) == {"Status", "Issue", "Revisit"}
    assert fields["Status"].startswith("Proposed")
    assert DECISION.search(TEMPLATE.read_text(encoding="utf-8"))
