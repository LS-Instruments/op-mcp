"""The Markdown of what OpenProject rescheduled after a write
(results/rescheduling.py), which the text of the relation writes and the
work-package writes ends with.

Two texts of the same result:

- by default, byte for byte the section ``services.rescheduling.report``
  wrote for the writes before they returned result models (#277 areas 8 and
  9): no write prints it any more, and the closing pull request of #277
  removes it with the report;
- ``in_full``, the text of the relation tools and the work-package writes
  since their parity text pull requests (#277 areas 9 and 8; ADR 0006),
  which carries every fact the result publishes: how many work packages
  were checked, also next to the ones that moved; that the check stopped at
  its limit, or that nothing was checked when it failed, with where to look
  instead (``unchecked``, worded for each kind of write); each change by
  its published field name (start_date, due_date, date, schedule_manually),
  the scheduling mode as true or false. Each moved work package's subject
  is on one line (``one_line``), as in the default text: the report is a
  bullet list (#423), so a line break in a subject can't start a line that
  reads as another work package.

The limits it names are the service's, ``MAX_WORK_PACKAGES`` and
``MAX_ROUNDS``.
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


# --- in full: the relation tools and the work-package writes (#277 areas 9, 8)

# What a failed check adds: it checked nothing (complete is false), and
# where to read the schedule instead. The relation tools' wording is the
# default; the work-package writes pass their own (presentation/
# work_packages.py).
UNCHECKED = (
    "Nothing was checked: read the dates of the relation's successor and of "
    "the work packages after it with get_work_package."
)


def _published_value(field: str, value: date | bool | None) -> str:
    """A change's value: a date as OpenProject writes it, "none" for no
    date; the scheduling mode as true or false, "unknown" for one
    OpenProject didn't send."""
    if field == "schedule_manually":
        if value is None:
            return "unknown"
        return "true" if value else "false"
    return _value(value)


def _published_change(change: ScheduleChange) -> str:
    """One change by its published field name, e.g. "start_date 2027-01-11
    → 2027-02-08" or "schedule_manually true → false"."""
    before = _published_value(change.field, change.before)
    after = _published_value(change.field, change.after)
    return f"{change.field} {before} → {after}"


def _moved_in_full(moved: RescheduledWorkPackage) -> str:
    # The subject on one line, as _work_package prints it: the report is a
    # bullet list (#423), whose items' whitespace is layout (#419); no
    # subject, or one of whitespace only, leaves the ID alone.
    subject = one_line(moved.work_package.name or "")
    subject = f" {subject}" if subject else ""
    changes = ", ".join(_published_change(change) for change in moved.changes)
    return f"  - #{moved.work_package.id}{subject}: {changes}\n"


def _checked(checked: int) -> str:
    noun = "work package" if checked == 1 else "work packages"
    return f"{checked} related {noun} checked"


def _in_full(result: Rescheduling, unchecked: str) -> str:
    """``result`` with every fact it publishes (``rescheduled``'s
    ``in_full``); ``unchecked`` is what a failed check adds."""
    if result.error is not None:
        text = (
            "\n⚠️ Could not check whether OpenProject changed the schedule of "
            f"other work packages ({result.error}).\n"
        )
        note = unchecked
    elif not result.work_packages:
        checked = result.checked or 0
        if checked == 0:
            text = (
                "\nNo other work package's schedule changed: none depend on "
                "it through follows/precedes relations or the hierarchy.\n"
            )
        else:
            text = (
                f"\nNo other work package's schedule changed ({_checked(checked)}).\n"
            )
        note = INCOMPLETE
    else:
        count = len(result.work_packages)
        noun = "work package" if count == 1 else "work packages"
        of = f" (of {_checked(result.checked or 0)})" if result.checked else ""
        text = f"\n🔁 OpenProject also changed the schedule of {count} {noun}{of}:\n"
        text += "".join(_moved_in_full(moved) for moved in result.work_packages)
        note = INCOMPLETE
    return text if result.complete else text + f"  {note}\n"


def rescheduled(
    result: Rescheduling | None, *, in_full: bool = False, unchecked: str = UNCHECKED
) -> str:
    """What a write's text ends with: "" when op-mcp didn't check. With
    ``in_full``, every fact the result publishes (the relation tools, #277
    area 9, and the work-package writes, #277 area 8), a failed check
    followed by ``unchecked``; without it, the text
    ``services.rescheduling.report`` writes, which no write prints any
    more."""
    if result is None:
        return ""
    return _in_full(result, unchecked) if in_full else render(result)
