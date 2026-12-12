"""The Markdown of what OpenProject rescheduled after a write
(results/rescheduling.py), which the text of the relation writes and the
work-package writes ends with (ADR 0006).

It carries every fact the result publishes: how many work packages were
checked, also next to the ones that moved; that the check stopped at its
limit, or that nothing was checked when it failed, with where to look
instead (``unchecked``, worded for each kind of write); each change by its
published field name (start_date, due_date, date, schedule_manually), the
scheduling mode as true or false. Each moved work package's subject is
printed as a list prints a name (``list_value``): the report is a bullet
list, so it is on one line, and a line break in a subject can't start a line
that reads as another work package (#423), and it is quoted when it could
read as list syntax (#463).

The limits it names are the service's, ``MAX_WORK_PACKAGES`` and
``MAX_ROUNDS``.
"""

from datetime import date

from openproject_mcp.presentation.common import list_value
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


def _value(value: date | bool | None) -> str:
    return "none" if value is None else str(value)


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


def _moved(moved: RescheduledWorkPackage) -> str:
    # The subject on one line: the report is a bullet list (#423), whose
    # items' whitespace is layout (#419); no subject, or one of whitespace
    # only, leaves the ID alone.
    subject = list_value(moved.work_package.name or "")
    subject = f" {subject}" if subject else ""
    changes = ", ".join(_published_change(change) for change in moved.changes)
    return f"  - #{moved.work_package.id}{subject}: {changes}\n"


def _checked(checked: int) -> str:
    noun = "work package" if checked == 1 else "work packages"
    return f"{checked} related {noun} checked"


def rescheduled(result: Rescheduling | None, *, unchecked: str = UNCHECKED) -> str:
    """What a write's text ends with: every fact ``result`` publishes, a
    failed check followed by ``unchecked``; "" when op-mcp didn't check."""
    if result is None:
        return ""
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
        text += "".join(_moved(moved) for moved in result.work_packages)
        note = INCOMPLETE
    return text if result.complete else text + f"  {note}\n"
