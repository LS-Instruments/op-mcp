"""Gated live check: list_work_packages' % complete filters and unset progress (#192).

Skipped by default. CI runs it on every supported major:

    OPENPROJECT_DOCKER=1 uv run pytest tests/test_integration_percentage_done.py -v

It creates three open work packages: one whose progress nobody set, one set to
0% and one set to 50%, then checks which of them each percentage_done range
returns. OpenProject's percentageDone filter (>=, <=) leaves out work packages
whose progress is null, even for 0-100, so the answer must say so. Whether
"not set" is null depends on the version (15+ keeps it null until someone sets
it; 14.x may store 0), so the expectations follow what the server reports for
the untouched work package rather than its version. Cleans up what it creates.
"""

import re
import secrets

import pytest

from openproject_mcp.server import get_client
from openproject_mcp.tools.work_packages import (
    create_work_package,
    delete_work_package,
    list_work_packages,
    update_work_package,
)

pytestmark = pytest.mark.integration

UNSET_NOTE = "Work packages whose progress is not set are not included"


def _wp_id(text: str) -> int:
    match = re.search(r"#(\d+)", text)
    assert match, f"could not parse work package id from: {text!r}"
    return int(match.group(1))


def _listed(text: str, marker: str) -> set:
    """Which of our work packages ("<marker> <label>") a listing shows."""
    return set(re.findall(rf"{marker} ([a-z0-9-]+)", text))


async def test_percentage_filters_and_unset_progress(openproject_target):
    marker = f"pct-filter-{secrets.token_hex(3)}"
    pid, tid = openproject_target.project_id, openproject_target.type_id
    created = []

    async def listed(**filters) -> tuple[set, str]:
        text = await list_work_packages.fn(project_id=pid, page_size=100, **filters)
        return _listed(text, marker), text

    try:
        for label, pct in (("unset", None), ("zero", 0), ("half", 50)):
            text = await create_work_package.fn(
                project_id=pid, subject=f"{marker} {label}", type_id=tid
            )
            assert "created successfully" in text.lower(), text
            created.append(_wp_id(text))
            if pct is not None:
                text = await update_work_package.fn(
                    work_package_id=created[-1], percentage_done=pct
                )
                assert "updated successfully" in text.lower(), text

        stored = {
            label: (await get_client().get_work_package(wp_id)).get("percentageDone")
            for label, wp_id in zip(("unset", "zero", "half"), created, strict=True)
        }
        assert stored["zero"] == 0 and stored["half"] == 50, stored
        # 15+ keeps untouched progress null; 14.x may store 0 (then it is 0%).
        assert stored["unset"] in (None, 0), stored
        at_zero = {"zero"} | ({"unset"} if stored["unset"] == 0 else set())

        everything, text = await listed()
        assert everything == {"unset", "zero", "half"}, text
        assert UNSET_NOTE not in text

        for filters, expected in (
            ({"percentage_done_min": 0}, at_zero | {"half"}),
            ({"percentage_done_max": 100}, at_zero | {"half"}),
            # The range of the report in #192. Only ranges whose result does
            # not depend on both bounds being applied are checked here:
            # OpenProject keeps just the last of two percentageDone filters.
            (
                {"percentage_done_min": 0, "percentage_done_max": 100},
                at_zero | {"half"},
            ),
            ({"percentage_done_max": 0}, at_zero),
            ({"percentage_done_min": 1}, {"half"}),
        ):
            found, text = await listed(**filters)
            assert found == expected, (filters, stored, text)
            assert UNSET_NOTE in text, (filters, text)
    finally:
        for wp_id in created:
            await delete_work_package.fn(work_package_id=wp_id)
