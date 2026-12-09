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
the name. Nothing else of it is kept: whether a listed work package's status
is closed comes from the status's name (presentation/work_packages.py), as
1.x's lists read it for a linked status. 1.x's lists took an embedded
status's isClosed instead, but no list collection of OpenProject 15-18
embeds one (every recorded collection, the sprint and backlog ones
included), so no real answer's text differs. A work
package's assignee and parent are always read from their links: a link
without an href is none (OpenProject marks "unassigned" and "top-level" so,
and a parent the API key can't see too).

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
"""

import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any, Literal

from openproject_mcp.api.types import (
    Activity,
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
from openproject_mcp.results.work_packages import (
    AllowedField,
    AllowedValue,
    AllowedValuesReport,
    FieldError,
    FieldValue,
    ProjectRef,
    WorkPackageActivity,
    WorkPackageActivityList,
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


def _item_fields(wp: Mapping[str, Any]) -> dict[str, Any]:
    links = wp.get("_links") or {}
    start, due = _dates(wp)
    return {
        "id": wp["id"],
        "display_id": display_id(wp),
        "subject": wp["subject"],
        "type": _named(wp, "type"),
        "status": _named(wp, "status"),
        "priority": _named(wp, "priority"),
        "assignee": ref_of_link(links.get("assignee")),
        "parent": ref_of_link(links.get("parent")),
        "start_date": start,
        "due_date": due,
        "is_milestone": is_milestone(wp),
        "percentage_done": wp.get("percentageDone"),
    }


def work_package_item(wp: WorkPackage) -> WorkPackageItem:
    """A work package, as a list shows it."""
    return WorkPackageItem(**_item_fields(wp))


# Which days list_work_packages counts: since the due date (overdue_only),
# until it (due_within_days), or none.
Days = Literal["overdue", "left"] | None


def listed_work_package(
    wp: WorkPackage, *, days: Days = None, today: date | None = None
) -> WorkPackageListItem:
    """A work package, as list_work_packages shows it: with ``days``, the
    days since its due date ("overdue") or until it ("left"), counted from
    ``today``, when it has one."""
    fields = _item_fields(wp)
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
    days: Days = None,
    today: date | None = None,
    notices: Sequence[Notice] = (),
) -> WorkPackageList:
    """The page of work packages list_work_packages read (``page``: from
    ``page_of_window``, or ``page_of_matching_window`` when op-mcp applied a
    condition itself)."""
    return WorkPackageList(
        items=[listed_work_package(wp, days=days, today=today) for wp in work_packages],
        page=page,
        notices=list(notices),
    )


def _elements(result: Collection[WorkPackage]) -> list[WorkPackage]:
    return list((result.get("_embedded") or {}).get("elements") or [])


def work_package_search_list(
    result: Collection[WorkPackage],
    offset: int,
    *,
    query: str,
    project_id: int | None,
    active_only: bool,
) -> WorkPackageSearchList:
    """The page search_work_packages read from ``offset`` (``fetch_window``),
    with the call's query, project and open-only flag (#277 area 5,
    decision 4 (a))."""
    return WorkPackageSearchList(
        items=[work_package_item(wp) for wp in _elements(result)],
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
        priority=fields["priority"],
        project=_project(wp),  # type: ignore[arg-type]  # None: refused
        assignee=fields["assignee"],
        parent=fields["parent"],
        versions=version_refs(links),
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
        values: list[AllowedValue] = [_allowed_resource(v) for v in elements]
        return values, collection.get("total", len(values))
    plain = field_schema.get("allowedValues")
    if isinstance(plain, list):
        return list(plain), len(plain)
    return None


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
