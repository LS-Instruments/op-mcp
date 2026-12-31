"""Work packages (``api.types.WorkPackage``) as the work-package read tools'
results, and the shared item every list of work packages shows.

OpenProject 15-18 send every work package's ID and subject, and link its
type, status and priority, each titled with its name; a single work package
(GET /work_packages/{id}) also embeds them, with its project, and sends its
scheduling mode, lock version and timestamps (work_package_representer.rb;
every recorded response). The mapping is strict (#277, Q6 (a)): an answer
without one of them is an "Internal error", and none of them is null.

A list's work packages embed nothing (15-18), so a type, status or priority
is read from its link; where a response embeds it, as a single work package
does, the embedded resource's ID and name are read first, as 1.x's text read
the name. Whether its status is closed (``is_closed``, #569) is the
embedded status's isClosed, which a single work package sends; a list's
work packages link their status only (every recorded collection, the sprint
and backlog ones included), so the tool reads it from the statuses list
(``services.statuses``) and passes it in (``closed``): null when that read
failed. A work package's assignee and parent are always read from their
links: a link without an href is none (OpenProject marks "unassigned" and
"top-level" so, and a parent the API key can't see too). The parent link
also carries the parent's displayId from OpenProject 17.5 on (``ParentRef``;
work_package_representer.rb in v17.5.0; 17.4 sends a work package's own
displayId, not its parent's): null before.

The reference lists, the activities and the allowed-values report (#277
area 7) are read as strictly: a type's, status's and priority's ID, name,
position and flags, an activity's ID, kind and time, and a form field's name
and whether it is writable. An activity's user is named by the name the tool
looked up (#355), and its kind is op-mcp's word for its ``_type``
(``activity_kind``; #277 area 7, decision 1). A form field's values are
typed as #277 Q3 (b) decided (``field_value``), its durations kept as
OpenProject's ISO 8601 strings (ADR 0005, Q10 (a)); a link that names no
resource by ID is null (decision 3). The schema's own entries (``_links``,
``_dependencies``) are no fields: asking for one gives the unknown_field
notice (decision 4).

A work package's category is read from its link, a category's default
assignee too: OpenProject 15-18 leave the link out when none is set (#57,
#571). A move to another project changes the category on its own (to the
target project's of the same name, or none), so an update compares it.

The writes (#277 area 8) map OpenProject's answer as get_work_package's
work package, as strictly, and add what the call set and what OpenProject
did on its own: the fields it filled in on a create (``created_changes``)
or changed on an update (``updated_changes``), the custom fields set
(``custom_fields_set``), those a move hid or a type change deleted
(``dropped_custom_fields``, #568), and the notices of what it didn't apply.
A change publishes its field under op-mcp's snake_case name and keeps
OpenProject's for the text (``_field_change``; #277 area 8, decision 1). A
comment is read as an activity (``work_package_comment``).
"""

import re
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from datetime import date, datetime
from typing import Any, Literal

from openproject_mcp import compat
from openproject_mcp.api.types import (
    Activity,
    Category,
    Collection,
    Priority,
    Status,
    WorkPackage,
    WorkPackageType,
)
from openproject_mcp.mapping.base import (
    UNDISCLOSED,
    date_of,
    id_of_href,
    page_of_list,
    page_of_window,
    ref_of_link,
)
from openproject_mcp.results import Notice, Page, Ref
from openproject_mcp.results.rescheduling import Rescheduling
from openproject_mcp.results.work_packages import (
    AllowedField,
    AllowedValue,
    AllowedValuesReport,
    CreatedWorkPackage,
    CustomField,
    CustomFieldList,
    CustomFieldValue,
    DeletedWorkPackage,
    Deletion,
    DroppedCustomField,
    FieldChange,
    FieldError,
    FieldValue,
    ParentRef,
    ProjectRef,
    UpdatedWorkPackage,
    UpdatedWorkPackageComment,
    WorkPackageActivity,
    WorkPackageActivityList,
    WorkPackageCategory,
    WorkPackageCategoryList,
    WorkPackageComment,
    WorkPackageItem,
    WorkPackageList,
    WorkPackageListItem,
    WorkPackagePriority,
    WorkPackagePriorityList,
    WorkPackageSearchList,
    WorkPackageStatus,
    WorkPackageStatusList,
    WorkPackageTypeList,
)
from openproject_mcp.results.work_packages import WorkPackage as WorkPackageResult
from openproject_mcp.results.work_packages import (
    WorkPackageType as WorkPackageTypeResult,
)

# list_work_packages' notice codes (WorkPackageList.notices).
PROGRESS_UNSET = "progress_unset"
SCAN_CAPPED = "scan_capped"

# OpenProject's percentageDone filter (>=, <=) never matches a work package
# whose progress is not set (null; the default on 15+ until someone sets it),
# not even for 0-100 (#192). Its filters are AND-combined, so "null or at
# least N" can't be asked for; the answer says so instead.
UNSET_PROGRESS = Notice(
    code=PROGRESS_UNSET,
    field=None,
    message="Work packages whose progress is not set are not included: "
    "OpenProject's filter leaves them out. List without percentage_done_min "
    "and percentage_done_max to see them too.",
)


def scan_capped(
    *,
    scanned: int,
    server_total: int,
    total: int,
    no_parent_only: bool,
    percentage_range: bool,
) -> Notice:
    """list_work_packages' notice when the scan for the conditions
    OpenProject can't apply ("no parent", the maximum of a percentage range)
    stopped at its safety limit: ``scanned`` of the ``server_total`` work
    packages OpenProject matched were checked, and ``total`` passed."""
    checked = " and ".join(
        what
        for what, used in (
            ("for a parent", no_parent_only),
            ("against percentage_done_max", percentage_range),
        )
        if used
    )
    kind = " ".join(
        part
        for part, used in (
            ("top-level ones", no_parent_only),
            ("in the percentage range", percentage_range),
        )
        if used
    )
    return Notice(
        code=SCAN_CAPPED,
        field=None,
        message=f"Only the first {scanned} of {server_total} matching work "
        f"packages were checked {checked} (safety limit), so there are at "
        f"least {total} {kind}. Narrow the other filters (project_id, "
        "type_ids, ...) to see them all.",
    )


def is_milestone(wp: Mapping[str, Any]) -> bool:
    """Whether a work package is a milestone: it has a single ``date``
    instead of ``startDate``/``dueDate`` (OpenProject 15-18 render one or the
    other), or the embedded type says so."""
    if "date" in wp and "startDate" not in wp and "dueDate" not in wp:
        return True
    work_type = (wp.get("_embedded") or {}).get("type") or {}
    return bool(work_type.get("isMilestone"))


def _dates(wp: Mapping[str, Any]) -> tuple[date | None, date | None]:
    """(start, due): a milestone's one date as both (#277, Q19 (a))."""
    if is_milestone(wp):
        day = date_of(wp.get("date"))
        return day, day
    return date_of(wp.get("startDate")), date_of(wp.get("dueDate"))


def _named(wp: Mapping[str, Any], name: str) -> Ref | None:
    """The type, status or priority: the embedded resource when it has a
    name, else the link; None when neither is there."""
    embedded = ((wp.get("_embedded") or {}).get(name)) or {}
    if isinstance(embedded, Mapping) and embedded.get("name"):
        return Ref(id=embedded.get("id"), name=embedded["name"])
    return ref_of_link((wp.get("_links") or {}).get(name))


def display_id(wp: Mapping[str, Any]) -> str | None:
    """``displayId`` as OpenProject sends it (17.4+); None before."""
    value = wp.get("displayId")
    return None if value is None else str(value)


def _is_closed(wp: Mapping[str, Any], closed: Mapping[int, bool]) -> bool | None:
    """Whether the work package's status is closed: the embedded status's
    isClosed, else what ``closed`` says of its status ID; None when neither
    says."""
    embedded = (wp.get("_embedded") or {}).get("status")
    if isinstance(embedded, Mapping) and isinstance(embedded.get("isClosed"), bool):
        return embedded["isClosed"] is True
    status = ref_of_link((wp.get("_links") or {}).get("status"))
    return None if status is None or status.id is None else closed.get(status.id)


def _parent(links: Mapping[str, Any]) -> ParentRef | None:
    """The parent, as ``ref_of_link`` reads it, with the displayId its link
    carries from OpenProject 17.5 on (None before, and for one the API key
    can't see)."""
    link = links.get("parent")
    ref = ref_of_link(link)
    if ref is None or not isinstance(link, Mapping):
        return None
    shown = link.get("displayId") if ref.id is not None else None
    return ParentRef(
        id=ref.id, name=ref.name, display_id=None if shown is None else str(shown)
    )


def _item_fields(
    wp: Mapping[str, Any], closed: Mapping[int, bool] | None = None
) -> dict[str, Any]:
    links = wp.get("_links") or {}
    start, due = _dates(wp)
    return {
        "id": wp["id"],
        "display_id": display_id(wp),
        "subject": wp["subject"],
        "type": _named(wp, "type"),
        "status": _named(wp, "status"),
        "is_closed": _is_closed(wp, closed or {}),
        "priority": _named(wp, "priority"),
        "assignee": ref_of_link(links.get("assignee")),
        "parent": _parent(links),
        "start_date": start,
        "due_date": due,
        "is_milestone": is_milestone(wp),
        "percentage_done": wp.get("percentageDone"),
    }


def work_package_item(
    wp: WorkPackage, *, closed: Mapping[int, bool]
) -> WorkPackageItem:
    """A work package, as a list shows it; ``closed``: whether each status
    is closed, by ID (``services.statuses``)."""
    return WorkPackageItem(**_item_fields(wp, closed))


# Which days list_work_packages counts: since the due date (overdue_only),
# until it (due_within_days), or none.
Days = Literal["overdue", "left"] | None


def listed_work_package(
    wp: WorkPackage,
    *,
    closed: Mapping[int, bool],
    days: Days = None,
    today: date | None = None,
) -> WorkPackageListItem:
    """A work package, as list_work_packages shows it: with ``days``, the
    days since its due date ("overdue") or until it ("left"), counted from
    ``today``, when it has one."""
    fields = _item_fields(wp, closed)
    due = fields["due_date"]
    overdue = left = None
    if days is not None and due is not None and today is not None:
        if days == "overdue":
            overdue = (today - due).days
        else:
            left = (due - today).days
    return WorkPackageListItem(**fields, days_overdue=overdue, days_left=left)


def work_package_list(
    work_packages: Sequence[WorkPackage],
    page: Page,
    *,
    closed: Mapping[int, bool],
    days: Days = None,
    today: date | None = None,
    notices: Sequence[Notice] = (),
) -> WorkPackageList:
    """The page of work packages list_work_packages read (``page``: from
    ``page_of_window``, or ``page_of_matching_window`` when op-mcp applied a
    condition itself)."""
    return WorkPackageList(
        items=[
            listed_work_package(wp, closed=closed, days=days, today=today)
            for wp in work_packages
        ],
        page=page,
        notices=list(notices),
    )


def _elements(result: Collection[WorkPackage]) -> list[WorkPackage]:
    return list((result.get("_embedded") or {}).get("elements") or [])


def work_package_search_list(
    result: Collection[WorkPackage],
    offset: int,
    *,
    closed: Mapping[int, bool],
    query: str,
    project_id: int | None,
    active_only: bool,
) -> WorkPackageSearchList:
    """The page search_work_packages read from ``offset`` (``fetch_window``),
    with the call's query, project and open-only flag (#277 area 5,
    decision 4 (a))."""
    return WorkPackageSearchList(
        items=[work_package_item(wp, closed=closed) for wp in _elements(result)],
        page=page_of_window(result, offset),
        notices=[],
        query=query,
        project_id=project_id,
        active_only=active_only,
    )


def version_refs(links: Mapping[str, Any]) -> list[Ref]:
    """A work package's versions, each once: the ``version`` link, up to
    OpenProject 17.6, and ``targetVersions``, a list, which 17.7 adds next to
    it and which from 17.8 replaces it while the work_package_multiple_versions
    setting is on, its default; with the setting off ``version`` repeats the
    first of the list (#161, #350)."""
    seen: set[str] = set()
    found = []
    for link in [links.get("version"), *(links.get("targetVersions") or [])]:
        if isinstance(link, Mapping) and link.get("href") and link["href"] not in seen:
            seen.add(link["href"])
            found.append(
                Ref(id=id_of_href(link["href"]), name=link.get("title") or None)
            )
    return found


def _project(wp: Mapping[str, Any]) -> ProjectRef | None:
    """The project: embedded with its identifier, as a single work package
    sends it; else from its link, without one; None without either, which
    the model refuses."""
    embedded = (wp.get("_embedded") or {}).get("project")
    if isinstance(embedded, Mapping):
        return ProjectRef(
            id=embedded.get("id"),
            name=embedded.get("name") or None,
            identifier=embedded.get("identifier") or None,
        )
    ref = ref_of_link((wp.get("_links") or {}).get("project"))
    if ref is None:
        return None
    return ProjectRef(id=ref.id, name=ref.name, identifier=None)


def _description(wp: Mapping[str, Any]) -> str | None:
    """The raw Markdown of the description; None for none or ""."""
    description = wp.get("description")
    raw = description.get("raw") if isinstance(description, Mapping) else description
    return str(raw) if raw else None


def work_package(wp: WorkPackage) -> WorkPackageResult:
    """A work package in full, as get_work_package shows it."""
    links = wp.get("_links") or {}
    fields = _item_fields(wp)
    return WorkPackageResult(
        id=fields["id"],
        display_id=fields["display_id"],
        subject=fields["subject"],
        description=_description(wp),
        type=fields["type"],
        status=fields["status"],
        is_closed=fields["is_closed"],
        priority=fields["priority"],
        project=_project(wp),  # type: ignore[arg-type]  # None: refused
        assignee=fields["assignee"],
        parent=fields["parent"],
        versions=version_refs(links),
        category=ref_of_link(links.get("category")),
        start_date=fields["start_date"],
        due_date=fields["due_date"],
        is_milestone=fields["is_milestone"],
        schedule_manually=wp["scheduleManually"],
        percentage_done=fields["percentage_done"],
        lock_version=wp["lockVersion"],
        created_at=datetime.fromisoformat(wp["createdAt"]),
        updated_at=datetime.fromisoformat(wp["updatedAt"]),
    )


# --- reference lists, activities and allowed values (#277 area 7) -------------


def _all[T](result: Collection[T]) -> list[T]:
    """The elements of a collection read whole."""
    return list((result.get("_embedded") or {}).get("elements") or [])


def work_package_type(item: WorkPackageType) -> WorkPackageTypeResult:
    """A type: OpenProject 15-18 send its ID, name and both flags
    (type_representer.rb; every recorded list)."""
    return WorkPackageTypeResult(
        id=item["id"],
        name=item["name"],
        is_default=item["isDefault"],
        is_milestone=item["isMilestone"],
    )


def type_list(result: Collection[WorkPackageType]) -> WorkPackageTypeList:
    """The types list_types read: the whole list, which OpenProject doesn't
    page."""
    items = [work_package_type(item) for item in _all(result)]
    return WorkPackageTypeList(items=items, page=page_of_list(items), notices=[])


def category(item: Category) -> WorkPackageCategory:
    """A category: OpenProject 15-18 send its ID and name, and link its
    default assignee only when one is set (category_representer.rb; every
    recorded list, #571)."""
    links = item.get("_links") or {}
    return WorkPackageCategory(
        id=item["id"],
        name=item["name"],
        default_assignee=ref_of_link(links.get("defaultAssignee")),
    )


def category_list(result: Collection[Category]) -> WorkPackageCategoryList:
    """The categories list_categories read: the whole list, which OpenProject
    doesn't page."""
    items = [category(item) for item in _all(result)]
    return WorkPackageCategoryList(items=items, page=page_of_list(items), notices=[])


def status(item: Status) -> WorkPackageStatus:
    """A status: OpenProject 15-18 send its ID, name, position and both flags
    (status_representer.rb; every recorded list)."""
    return WorkPackageStatus(
        id=item["id"],
        name=item["name"],
        position=item["position"],
        is_default=item["isDefault"],
        is_closed=item["isClosed"],
    )


def status_list(result: Collection[Status]) -> WorkPackageStatusList:
    """The statuses list_statuses read: the whole list, which OpenProject
    doesn't page."""
    items = [status(item) for item in _all(result)]
    return WorkPackageStatusList(items=items, page=page_of_list(items), notices=[])


def priority(item: Priority) -> WorkPackagePriority:
    """A priority: OpenProject 15-18 send its ID, name, position and both
    flags (priority_representer.rb; every recorded list)."""
    return WorkPackagePriority(
        id=item["id"],
        name=item["name"],
        position=item["position"],
        is_default=item["isDefault"],
        is_active=item["isActive"],
    )


def priority_list(result: Collection[Priority]) -> WorkPackagePriorityList:
    """The priorities list_priorities read: the whole list, which OpenProject
    doesn't page."""
    items = [priority(item) for item in _all(result)]
    return WorkPackagePriorityList(items=items, page=page_of_list(items), notices=[])


def _user(link: Mapping[str, Any] | None, names: Mapping[int, str]) -> Ref | None:
    """Who made an activity: the user link, named by its title or else by the
    name looked up (``names``, by ID; #355). OpenProject 15-18 link the user
    by its href alone, so the name comes from the lookup; a user the API key
    can't see, or whose lookup failed, keeps a null name."""
    ref = ref_of_link(link)
    if ref is None or ref.name is not None or ref.id is None:
        return ref
    return Ref(id=ref.id, name=names.get(ref.id))


def _detail(detail: Any) -> str:
    """A change's text: its raw text on 15-18, where each is formattable."""
    if isinstance(detail, Mapping):
        return str(detail.get("raw") or "")
    return str(detail or "")


# An activity's kind by its _type: OpenProject 15-18 send Activity::Comment
# for a journal with a note (or whose changes were undone) and Activity for
# changes alone (activity_representer.rb).
_ACTIVITY_KINDS = {"Activity::Comment": "comment", "Activity": "changes"}


def activity_kind(type_name: str) -> str:
    """An activity's kind, op-mcp's word for its ``_type`` (#277 area 7,
    decision 1): "comment" or "changes"; a _type OpenProject may add, its
    last segment in snake_case ("Activity::WorkflowEvent" ->
    "workflow_event")."""
    if type_name in _ACTIVITY_KINDS:
        return _ACTIVITY_KINDS[type_name]
    last = type_name.rpartition("::")[2]
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", last).lower()


def activity(item: Activity, names: Mapping[int, str]) -> WorkPackageActivity:
    """An activity: OpenProject 15-18 send its ID, kind (``_type``) and time
    (activity_representer.rb; every recorded list), and ``internal`` from 16
    on (15 has no internal comments)."""
    comment = item.get("comment") or {}
    raw = comment.get("raw") if isinstance(comment, Mapping) else None
    return WorkPackageActivity(
        id=item["id"],
        kind=activity_kind(item["_type"]),
        user=_user((item.get("_links") or {}).get("user"), names),
        created_at=datetime.fromisoformat(item["createdAt"]),
        comment=raw or None,
        internal=bool(item.get("internal")),
        details=[_detail(detail) for detail in item.get("details") or []],
    )


def activity_list(
    result: Collection[Activity], work_package_id: int, names: Mapping[int, str]
) -> WorkPackageActivityList:
    """The activities list_work_package_activities read for work package
    ``work_package_id``: the whole list, which OpenProject doesn't page;
    ``names`` the users looked up, by ID."""
    items = [activity(item, names) for item in _all(result)]
    return WorkPackageActivityList(
        work_package_id=work_package_id,
        items=items,
        page=page_of_list(items),
        notices=[],
    )


# The first allowed values the report gives of a field, and reads of a
# collection the form links.
ALLOWED_VALUES_LIMIT = 50
# The notice of a field asked for that the form doesn't have.
UNKNOWN_FIELD = "unknown_field"

# Where an allowed value carries its name when not in "name", by its _type,
# on OpenProject 15-18 (#356).
_ALLOWED_VALUE_NAME_KEYS = {
    "CustomOption": "value",  # list custom fields
    "WorkPackage": "subject",  # parent candidates
    "Budget": "subject",
    "HierarchyItem": "label",  # hierarchy and weighted item list custom fields
}


def allowed_field(field: str, schema: Mapping[str, Any]) -> str:
    """The form field a requested field names: "version" is
    ``targetVersions`` where the form has no ``version`` (OpenProject 17.8+,
    by default; #161)."""
    if field == "version" and "version" not in schema:
        return "targetVersions"
    return field


def _hrefs(link: Any) -> list[str]:
    """The targets of a link or a list of links, sorted: a list's order is no
    change."""
    links = link if isinstance(link, list) else [link]
    return sorted(
        str(v["href"]) for v in links if isinstance(v, Mapping) and v.get("href")
    )


def differs(before: Mapping[str, Any], after: Mapping[str, Any], field: str) -> bool:
    """Whether a field differs between two work packages or form payloads.

    Decided on what the field holds, not on how it prints: a link or a list
    of links on its targets (so a list's order is no change), formatted text
    on its raw text, anything else on its value. Text that differs only past
    what a text prints of it, or in its spacing, differs.
    """
    before_links = before.get("_links") or {}
    after_links = after.get("_links") or {}
    if field in before_links or field in after_links:
        return _hrefs(before_links.get(field)) != _hrefs(after_links.get(field))

    def value(resource: Mapping[str, Any]) -> Any:
        raw = resource.get(field)
        if isinstance(raw, Mapping):
            raw = raw.get("raw")
        return None if raw == "" else raw

    return bool(value(before) != value(after))


def _linked(link: Mapping[str, Any]) -> Ref | None:
    """The resource a field's link points to (``ref_of_link``), or None for
    a link that names none by ID: costsByType's, on OpenProject 15-16, links
    a collection (".../summarized_costs_by_type"). ``Ref(id=None,
    name=None)`` is kept for the undisclosed URN alone, which means one the
    API key can't see (#277 area 7, decision 3)."""
    href = link.get("href")
    if href and href != UNDISCLOSED and id_of_href(str(href)) is None:
        return None
    return ref_of_link(link)


def field_value(resource: Mapping[str, Any], field: str, kind: Any) -> FieldValue:
    """A field's value in a work package or a form's payload (#277, Q3 (b));
    ``kind`` is the field's type in the form's schema.

    - A link is a reference, a list of links (``targetVersions``, a
      multi-value custom field) a list of them; a link without an href is
      none (unset), and so is a list's; and so is a link that names no
      resource by ID (``_linked``).
    - Text, plain or formatted ({"raw": ...}), is its raw text; "" is none.
      A Date field's text is a date. Any other object is none: it has no
      value to give.
    - A number or a boolean as sent. A duration stays OpenProject's ISO 8601
      string (ADR 0005, Q10 (a)).

    Anything else (a plain list) is refused: OpenProject 15-18 send none.
    """
    link = (resource.get("_links") or {}).get(field)
    if isinstance(link, Mapping):
        return _linked(link)
    if isinstance(link, list):
        refs = (_linked(v) for v in link if isinstance(v, Mapping))
        return [ref for ref in refs if ref is not None]
    value = resource.get(field)
    if isinstance(value, Mapping):
        value = value.get("raw")
        if not isinstance(value, str):
            return None
    if isinstance(value, str):
        if not value:
            return None
        return date_of(value) if kind == "Date" else value
    if value is None or isinstance(value, bool | int | float):
        return value
    raise ValueError(f"unreadable value of {field}: {type(value).__name__}")


def _allowed_value_name(value: Mapping[str, Any]) -> str | None:
    """The name of an allowed value: a resource carries it in the property
    its _type names (``name`` for every other kind), a link as its title."""
    key = _ALLOWED_VALUE_NAME_KEYS.get(str(value.get("_type")), "name")
    name = value.get(key) or value.get("title")
    return str(name) if name else None


def _allowed_resource(value: Mapping[str, Any]) -> Ref:
    return Ref(id=value.get("id"), name=_allowed_value_name(value))


def _allowed_link(value: Mapping[str, Any]) -> Ref:
    """A value the form links one by one: its ID from the href, its name from
    the title; one the API key can't see (the undisclosed URN, whose title
    explains it) as ``Ref(id=None, name=None)``, as a field's value."""
    if value.get("href") == UNDISCLOSED:
        return Ref(id=None, name=None)
    return Ref(id=id_of_href(value.get("href")), name=_allowed_value_name(value))


def _selectable(elements: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The items of a linked collection that a field can hold, each hierarchy
    item (a hierarchy's or a weighted item list's) labelled with its path
    ("Detector / Lens"), since two branches can hold the same label.

    OpenProject 15-18 send a hierarchy whole, depth first, after its root,
    which has neither label nor depth and which no work package can hold;
    the items below the root have depth 0 (flatten_tree_hash and
    HierarchyItemRepresenter, lib/api/v3/custom_fields/hierarchy)."""
    kept: list[Mapping[str, Any]] = []
    path: list[str] = []
    for item in elements:
        if item.get("_type") == "HierarchyItem":
            label, depth = item.get("label"), item.get("depth")
            if label is None and depth is None:
                continue
            path[depth or 0 :] = [str(label or "Unknown")]
            item = {**item, "label": " / ".join(path)}
        kept.append(item)
    return kept


def _allowed(
    field_schema: Mapping[str, Any], collection: Mapping[str, Any] | None
) -> tuple[list[AllowedValue], int] | None:
    """A field's allowed values and how many there are, or None when the
    form gives no list (any value): embedded, linked one by one, or linked as
    a collection that op-mcp read (``collection``); else plain values."""
    embedded = (field_schema.get("_embedded") or {}).get("allowedValues")
    if isinstance(embedded, list):
        return [_allowed_resource(v) for v in embedded], len(embedded)
    linked = (field_schema.get("_links") or {}).get("allowedValues")
    if isinstance(linked, list):
        return [_allowed_link(v) for v in linked], len(linked)
    if isinstance(linked, Mapping) and linked.get("href") and collection is not None:
        elements = (collection.get("_embedded") or {}).get("elements") or []
        kept = _selectable(elements)
        values: list[AllowedValue] = [_allowed_resource(v) for v in kept]
        left_out = len(elements) - len(kept)
        return values, collection.get("total", len(elements)) - left_out
    plain = field_schema.get("allowedValues")
    if isinstance(plain, list):
        return list(plain), len(plain)
    return None


# --- a type's custom fields (#56) -----------------------------------------------

# The notices of list_custom_fields.
VALUES_UNAVAILABLE = "values_unavailable"
VALUES_CUT = "values_cut"
SEARCH_INCOMPLETE = "search_incomplete"

# The kind of value of a custom field, by its type in a schema, on
# OpenProject 15-18 (CustomFieldInjector, lib/api/v3/utilities/
# custom_field_injector.rb); "[]" before it means several values.
_CUSTOM_FIELD_KINDS = {
    "String": "text",
    "Formattable": "long text",
    "Integer": "integer",
    "Float": "decimal",
    "Boolean": "boolean",
    "Date": "date",
    "DateTime": "date and time",
    "Link": "link",
    "CustomOption": "list",
    "User": "user",
    "Version": "version",
    "CustomField::Hierarchy::Item": "hierarchy item",  # weighted item lists too
    "CalculatedValue": "calculated value",
}


def is_restricted(field_schema: Mapping[str, Any]) -> bool:
    """Whether a custom field takes only values OpenProject lists: a schema
    places its value under ``_links``, as every recorded major does for a
    list, user or version field, and for no other (a hierarchy field too,
    LINK_FORMATS in CustomFieldInjector)."""
    return field_schema.get("location") == "_links"


def custom_fields_of(schema: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    """The custom fields of a work package schema or a form's, by key, in the
    order OpenProject sends them."""
    return {
        key: field
        for key, field in schema.items()
        if _CUSTOM_FIELD_KEY.fullmatch(key) and _is_form_field(key, field)
    }


def _matching(values: list[AllowedValue], text: str) -> list[AllowedValue]:
    """The values whose name holds ``text``, whatever its case; one named
    exactly so first, so that a cut never hides it."""
    wanted = text.casefold()

    def name(value: AllowedValue) -> str:
        return str((value.name or "") if isinstance(value, Ref) else value).casefold()

    found = [value for value in values if wanted in name(value)]
    return sorted(found, key=lambda value: name(value) != wanted)


def _custom_field(
    key: str,
    field: Mapping[str, Any],
    allowed: tuple[list[AllowedValue], int] | None,
) -> CustomField:
    kind = str(field["type"])
    values, total = allowed if allowed is not None else ([], None)
    single = kind.removeprefix("[]")
    return CustomField(
        key=key,
        name=field["name"],
        kind=_CUSTOM_FIELD_KINDS.get(single, single),
        multiple=kind != single,
        required=field["required"],
        writable=field["writable"],
        restricted=is_restricted(field),
        allowed_values=values[:ALLOWED_VALUES_LIMIT],
        allowed_total=total,
    )


def _unread_notice(keys: Sequence[str], why: str) -> Notice:
    return Notice(
        code=VALUES_UNAVAILABLE,
        field="items",
        message=f"The values that {', '.join(keys)} accept aren't available: "
        f"{why} For an existing work package this API key may edit, "
        "get_work_package_allowed_values may give them.",
    )


def custom_field_list(
    schema: Mapping[str, Any],
    form_schema: Mapping[str, Any],
    linked: Mapping[str, Mapping[str, Any]],
    *,
    project_id: int,
    work_package_type: WorkPackageType,
    may_create: bool,
    refused: AbstractSet[str] = frozenset(),
    field: str | None = None,
    value_contains: str | None = None,
) -> CustomFieldList:
    """The custom fields list_custom_fields found in ``schema``, the schema of
    project ``project_id``'s work packages of ``work_package_type``: all of
    them, or only ``field``. The values they accept, all of them or those
    whose name holds ``value_contains``, are in ``form_schema``, the form's
    for a new work package ({} when it wasn't read; ``may_create`` false when
    OpenProject refused it), and in ``linked``, the collections it links, read
    by the tool, by field; ``refused``: the fields whose collection
    OpenProject refused (403)."""
    items: list[CustomField] = []
    unsearched: list[str] = []
    for key, sent in custom_fields_of(schema).items():
        if field is not None and key != field:
            continue
        allowed = None
        if is_restricted(sent):
            allowed = _allowed(form_schema.get(key) or {}, linked.get(key))
        if allowed is not None and value_contains is not None:
            values, total = allowed
            if total > len(values):
                unsearched.append(key)
            found = _matching(values, value_contains)
            allowed = found, len(found)
        items.append(_custom_field(key, sent, allowed))

    notices = []
    unread = [i.key for i in items if i.restricted and i.allowed_total is None]
    if unread and not may_create:
        notices.append(
            _unread_notice(
                unread,
                "OpenProject gives them only to someone who may create work "
                "packages in the project, and this API key may not.",
            )
        )
    else:
        for keys, why in (
            (
                [key for key in unread if key in refused],
                "OpenProject doesn't let this API key read them.",
            ),
            (
                [key for key in unread if key not in refused],
                "op-mcp couldn't read them.",
            ),
        ):
            if keys:
                notices.append(_unread_notice(keys, why))
    cut = [i.key for i in items if (i.allowed_total or 0) > len(i.allowed_values)]
    if cut:
        what, then = (
            ("values", "To find another, call this tool again with field and")
            if value_contains is None
            else ("matching values", "To find another, give a longer text in")
        )
        example = " (part of its name)" if value_contains is None else ""
        notices.append(
            Notice(
                code=VALUES_CUT,
                field="items",
                message=f"Only the first {ALLOWED_VALUES_LIMIT} {what} are listed "
                f"for {', '.join(cut)}. {then} value_contains{example}.",
            )
        )
    if unsearched:
        notices.append(
            Notice(
                code=SEARCH_INCOMPLETE,
                field="value_contains",
                message=f"{', '.join(unsearched)} accept more values than "
                "OpenProject sends at once, so only part of them was searched. "
                "list_memberships lists all the project's people.",
            )
        )
    return CustomFieldList(
        project_id=project_id,
        type=Ref(id=work_package_type["id"], name=work_package_type["name"]),
        field=field,
        value_contains=value_contains,
        items=items,
        page=page_of_list(items),
        notices=notices,
    )


def _allowed_field(
    field: str,
    field_schema: Mapping[str, Any],
    *,
    current: Mapping[str, Any] | None,
    payload: Mapping[str, Any],
    collection: Mapping[str, Any] | None,
) -> AllowedField:
    kind = field_schema.get("type")
    # The form payload only carries writable fields; a field missing from it
    # is unchanged, not unset.
    in_payload = field in (payload.get("_links") or {}) or field in payload
    if current is not None:
        now = field_value(current, field, kind)
        changed = in_payload and differs(current, payload, field)
        proposed = field_value(payload, field, kind) if changed else now
    else:
        now, changed = None, False
        proposed = field_value(payload, field, kind)
    allowed = _allowed(field_schema, collection)
    values, total = allowed if allowed is not None else ([], None)
    return AllowedField(
        field=field,
        name=field_schema["name"],
        writable=field_schema["writable"],
        current=now,
        proposed=proposed,
        changed=changed,
        allowed_values=values[:ALLOWED_VALUES_LIMIT],
        allowed_total=total if values or total is None else 0,
    )


def _errors(field: str, error: Mapping[str, Any]) -> list[FieldError]:
    """The errors of one field, an error object or MultipleErrors (each of
    its errors in turn)."""
    subs = (error.get("_embedded") or {}).get("errors") or []
    if subs:
        return [found for sub in subs for found in _errors(field, sub)]
    details = (error.get("_embedded") or {}).get("details") or {}
    return [
        FieldError(
            field=field,
            attribute=details.get("attribute") or None,
            message=error.get("message") or None,
        )
    ]


def _is_form_field(key: str, value: Any) -> bool:
    """Whether an entry of a form's schema is a field: an object with a type,
    not one of the schema's own entries (``_links``, ``_dependencies``)."""
    return isinstance(value, Mapping) and "type" in value and not key.startswith("_")


def _unknown_fields(unknown: Sequence[str], schema: Mapping[str, Any]) -> Notice:
    known = sorted(key for key, value in schema.items() if _is_form_field(key, value))
    return Notice(
        code=UNKNOWN_FIELD,
        field="fields",
        message=f"Unknown field(s): {', '.join(unknown)}. Available: "
        f"{', '.join(known)}",
    )


def allowed_values_report(
    form: Mapping[str, Any],
    *,
    current: Mapping[str, Any] | None,
    requested: Sequence[str],
    linked: Mapping[str, Mapping[str, Any]],
    work_package_id: int | None,
    project_id: int | None,
    type_id: int | None,
    status_id: int | None,
) -> AllowedValuesReport:
    """What get_work_package_allowed_values found in ``form``: work package
    ``work_package_id``'s edit form, ``current`` the work package as it is,
    or, without one, the create form of a new work package in project
    ``project_id`` (with a work package, ``project_id`` is the project to
    move it to). ``linked``: the collections of allowed values the form
    links, read by the tool, by field."""
    embedded = form.get("_embedded") or {}
    schema = embedded.get("schema") or {}
    payload = embedded.get("payload") or {}

    fields, unknown = [], []
    for asked in requested:
        field = allowed_field(asked, schema)
        field_schema = schema.get(field)
        # The schema's own entries (_links, _dependencies) are no fields
        # (#277 area 7, decision 4).
        if not isinstance(field_schema, Mapping) or not _is_form_field(
            field, field_schema
        ):
            unknown.append(field)
            continue
        fields.append(
            _allowed_field(
                field,
                field_schema,
                current=current,
                payload=payload,
                collection=linked.get(field),
            )
        )

    errors = dict(embedded.get("validationErrors") or {})
    if work_package_id is None:
        # A create-form preview has no subject yet; that error is noise.
        errors.pop("subject", None)
    new = work_package_id is None
    return AllowedValuesReport(
        work_package_id=work_package_id,
        project_id=project_id if new else None,
        fields=fields,
        validation_errors=[
            found
            for field, error in errors.items()
            for found in _errors(field, error if isinstance(error, Mapping) else {})
        ],
        notices=[_unknown_fields(unknown, schema)] if unknown else [],
        proposed_type_id=type_id,
        proposed_status_id=status_id,
        proposed_project_id=None if new else project_id,
    )


# --- the work-package writes (#277 area 8) -------------------------------------
#
# A written work package maps as get_work_package's does (``work_package``),
# strictly: OpenProject 15-18 answer a create and an update with the work
# package in full, its type, status, priority and project embedded (every
# recorded answer). Beside it go what the call set and what OpenProject did on
# its own, as the text has always reported them (#174, #175, #176, #350).

# The writes' notice codes (CreatedWorkPackage.notices, UpdatedWorkPackage's,
# WorkPackageComment's).
MILESTONE_DATE = "milestone_date"
DATES_FROM_PARENT = "dates_from_parent"
STATUS_NOT_SET = "status_not_set"
SCHEDULE_MODE_NOT_APPLIED = "schedule_mode_not_applied"
PERCENTAGE_DONE_READ_ONLY = "percentage_done_read_only"
INTERNAL_IGNORED = "internal_ignored"

DATES_FROM_PARENT_NOTICE = Notice(
    code=DATES_FROM_PARENT,
    field="parent_id",
    message="A new child without dates gets its parent's dates; change them "
    "with update_work_package if they don't fit.",
)
PERCENTAGE_DONE_SKIPPED = Notice(
    code=PERCENTAGE_DONE_READ_ONLY,
    field="percentage_done",
    message="percentage_done is read-only on this instance and was skipped; "
    "the other fields were updated.",
)

# The date fields of a work package: a milestone's one date, set through
# start_date or due_date (#174), or a start and a due date.
_DATE_KEYS: dict[str, tuple[str, ...]] = {
    "startDate": ("startDate",),
    "dueDate": ("dueDate",),
}
_MILESTONE_DATE_KEYS: dict[str, tuple[str, ...]] = {"date": ("startDate", "dueDate")}


def _date_keys(wp: Mapping[str, Any]) -> dict[str, tuple[str, ...]]:
    return _MILESTONE_DATE_KEYS if is_milestone(wp) else _DATE_KEYS


def _href_tail(href: Any) -> str:
    """The last segment of an href, as the text prints a link's ID."""
    return str(href).rstrip("/").split("/")[-1] if href else ""


def _shown(value: str) -> str | None:
    """Text as a custom field's value: None when it has nothing but
    whitespace, which the text shows as empty."""
    return value if value.split() else None


def custom_field_value(wp: Mapping[str, Any], key: str) -> str | None:
    """A custom field's value as CustomFieldValue publishes it: a link as its
    title and ID, "Ada Lovelace (ID: 5)" ("Unknown" for no title), several joined
    with ", " (a multi-value field, under ``_links`` as a list); text, plain
    or formatted ({"raw": ...}), as its raw text, whole; a boolean as Yes or
    No, a number as written. None when it is empty, or for an object that
    holds no text.

    A multi-value custom field (list, user, version, hierarchy) is a list of
    links under ``_links``, and a long-text one is formattable: seen on
    17.9.8, and the same in the 15.5.1, 16.6.10, 17.9.10 and 18.0.1 source
    (API::V3::Utilities::CustomFieldInjector).
    """
    link = (wp.get("_links") or {}).get(key)
    if isinstance(link, Mapping):
        if not link.get("href"):
            return None
        return f"{link.get('title') or 'Unknown'} (ID: {_href_tail(link['href'])})"
    if isinstance(link, list):
        shown = [
            f"{v.get('title') or 'Unknown'} (ID: {_href_tail(v['href'])})"
            for v in link
            if isinstance(v, Mapping) and v.get("href")
        ]
        return ", ".join(shown) or None
    value = wp.get(key)
    if isinstance(value, Mapping):
        value = value.get("raw")
        if not isinstance(value, str):
            return None
    if isinstance(value, str):
        return _shown(value)
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return None if value is None else str(value)


def custom_fields_set(
    wp: Mapping[str, Any], data: Mapping[str, Any]
) -> list[CustomFieldValue]:
    """The custom fields the call set (``customFieldN`` keys of ``data``), by
    key, as OpenProject stored them."""
    return [
        CustomFieldValue(key=key, name=None, value=custom_field_value(wp, key))
        for key in sorted(k for k in data if k.startswith("customField"))
    ]


# A custom field's key. A work package's _links also has customFields on
# 15-17: the project's custom fields settings page, no field.
_CUSTOM_FIELD_KEY = re.compile(r"customField\d+")


def _custom_field_keys(wp: Mapping[str, Any]) -> set[str]:
    """The custom fields a work package shows, by key: a plain value as an
    attribute, a linked one (list, user, version) under ``_links``."""
    keys = {*wp, *(wp.get("_links") or {})}
    return {key for key in keys if _CUSTOM_FIELD_KEY.fullmatch(key)}


def _link_changed(
    before: Mapping[str, Any], after: Mapping[str, Any], link: str
) -> bool:
    """Whether a work package's ``link`` (project, type) differs after an
    update."""
    old, new = before.get("_links") or {}, after.get("_links") or {}
    return _hrefs(old.get(link)) != _hrefs(new.get(link))


def dropped_custom_fields(
    before: Mapping[str, Any], after: Mapping[str, Any], requested: set[str]
) -> list[str]:
    """The custom fields an update dropped, by key, in the order of their
    numbers: those that had a value before and that the answer leaves out,
    but for the ones the call set (``requested``), which custom_fields_set
    reports. Only an update that changed the project or the type drops one.

    A move to a project, or a type change to a type, that doesn't use a
    custom field leaves its key out of the answer, and of every read after:
    it isn't sent as null (15-18, #571). What became of the value differs
    (``updated_work_package``, #568).
    """
    if not isinstance(before, Mapping) or not isinstance(after, Mapping):
        return []
    if not (
        _link_changed(before, after, "project") or _link_changed(before, after, "type")
    ):
        return []
    gone = _custom_field_keys(before) - _custom_field_keys(after) - requested
    return sorted(
        (key for key in gone if custom_field_value(before, key) is not None),
        key=lambda key: int(key.removeprefix("customField")),
    )


def custom_field_names(
    schema: Mapping[str, Any], keys: Sequence[str]
) -> dict[str, str]:
    """The names a work package schema gives the custom fields ``keys``
    (each field's ``name``), for those it has."""
    names = {}
    for key in keys:
        field = schema.get(key)
        name = field.get("name") if isinstance(field, Mapping) else None
        if isinstance(name, str) and name:
            names[key] = name
    return names


def _dropped_fields(
    before: Mapping[str, Any], keys: Sequence[str], names: Mapping[str, str]
) -> list[DroppedCustomField]:
    """The custom fields ``keys`` an update dropped, with their names and
    their values before it."""
    dropped = []
    for key in keys:
        value = custom_field_value(before, key)
        if value is not None:
            dropped.append(
                DroppedCustomField(key=key, name=names.get(key), value=value)
            )
    return dropped


def _link_value(links: Mapping[str, Any], field: str) -> FieldValue:
    """A link field's value in ``changes``: a link as a reference (None
    without an href), a list of links as a list of them."""
    link = links.get(field)
    if isinstance(link, list):
        refs = (ref_of_link(v) for v in link if isinstance(v, Mapping))
        return [ref for ref in refs if ref is not None]
    if isinstance(link, Mapping):
        return ref_of_link(link)
    return None


def _plain_value(field: str, value: Any) -> FieldValue:
    """A plain field's value in ``changes``: a date as a date, anything else
    as OpenProject sends it."""
    if field in ("startDate", "dueDate", "date") and isinstance(value, str):
        return date_of(value)
    if value is None or isinstance(value, bool | int | float | str):
        return value
    raise ValueError(f"unreadable value of {field}: {type(value).__name__}")


# The name a change publishes for each field OpenProject names otherwise:
# the work package's own field names, snake_case, with one name for the
# versions on every major (#277 area 8, decision 1). The others (status,
# type, ..., date, description) are the same in both.
_PUBLISHED_NAMES = {
    "version": "versions",
    "targetVersions": "versions",
    "observedInVersions": "observed_in_versions",
    "startDate": "start_date",
    "dueDate": "due_date",
    "percentageDone": "percentage_done",
    "scheduleManually": "schedule_manually",
}


def _field_change(api_name: str, before: FieldValue, after: FieldValue) -> FieldChange:
    """A change of the field OpenProject names ``api_name``, published, and
    printed, under op-mcp's name for it."""
    return FieldChange(
        field=_PUBLISHED_NAMES.get(api_name, api_name), before=before, after=after
    )


# Links OpenProject may fill in on create without being asked, with the
# create data key that would ask for each. Status and priority are always
# the defaults when not given, and the work package shows them anyway.
_CREATE_DEFAULT_LINKS = {
    "assignee": "assignee_id",
    "responsible": None,
    "category": "category_id",
}


def created_changes(
    wp: Mapping[str, Any], data: Mapping[str, Any]
) -> list[FieldChange]:
    """Fields OpenProject filled in on a new work package that the call
    didn't set (``before`` null): a child created without dates gets its
    parent's dates (15-18), a type with a description template fills in the
    description."""
    asked = set(data)
    links = wp.get("_links") or {}
    changes = []
    for field, keys in _date_keys(wp).items():
        if wp.get(field) and not set(keys) & asked:
            changes.append(_field_change(field, None, _plain_value(field, wp[field])))
    for field, key in _CREATE_DEFAULT_LINKS.items():
        value = _link_value(links, field)
        if value and key not in asked:
            changes.append(_field_change(field, None, value))
    versions = version_refs(links)
    if "version_id" not in asked and versions:
        # versions on every major, whichever links OpenProject sent.
        changes.append(_field_change("version", None, versions))
    description = wp.get("description")
    raw = description.get("raw") if isinstance(description, Mapping) else description
    if raw and "description" not in asked:
        changes.append(_field_change("description", None, str(raw)))
    return changes


# Fields compared before and after an update, with the update_work_package
# data key that asks for a change to each.
_TRACKED_LINK_FIELDS = {
    "status": "status_id",
    "type": "type_id",
    "priority": "priority_id",
    "assignee": "assignee_id",
    "responsible": None,
    # A move to another project relinks the category to the target's of the
    # same name, or empties it, without a warning (15-18, #571).
    "category": "category_id",
    "version": "version_id",
    # OpenProject 17.7+ also has a list of target versions; from 17.8 it
    # replaces `version` while the work_package_multiple_versions setting is
    # on, its default (#161, #350).
    "targetVersions": "version_id",
    # On a project move, 17.9+ also drops the observed-in versions the new
    # project can't use (WorkPackages::SetAttributesService). No parameter
    # sets them, so any change is unrequested (#350).
    "observedInVersions": None,
    "project": "project_id",
    "parent": "parent_id",
}
_TRACKED_PLAIN_FIELDS: dict[str, tuple[str, ...]] = {
    "startDate": ("startDate",),
    "dueDate": ("dueDate",),
    # A milestone's single date (#174), set through start_date/due_date.
    "date": ("startDate", "dueDate"),
    "percentageDone": ("percentage_done",),
    "scheduleManually": ("schedule_manually",),
}


def _version_links(links: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The version links, each version once (``version_refs``' rule)."""
    seen: set[str] = set()
    found = []
    for link in [links.get("version"), *(links.get("targetVersions") or [])]:
        if isinstance(link, Mapping) and link.get("href") and link["href"] not in seen:
            seen.add(link["href"])
            found.append(link)
    return found


def updated_changes(
    before: Mapping[str, Any], after: Mapping[str, Any], requested: set[str]
) -> list[FieldChange]:
    """Fields that differ between before and after although the call didn't
    set them (``requested``: the update data keys it sent).

    OpenProject applies side effects on update: a type change can reset the
    status, a status change can recompute % complete, a date change can shift
    the other date. A link is compared on its targets, a list of links
    without its order.
    """
    if not isinstance(before, Mapping) or not isinstance(after, Mapping):
        return []
    changes = []
    before_links = before.get("_links") or {}
    after_links = after.get("_links") or {}
    old: FieldValue
    new: FieldValue
    for field, key in _TRACKED_LINK_FIELDS.items():
        if key in requested or field not in after_links:
            continue
        if field == "version" and "targetVersions" in after_links:
            continue  # reported once, with targetVersions (#350)
        if field in ("version", "targetVersions"):
            # OpenProject 17.7, and 17.8+ with the multiple-versions setting
            # off, send both links: each version counts once (#350).
            old_links: Any = _version_links(before_links)
            new_links: Any = _version_links(after_links)
            old, new = version_refs(before_links), version_refs(after_links)
        else:
            old_links, new_links = before_links.get(field), after_links.get(field)
            old = _link_value(before_links, field)
            new = _link_value(after_links, field)
        if _hrefs(old_links) != _hrefs(new_links):
            changes.append(_field_change(field, old, new))
    for field, keys in _TRACKED_PLAIN_FIELDS.items():
        if requested.intersection(keys) or field not in after:
            continue
        if before.get(field) != after.get(field):
            changes.append(
                _field_change(
                    field,
                    _plain_value(field, before.get(field)),
                    _plain_value(field, after.get(field)),
                )
            )
    return changes


def milestone_notice(wp: Mapping[str, Any], data: Mapping[str, Any]) -> Notice | None:
    """What became of start_date/due_date on a milestone, or None (#174).

    A milestone has one date. On create, OpenProject (15-18) stores the due
    date, or else the start date, as that date; on update it accepts them
    only as the same day.
    """
    sent = [
        (name, key)
        for name, key in (("start_date", "startDate"), ("due_date", "dueDate"))
        if key in data
    ]
    if not sent or not is_milestone(wp):
        return None
    stored = wp.get("date")
    given = ", ".join(f"{name} {data[key] or '(cleared)'}" for name, key in sent)
    message = (
        f"This is a milestone: it has a single date, not a start and a due "
        f"date. From {given}, OpenProject stored the date {stored or '(none)'}."
    )
    dropped = [
        f"{name} {data[key]}" for name, key in sent if data[key] and data[key] != stored
    ]
    if dropped:
        message += f" Not kept: {', '.join(dropped)}."
    return Notice(code=MILESTONE_DATE, field=None, message=message)


def schedule_mode_notice(
    wp: Mapping[str, Any], data: Mapping[str, Any]
) -> Notice | None:
    """When the requested scheduling mode was not applied, or None (#174).

    OpenProject 15+ answers 200 to schedule_manually=false but keeps a work
    package without predecessors or children in manual scheduling
    (SetScheduleService#reschedule; checked on 17.9.8, and in the 15.5.1 and
    16.6.10 source; 14 has no such rule).
    """
    wanted = data.get("schedule_manually")
    stored = wp.get("scheduleManually")
    if wanted is None or stored is None or bool(stored) == bool(wanted):
        return None
    if wanted:
        message = (
            "schedule_manually=true was not applied: OpenProject kept "
            "automatic scheduling."
        )
    else:
        message = (
            "schedule_manually=false was not applied: OpenProject kept manual "
            "scheduling. On OpenProject 15 and later, only a work package with "
            "predecessors or children is scheduled automatically."
        )
    return Notice(
        code=SCHEDULE_MODE_NOT_APPLIED, field="schedule_manually", message=message
    )


def status_not_set(message: str) -> Notice:
    """The notice of a work package created, but not in the status asked for
    (#143): ``message`` says why."""
    return Notice(code=STATUS_NOT_SET, field="status_id", message=message)


def created_work_package(
    wp: WorkPackage,
    data: Mapping[str, Any],
    *,
    rescheduled: Rescheduling | None,
    status_notice: Notice | None = None,
) -> CreatedWorkPackage:
    """The work package create_work_package created, ``data`` what the call
    sent (the create data keys), ``rescheduled`` what OpenProject moved, and
    ``status_notice`` why the status asked for wasn't set."""
    changes = created_changes(wp, data)
    notices = [milestone_notice(wp, data)]
    if "parent_id" in data and any(
        change.field in ("start_date", "due_date", "date") for change in changes
    ):
        notices.append(DATES_FROM_PARENT_NOTICE)
    notices.append(status_notice)
    return CreatedWorkPackage(
        **work_package(wp).model_dump(),
        custom_fields_set=custom_fields_set(wp, data),
        changes=changes,
        rescheduled=rescheduled,
        notices=[notice for notice in notices if notice is not None],
    )


def updated_work_package(
    before: Mapping[str, Any],
    after: WorkPackage,
    data: Mapping[str, Any],
    requested: set[str],
    *,
    rescheduled: Rescheduling | None,
    percentage_done_skipped: bool = False,
    custom_field_names: Mapping[str, str] | None = None,
) -> UpdatedWorkPackage:
    """The work package update_work_package changed: ``after`` as
    OpenProject answered, ``before`` as it was, ``data`` what the update sent
    (without percentage_done when it was skipped as read-only) and
    ``requested`` every key the call asked for. ``custom_field_names`` names
    the custom fields the update dropped (``dropped_custom_fields``), by
    key."""
    notices = [milestone_notice(after, data), schedule_mode_notice(after, data)]
    if percentage_done_skipped:
        notices.append(PERCENTAGE_DONE_SKIPPED)
    # A move alone hides a custom field the target doesn't use: OpenProject
    # keeps its value. A type change, with a move or not, deletes the values
    # of the fields the new type doesn't use (WorkPackages::UpdateService,
    # reset_custom_values!; read in the 15.5.1 and 18.0.1 source, #568).
    dropped = _dropped_fields(
        before,
        dropped_custom_fields(before, after, requested),
        custom_field_names or {},
    )
    type_changed = _link_changed(before, after, "type")
    return UpdatedWorkPackage(
        **work_package(after).model_dump(),
        custom_fields_set=custom_fields_set(after, data),
        changes=updated_changes(before, after, requested),
        custom_fields_hidden=[] if type_changed else dropped,
        custom_fields_removed=dropped if type_changed else [],
        rescheduled=rescheduled,
        notices=[notice for notice in notices if notice is not None],
    )


def deleted_work_package(
    work_package_id: int, deleted: Deletion, rescheduled: Rescheduling | None
) -> DeletedWorkPackage:
    """The work package delete_work_package deleted, with what went with it
    (services.deletion) and what OpenProject rescheduled."""
    return DeletedWorkPackage(
        id=work_package_id,
        deleted=deleted,
        rescheduled=rescheduled,  # type: ignore[arg-type]  # None: refused
    )


def work_package_comment(
    item: Activity,
    work_package_id: int,
    names: Mapping[int, str],
    *,
    comment: str,
    internal: bool,
) -> WorkPackageComment:
    """The comment add_work_package_comment posted on work package
    ``work_package_id``, read as an activity (``activity``), with the notice
    when internal=true was asked for and OpenProject stored it publicly:
    before 16.1, which the tool refuses where it can tell (#349).

    ``comment`` is the text the call posted: it stands in for the comment
    only where the answer's comment has no raw text, which OpenProject 15-18
    always send, as the tool's answer always did."""
    posted = activity(item, names).model_dump()
    sent = item.get("comment")
    if not (isinstance(sent, Mapping) and "raw" in sent):
        posted["comment"] = comment or None
    notices = []
    if internal and not posted["internal"]:
        since = ".".join(map(str, compat.INTERNAL_COMMENTS))
        notices.append(
            Notice(
                code=INTERNAL_IGNORED,
                field="internal",
                message="The comment was posted publicly: OpenProject didn't "
                "store it as internal (internal comments need OpenProject "
                f"{since} or later), so everyone who can see the work package "
                "can read it.",
            )
        )
    return WorkPackageComment(
        **posted, work_package_id=work_package_id, notices=notices
    )


def updated_work_package_comment(
    item: Activity,
    work_package_id: int,
    names: Mapping[int, str],
    *,
    previous_comment: str,
) -> UpdatedWorkPackageComment:
    """The comment update_work_package_comment edited on work package
    ``work_package_id``, from OpenProject's answer, read as an activity
    (``activity``), with the text it replaced (#59)."""
    return UpdatedWorkPackageComment(
        **activity(item, names).model_dump(),
        work_package_id=work_package_id,
        previous_comment=previous_comment,
    )
