"""The typed resource shapes (openproject_mcp/api/types.py, issue #44) match real responses.

TypedDicts are annotations only, so nothing checks them at runtime. This test
does: every field a type declares, when present in a response recorded from
OpenProject 15-18 (tests/contract/fixtures), must hold a value of the declared
type. A wrong annotation (say, percentageDone declared str) fails here.
"""

import json
import types
import typing
from pathlib import Path

import pytest

from openproject_mcp.api import types as t

FIXTURES = Path(__file__).resolve().parent / "contract" / "fixtures"
MAJORS = sorted((d.name for d in FIXTURES.iterdir() if d.is_dir()), key=int)


def _body(major, name):
    return json.loads((FIXTURES / major / f"{name}.json").read_text(encoding="utf-8"))[
        "body"
    ]


def _bind(hint, bound):
    """``hint`` with its type variables replaced (List[T] -> List[WorkPackage])."""
    if hint in bound:
        return bound[hint]
    args = typing.get_args(hint)
    if not args:
        return hint
    return typing.get_origin(hint)[tuple(_bind(a, bound) for a in args)]


def _check(value, hint, path):
    """Assert ``value`` fits ``hint``; returns the number of fields checked."""
    origin = typing.get_origin(hint)
    args = typing.get_args(hint)
    if hint is typing.Any:
        return 1
    if origin in (typing.Union, types.UnionType):  # Optional[X] and X | None
        if value is None:
            assert type(None) in args, f"{path}: null, but declared {hint}"
            return 1
        given = [a for a in args if a is not type(None)]
        if len(given) > 1:  # plain types: a meeting's duration, str | float
            assert type(value) in given, f"{path}: expected {hint}, got {value!r}"
            return 1
        return _check(value, given[0], path)
    if typing.is_typeddict(hint) or typing.is_typeddict(origin):
        assert isinstance(value, dict), f"{path}: expected an object, got {value!r}"
        hints = typing.get_type_hints(origin or hint)
        if origin is not None:  # a generic like Collection[WorkPackage]: bind T
            bound = dict(zip(origin.__parameters__, args, strict=True))
            hints = {k: _bind(v, bound) for k, v in hints.items()}
        return 1 + sum(
            _check(value[k], hints[k], f"{path}.{k}") for k in hints if k in value
        )
    if origin in (list, list):
        assert isinstance(value, list), f"{path}: expected a list, got {value!r}"
        return 1 + sum(_check(v, args[0], f"{path}[{i}]") for i, v in enumerate(value))
    if origin in (dict, dict):
        assert isinstance(value, dict), f"{path}: expected an object, got {value!r}"
        return 1
    if hint is bool:
        assert isinstance(value, bool), f"{path}: expected bool, got {value!r}"
        return 1
    if hint is int:
        assert isinstance(value, int) and not isinstance(value, bool), (
            f"{path}: {value!r}"
        )
        return 1
    assert isinstance(value, hint), (
        f"{path}: expected {getattr(hint, '__name__', hint)}, got {value!r}"
    )
    return 1


CASES = [
    ("work_package", t.WorkPackage),
    ("work_package_created", t.WorkPackage),
    ("percentage_done_update_work_based", t.WorkPackage),
    ("work_packages_collection", t.Collection[t.WorkPackage]),
    ("project", t.Project),
    ("projects_collection", t.Collection[t.Project]),
    ("projects_collection_as_member", t.Collection[t.Project]),
    ("project_created", t.Project),
    ("project_updated", t.Project),
    ("project_undisclosed_parent", t.Project),
    ("users_me", t.User),
    ("user", t.User),
    ("users_me_member", t.User),
    ("users_collection", t.Collection[t.User]),
    ("roles_collection", t.Collection[t.Named]),
    ("membership", t.Membership),
    ("membership_created", t.Membership),
    ("memberships_collection", t.Collection[t.Membership]),
    ("news", t.News),
    ("news_created", t.News),
    ("news_updated", t.News),
    ("news_collection", t.Collection[t.News]),
    ("attachment", t.Attachment),
    ("attachment_uploaded", t.Attachment),
    ("attachment_uploaded_described", t.Attachment),
    ("attachments_collection", t.Collection[t.Attachment]),
    ("wiki_page", t.WikiPage),
    ("wiki_page_attachment", t.Attachment),
    ("wiki_page_attachment_uploaded", t.Attachment),
    ("wiki_page_attachments_collection", t.Collection[t.Attachment]),
    ("time_entry_created", t.TimeEntry),
    ("time_entry_updated", t.TimeEntry),
    ("time_entry_ongoing", t.TimeEntry),
    ("categories_collection", t.Collection[t.Category]),
    ("relation_candidates", t.Collection[t.WorkPackage]),
    ("work_package_with_category", t.WorkPackage),
    ("watchers_collection", t.Collection[t.User]),
    ("available_watchers_collection", t.Collection[t.User]),
    ("watcher_added", t.User),
    ("file_links_collection", t.Collection[t.FileLink]),
    ("storage_new", t.Storage),
    ("queries_collection", t.Collection[t.Query]),
    ("views_collection", t.Collection[t.View]),
    ("query_run_grouped", t.Query),
    ("query_run_by_hand", t.Query),
    ("notifications_collection", t.Collection[t.Notification]),
    ("notifications_collection_all", t.Collection[t.Notification]),
    ("activity_comment", t.Activity),
    ("activity_comment_updated", t.Activity),
    ("meeting", t.Meeting),
    ("meetings_collection", t.Collection[t.Meeting]),
]


@pytest.mark.parametrize("major", MAJORS)
@pytest.mark.parametrize("name,hint", CASES, ids=[c[0] for c in CASES])
def test_recorded_responses_fit_the_declared_types(major, name, hint):
    checked = _check(_body(major, name), hint, name)
    assert checked > 5, f"only {checked} fields checked: is the fixture empty?"


@pytest.mark.parametrize("major", ["17", "18"])
@pytest.mark.parametrize(
    "name, hint",
    [
        ("meeting_agenda_items", t.Collection[t.MeetingAgendaItem]),
        ("meeting_agenda_items_as_reader", t.Collection[t.MeetingAgendaItem]),
        ("meeting_sections", t.Collection[t.MeetingSection]),
        ("meeting_series_template", t.Meeting),
        ("meeting_in_series", t.Meeting),
        ("meeting_created", t.Meeting),
        ("meeting_updated", t.Meeting),
        ("meeting_section_created", t.MeetingSection),
        ("meeting_agenda_item_created", t.MeetingAgendaItem),
        ("meeting_agenda_item", t.MeetingAgendaItem),
        ("meeting_outcome_created", t.MeetingOutcome),
    ],
)
def test_recorded_meeting_agendas_fit_the_declared_types(major, name, hint):
    """The agenda, which 15 and 16 don't give (#661)."""
    assert _check(_body(major, name), hint, name) > 5


@pytest.mark.parametrize("value", [True, "50", 1.5])
def test_the_checker_rejects_wrong_values_in_nullable_fields(value):
    """X | None fields (percentageDone: int | None) are checked like any other (#46)."""
    with pytest.raises(AssertionError, match="percentageDone"):
        _check({"percentageDone": value}, t.WorkPackage, "wp")


def test_the_checker_accepts_null_in_nullable_fields():
    assert _check({"percentageDone": None, "dueDate": None}, t.WorkPackage, "wp") == 3


@pytest.mark.parametrize("major", MAJORS)
def test_recorded_time_entries_fit_the_declared_type(major):
    """The time entries of a work package: 15 accepts its filter under one
    name, 16+ under another; the other is recorded as an error."""
    for name in ("time_entries_by_entity", "time_entries_by_work_package"):
        recorded = json.loads(
            (FIXTURES / major / f"{name}.json").read_text(encoding="utf-8")
        )
        if recorded["status"] == 200:
            hint = t.Collection[t.TimeEntry]
            assert _check(recorded["body"], hint, name) > 5
            return
    pytest.fail(f"no time entries recorded for OpenProject {major}")


@pytest.mark.parametrize("major", MAJORS)
@pytest.mark.parametrize(
    "name", ["time_entry_form_work_package", "time_entry_form_project"]
)
def test_recorded_activities_fit_the_declared_type(major, name):
    """The activities a time entry form allows (api.time_entries
    .allowed_activities)."""
    schema = _body(major, name)["_embedded"]["schema"]
    allowed = schema["activity"]["_embedded"]["allowedValues"]
    assert allowed
    for i, activity in enumerate(allowed):
        assert _check(activity, t.TimeEntryActivity, f"{name}[{i}]") > 5


def test_the_checker_catches_a_wrong_annotation():
    class Wrong(t.TypedDict, total=False):  # type: ignore[misc]
        subject: int

    with pytest.raises(AssertionError, match="subject"):
        _check(_body("17", "work_package"), Wrong, "work_package")
