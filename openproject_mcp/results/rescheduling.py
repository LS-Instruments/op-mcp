"""What OpenProject did to other work packages' schedules after a write
(services/rescheduling.py, #176).

Some writes make OpenProject move other work packages: a follows/precedes
relation created, deleted or given a new lag. The answer to the write shows
none of it, so op-mcp compares the schedules of the work packages the write
can affect before and after it, and the write's result publishes what it
found as ``rescheduled``. Shared by every write that reports it.
"""

from datetime import date

from pydantic import Field

from openproject_mcp.results.base import Ref, ResultModel


class ScheduleChange(ResultModel):
    """One value of a work package's schedule that OpenProject changed."""

    field: str = Field(
        description='What changed: "start_date", "due_date", "date" (a '
        'milestone\'s one date) or "schedule_manually" (true: scheduled '
        "manually, false: automatically). New values may be added."
    )
    before: date | bool | None = Field(
        description="Its value before the write: a date, or a boolean for "
        "schedule_manually; null for no date, or a scheduling mode OpenProject "
        "didn't send."
    )
    after: date | bool | None = Field(
        description="Its value after the write, in the same form as before."
    )


class RescheduledWorkPackage(ResultModel):
    """A work package whose schedule OpenProject changed on its own."""

    work_package: Ref = Field(
        description="The work package, named by its subject after the write."
    )
    changes: list[ScheduleChange] = Field(
        description="What OpenProject changed, in this order: start_date, "
        "due_date, date, schedule_manually."
    )


class Rescheduling(ResultModel):
    """The other work packages whose dates or scheduling mode OpenProject
    changed on its own after the write."""

    work_packages: list[RescheduledWorkPackage] = Field(
        description="The work packages OpenProject rescheduled; [] when it "
        "rescheduled none, or when op-mcp couldn't check (error)."
    )
    checked: int | None = Field(
        description="How many related work packages (successors along "
        "follows/precedes relations, ancestors and descendants, and theirs) "
        "op-mcp compared before and after the write; 0 when none depend on "
        "the one written; null when it couldn't check (error)."
    )
    complete: bool = Field(
        description="false when the check stopped at its limit of 50 work "
        "packages or 10 steps along the dependencies, so work packages further "
        "along may have changed too (check them with get_work_package), or "
        "when op-mcp couldn't check (error)."
    )
    error: str | None = Field(
        description="Why op-mcp couldn't check whether OpenProject changed "
        "other work packages' schedules: then nothing is listed, and their "
        "dates are to be read with get_work_package. null when it checked."
    )
