"""The values get_work_package_allowed_values and the write answers print (#350).

Built on the responses recorded from OpenProject 15-18
(tests/contract/fixtures): a work package's version is a ``version`` link on
15-17.6. 17.7 adds a list of ``targetVersions`` next to it, and from 17.8 the
list replaces the link while the work_package_multiple_versions setting is
on, its default (the 17 and 18 recordings, 17.9.10 and 18.0.1). No recording
has a custom field set, so those are added to the recorded bodies in the
shapes seen on 17.9.8, the same in the 15-18 source: a multi-value field is a
list of links, a long-text one is formattable ({"format", "raw", "html"}), a
plain text one is a string. Network-free.
"""

import copy
import json
from pathlib import Path

import pytest

from openproject_mcp.mapping.work_packages import (
    created_work_package,
    custom_field_value,
    updated_changes,
)
from openproject_mcp.mapping.work_packages import work_package as mapped
from openproject_mcp.presentation import render
from openproject_mcp.results.base import Ref
from openproject_mcp.results.work_packages import FieldChange

FIXTURES = Path(__file__).resolve().parent / "contract" / "fixtures"
MAJORS = sorted((d.name for d in FIXTURES.iterdir() if d.is_dir()), key=int)

LONG_TEXT = "Calibration " * 20 + "steps."  # 246 characters on one line
MULTILINE = "First line\nsecond  line\n\n- a list item"


def _body(major, name):
    return json.loads((FIXTURES / major / f"{name}.json").read_text(encoding="utf-8"))[
        "body"
    ]


def _version_field(major):
    """The name this major's work packages give their version(s)."""
    form = _body(major, "work_package_form_with_version")
    return "version" if "version" in form["_embedded"]["schema"] else "targetVersions"


def _version_text(major):
    """The recorded version as the tools print it, "title (ID: n)"."""
    links = _body(major, "work_package_full")["_links"]
    link = links.get("version") or links["targetVersions"][0]
    return f"{link['title']} (ID: {link['href'].rsplit('/', 1)[-1]})"


def _without_version(work_package):
    """``work_package`` with no version set, as OpenProject sends it."""
    work_package = copy.deepcopy(work_package)
    links = work_package["_links"]
    if "version" in links:
        links["version"] = {"href": None}
    if "targetVersions" in links:
        links["targetVersions"] = []
    return work_package


# --- get_work_package_allowed_values -----------------------------------------


class _FormClient:
    """The recorded work package, its edit form and its assignees."""

    def __init__(self, major, current, form):
        self.major = major
        self.current = current
        self.form = form

    async def get_work_package(self, wp_id):
        return self.current

    async def get_work_package_form(self, wp_id, changes, current=None):
        assert current is self.current
        return self.form

    async def get_by_href(self, href):
        assert "/available_assignees" in href
        return _body(self.major, "allowed_assignees")


async def _allowed(tool_text, major, current, form=None, **kwargs):
    form = form or _body(major, "work_package_form_with_version")
    return await tool_text(
        "get_work_package_allowed_values",
        _FormClient(major, current, form),
        work_package_id=current["id"],
        **kwargs,
    )


@pytest.mark.parametrize("major", MAJORS)
async def test_allowed_values_print_the_current_version(tool_text, major):
    # The default fields include the version: on 17.8+, with the default
    # setting, every default call printed "none" for it, whatever the work
    # package's target versions.
    field = _version_field(major)
    label = "Version" if field == "version" else "Target versions"

    result = await _allowed(tool_text, major, _body(major, "work_package_full"))

    assert f"**{label}** (`{field}`): {_version_text(major)}\n" in result


@pytest.mark.parametrize("major", MAJORS)
async def test_allowed_values_print_a_proposed_version(tool_text, major):
    # The same work package before its version was set: the form proposes it.
    current = _without_version(_body(major, "work_package_full"))
    field = _version_field(major)

    result = await _allowed(tool_text, major, current, fields=[field])

    assert (
        f"(`{field}`): none → **{_version_text(major)}** after the change\n" in result
    )


@pytest.mark.parametrize("major", MAJORS)
async def test_allowed_values_print_a_long_text_field(tool_text, major):
    # The description is formattable on every major, current and proposed.
    result = await _allowed(
        tool_text, major, _body(major, "work_package_full"), fields=["description"]
    )

    assert "**Description** (`description`): Contract **description**\n" in result


def _with_custom_fields(major):
    """The recorded work package and form, with four custom fields set: the
    form proposes a third option and edits both text fields."""
    current = copy.deepcopy(_body(major, "work_package_full"))
    form = copy.deepcopy(_body(major, "work_package_form_with_version"))
    options = [
        {"href": f"/api/v3/custom_options/{n}", "title": title}
        for n, title in ((11, "Optics"), (12, "Firmware"), (13, "Housing"))
    ]
    schema = form["_embedded"]["schema"]
    schema["customField4"] = {
        "type": "[]CustomOption",
        "name": "Components",
        "writable": True,
        "location": "_links",
        "_links": {"allowedValues": options},
    }
    schema["customField5"] = {"type": "Formattable", "name": "Notes", "writable": True}
    schema["customField6"] = {"type": "String", "name": "Summary", "writable": True}
    schema["customField7"] = {"type": "String", "name": "Steps", "writable": True}
    current["_links"]["customField4"] = options[:2]
    current["customField5"] = {
        "format": "markdown",
        "raw": MULTILINE,
        "html": "<p>First line</p>",
    }
    current["customField6"] = "Short"
    current["customField7"] = "One"
    payload = form["_embedded"]["payload"]
    payload["_links"]["customField4"] = options
    payload["customField5"] = {"format": "markdown", "raw": LONG_TEXT, "html": ""}
    payload["customField6"] = LONG_TEXT
    payload["customField7"] = MULTILINE
    return current, form


@pytest.mark.parametrize("major", MAJORS)
async def test_allowed_values_print_custom_fields_of_every_kind(tool_text, major):
    current, form = _with_custom_fields(major)

    result = await _allowed(
        tool_text,
        major,
        current,
        form,
        fields=["customField4", "customField5", "customField6", "customField7"],
    )

    assert (
        "**Components** (`customField4`): Optics (ID: 11), Firmware (ID: 12) → "
        "**Optics (ID: 11), Firmware (ID: 12), Housing (ID: 13)** after the change\n"
        "  Allowed (3): Optics (ID: 11), Firmware (ID: 12), Housing (ID: 13)\n"
    ) in result
    # Every string whole and as sent, formatted or plain: the report is a
    # detail (#277 area 7).
    assert (
        f"**Notes** (`customField5`): {MULTILINE} → **{LONG_TEXT}** after the change\n"
    ) in result
    assert (
        f"**Summary** (`customField6`): Short → **{LONG_TEXT}** after the change\n"
    ) in result
    assert (
        f"**Steps** (`customField7`): One → **{MULTILINE}** after the change\n"
    ) in result
    assert "…" not in result


@pytest.mark.parametrize("major", MAJORS)
async def test_allowed_values_unchanged_long_text_is_no_change(tool_text, major):
    # A text field the form leaves as it is gets no "after the change", even
    # when it is long.
    current, form = _with_custom_fields(major)
    current["customField6"] = LONG_TEXT

    result = await _allowed(tool_text, major, current, form, fields=["customField6"])

    assert f"**Summary** (`customField6`): {LONG_TEXT}\n" in result


@pytest.mark.parametrize("major", MAJORS)
async def test_allowed_values_text_changed_past_the_excerpt_is_a_change(
    tool_text, major
):
    # Decided on the text, not on 1.x's excerpt of it, and printed whole: the
    # form sets both fields to LONG_TEXT; one differs in its spacing, the
    # other past the first 200 characters.
    current, form = _with_custom_fields(major)
    current["customField5"]["raw"] = LONG_TEXT.replace(" ", "  ")
    current["customField6"] = LONG_TEXT + " Again."

    result = await _allowed(
        tool_text, major, current, form, fields=["customField5", "customField6"]
    )

    assert (
        f"**Notes** (`customField5`): {LONG_TEXT.replace(' ', '  ')} → "
        f"**{LONG_TEXT}** after the change\n"
    ) in result
    assert (
        f"**Summary** (`customField6`): {LONG_TEXT} Again. → **{LONG_TEXT}** after "
        "the change\n"
    ) in result


@pytest.mark.parametrize("major", MAJORS)
async def test_allowed_values_reordered_options_are_no_change(tool_text, major):
    current, form = _with_custom_fields(major)
    options = form["_embedded"]["payload"]["_links"]["customField4"]
    current["_links"]["customField4"] = options
    form["_embedded"]["payload"]["_links"]["customField4"] = options[::-1]

    result = await _allowed(tool_text, major, current, form, fields=["customField4"])

    assert (
        "**Components** (`customField4`): "
        "Optics (ID: 11), Firmware (ID: 12), Housing (ID: 13)\n"
    ) in result


def _two_target_versions(major):
    """The recorded work package and form, with two target versions set."""
    current = copy.deepcopy(_body(major, "work_package_full"))
    form = copy.deepcopy(_body(major, "work_package_form_with_version"))
    first = current["_links"]["targetVersions"][0]
    second = {"href": "/api/v3/versions/999", "title": "Later"}
    current["_links"]["targetVersions"] = [first, second]
    return current, form, first, second


LIST_MAJORS = [m for m in MAJORS if _version_field(m) == "targetVersions"]


@pytest.mark.parametrize("major", LIST_MAJORS)
async def test_allowed_values_reordered_target_versions_are_no_change(tool_text, major):
    current, form, first, second = _two_target_versions(major)
    form["_embedded"]["payload"]["_links"]["targetVersions"] = [second, first]

    result = await _allowed(tool_text, major, current, form)

    assert f"(`targetVersions`): {_version_text(major)}, Later (ID: 999)\n" in result


@pytest.mark.parametrize("major", LIST_MAJORS)
async def test_allowed_values_a_dropped_target_version_is_a_change(tool_text, major):
    # A project move, say, keeps only the versions the new project can use.
    current, form, first, _ = _two_target_versions(major)
    form["_embedded"]["payload"]["_links"]["targetVersions"] = [first]

    result = await _allowed(tool_text, major, current, form)

    assert (
        f"(`targetVersions`): {_version_text(major)}, Later (ID: 999) → "
        f"**{_version_text(major)}** after the change\n"
    ) in result


# --- the write answers: custom fields ----------------------------------------


class _UpdateClient:
    def __init__(self, current, result):
        self.current = current
        self.result = result
        self.updates = []

    async def get_work_package(self, wp_id):
        return self.current

    async def update_work_package(self, wp_id, data, current=None):
        self.updates.append(dict(data))
        return self.result


def _text_fields_set(work_package):
    work_package = copy.deepcopy(work_package)
    work_package["customField6"] = LONG_TEXT
    work_package["customField7"] = MULTILINE
    work_package["customField5"] = {"format": "markdown", "raw": MULTILINE, "html": ""}
    return work_package


CUSTOM_FIELDS_TEXT = (
    "Custom fields the call set, as OpenProject stored them:\n"
    f"**customField5**:\n{MULTILINE}\n"
    f"**customField6**: {LONG_TEXT}\n"
    f"**customField7**:\n{MULTILINE}\n"
)


@pytest.mark.parametrize("major", MAJORS)
async def test_update_gives_every_custom_field_string_whole(tool_text, major):
    before = _body(major, "work_package_updated_links")
    after = _text_fields_set(before)
    client = _UpdateClient(before, after)

    result = await tool_text(
        "update_work_package",
        client,
        work_package_id=before["id"],
        custom_fields={
            "customField5": {"raw": MULTILINE},
            "customField6": LONG_TEXT,
            "customField7": MULTILINE,
        },
    )

    # The same rule for a long-text (formatted) field and a plain text one:
    # each as OpenProject stored it, a text of several lines under its label
    # (#277 area 8).
    assert result.endswith(CUSTOM_FIELDS_TEXT)
    assert "…" not in result
    assert "not requested" not in result


@pytest.mark.parametrize("major", MAJORS)
def test_create_gives_every_custom_field_string_whole(major):
    created = _text_fields_set(_body(major, "work_package_created"))

    text = render(
        created_work_package(
            created,
            {
                "customField5": {"raw": MULTILINE},
                "customField6": LONG_TEXT,
                "customField7": MULTILINE,
            },
            rescheduled=None,
        )
    )

    assert CUSTOM_FIELDS_TEXT in text
    assert "…" not in text


# --- update_work_package: an unrequested change of the version(s) ------------


@pytest.mark.parametrize("major", MAJORS)
async def test_update_reports_a_version_it_did_not_ask_for(tool_text, major):
    # OpenProject clears a version on its own, e.g. when a work package moves
    # to a project the version isn't shared with. Here it is the only change.
    before = _body(major, "work_package_updated_links")
    after = _without_version(before)
    after["lockVersion"] += 1
    client = _UpdateClient(before, after)

    result = await tool_text(
        "update_work_package",
        client,
        work_package_id=before["id"],
        subject=before["subject"],
    )

    # Named as op-mcp publishes it, whichever link OpenProject sent (#277).
    changes = result.split("Also changed by OpenProject (not requested):\n")[1]
    assert changes.startswith(f"  - versions: {_version_text(major)} → none\nCheck ")


@pytest.mark.parametrize("major", MAJORS)
async def test_update_reports_no_version_change_it_asked_for(tool_text, major):
    before = _body(major, "work_package_updated_links")
    after = _without_version(before)
    client = _UpdateClient(before, after)

    result = await tool_text(
        "update_work_package", client, work_package_id=before["id"], clear=["version"]
    )

    assert "not requested" not in result


def test_target_versions_in_another_order_are_no_change():
    first = {"href": "/api/v3/versions/6", "title": "R1"}
    second = {"href": "/api/v3/versions/7", "title": "R2"}
    before = {"_links": {"targetVersions": [first, second]}}
    after = {"_links": {"targetVersions": [second, first]}}

    assert updated_changes(before, after, set()) == []
    assert updated_changes(after, {"_links": {"targetVersions": []}}, set()) == [
        FieldChange(
            field="versions",
            before=[Ref(id=7, name="R2"), Ref(id=6, name="R1")],
            after=[],
        )
    ]


def test_an_object_that_is_not_text_has_no_display_value():
    work_package = {"customField9": {"format": "markdown", "raw": None}, "x": {}}

    assert custom_field_value(work_package, "customField9") is None
    assert custom_field_value(work_package, "x") is None


# --- both version links: OpenProject 17.7, or 17.8+ with the setting off ----
#
# No recording has both: they come from instances with the default setting.
# With work_package_multiple_versions off, 17.8+ adds the deprecated
# ``version`` link, the first of the target versions, next to the list.


def _with_both_version_links(work_package):
    work_package = copy.deepcopy(work_package)
    links = work_package["_links"]
    links["version"] = links["targetVersions"][0]
    return work_package


@pytest.mark.parametrize("major", LIST_MAJORS)
async def test_update_reports_a_cleared_version_once(tool_text, major):
    before = _with_both_version_links(_body(major, "work_package_updated_links"))
    after = _without_version(before)
    after["lockVersion"] += 1
    client = _UpdateClient(before, after)

    result = await tool_text(
        "update_work_package",
        client,
        work_package_id=before["id"],
        subject=before["subject"],
    )

    changes = result.split("Also changed by OpenProject (not requested):\n")[1]
    assert changes.startswith(f"  - versions: {_version_text(major)} → none\nCheck ")


@pytest.mark.parametrize("major", LIST_MAJORS)
def test_both_version_links_print_the_version_once(major):
    work_package = _with_both_version_links(_body(major, "work_package_full"))
    version = _version_text(major)

    created = render(created_work_package(work_package, {}, rescheduled=None))
    assert created.count(f"versions: {version}") == 1
    detail = render(mapped(work_package))
    for text in (detail, created):
        assert text.count("**Version**:") == 1
        assert f"**Version**: {version}\n" in text


# --- observed-in versions (17.9+) ---------------------------------------------

OBSERVED_MAJORS = [
    m
    for m in MAJORS
    if "observedInVersions" in _body(m, "work_package_updated_links")["_links"]
]


@pytest.mark.parametrize("major", OBSERVED_MAJORS)
async def test_update_reports_observed_in_versions_a_move_drops(tool_text, major):
    # A project move keeps only the observed-in versions the new project
    # can use; no parameter sets them, so the report always shows a change.
    before = copy.deepcopy(_body(major, "work_package_updated_links"))
    kept = {"href": "/api/v3/versions/6", "title": "R1"}
    dropped = {"href": "/api/v3/versions/7", "title": "R2"}
    before["_links"]["observedInVersions"] = [kept, dropped]
    after = copy.deepcopy(before)
    after["_links"]["observedInVersions"] = [kept]
    after["lockVersion"] += 1
    client = _UpdateClient(before, after)

    result = await tool_text(
        "update_work_package",
        client,
        work_package_id=before["id"],
        subject=before["subject"],
    )

    changes = result.split("Also changed by OpenProject (not requested):\n")[1]
    assert changes.startswith(
        "  - observed_in_versions: R1 (ID: 6), R2 (ID: 7) → R1 (ID: 6)\nCheck "
    )
    after["_links"]["observedInVersions"] = [dropped, kept]
    reordered = await tool_text(
        "update_work_package",
        client,
        work_package_id=before["id"],
        subject=before["subject"],
    )
    assert "not requested" not in reordered
