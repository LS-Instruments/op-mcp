"""The Markdown of what OpenProject rescheduled after a write
(results/rescheduling.py), which the text of the relation writes and the
work-package writes ends with.

Byte for byte the section ``services.rescheduling.report`` wrote for those
writes before they returned result models (#277 areas 8 and 9): the
byte-identity tests compare the two (ADR 0002, part 6) until the areas'
parity text pull requests change the wording. The limits it names are the
service's, ``MAX_WORK_PACKAGES`` and ``MAX_ROUNDS``.
"""

from datetime import date

from openproject_mcp.presentation.base import render
from openproject_mcp.presentation.common import one_line
from openproject_mcp.results.rescheduling import (
    RescheduledWorkPackage,
    Rescheduling,
    ScheduleChange,
)

INCOMPLETE = (
    "The check stopped at its limit of 50 work packages or 10 "
    "steps along the dependencies, so work packages further along may have "
    "changed too: check them with get_work_package."
)
# How the text names each field of a schedule change: OpenProject's names.
LABELS = {"start_date": "startDate", "due_date": "dueDate", "date": "date"}


def _value(value: date | bool | None) -> str:
    return "none" if value is None else str(value)


def _mode(manual: date | bool | None) -> str:
    if manual is None:
        return "unknown"
    return "manual" if manual else "automatic"


def _change(change: ScheduleChange) -> str:
    """One change, e.g. "startDate 2027-01-11 → 2027-02-08" or "scheduling
    manual → automatic"."""
    if change.field == "schedule_manually":
        return f"scheduling {_mode(change.before)} → {_mode(change.after)}"
    label = LABELS.get(change.field, change.field)
    return f"{label} {_value(change.before)} → {_value(change.after)}"


def _work_package(moved: RescheduledWorkPackage) -> str:
    # The subject on one line, so a line break in it can't start a line
    # that reads as another work package (#423).
    subject = one_line(moved.work_package.name or "")
    changes = ", ".join(_change(change) for change in moved.changes)
    return f"  - #{moved.work_package.id} {subject}: {changes}\n"


@render.register
def _(result: Rescheduling) -> str:
    if result.error is not None:
        return (
            "\n⚠️ Could not check whether OpenProject changed the schedule of "
            f"other work packages ({result.error}).\n"
        )
    note = "" if result.complete else f"  {INCOMPLETE}\n"
    if not result.work_packages:
        checked = result.checked or 0
        if checked == 0:
            return (
                "\nNo other work package's schedule changed: none depend on "
                "it through follows/precedes relations or the hierarchy.\n"
            )
        noun = "work package" if checked == 1 else "work packages"
        text = (
            "\nNo other work package's schedule changed "
            f"({checked} related {noun} checked).\n"
        )
        return text + note
    count = len(result.work_packages)
    noun = "work package" if count == 1 else "work packages"
    text = f"\n🔁 OpenProject also changed the schedule of {count} {noun}:\n"
    text += "".join(_work_package(moved) for moved in result.work_packages)
    return text + note


def rescheduled(result: Rescheduling | None) -> str:
    """What a write's text ends with: "" when op-mcp didn't check."""
    return "" if result is None else render(result)
