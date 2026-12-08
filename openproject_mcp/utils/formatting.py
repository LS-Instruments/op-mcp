"""Response formatting utilities for consistent output across all tools."""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from openproject_mcp.mapping import id_of_href

# Shared with the renderers; defined in presentation, where they stay when this
# module goes (ADR 0002, part 2).
from openproject_mcp.presentation.common import display_value as display_value
from openproject_mcp.presentation.common import one_line as one_line
from openproject_mcp.presentation.common import yes_no as yes_no


def assignee_label(links: Mapping[str, Any]) -> str:
    """Assignee name from a work package's _links, or "Unassigned".

    OpenProject marks an unassigned work package with an assignee link whose
    href is null, so a present link alone doesn't mean someone is assigned (#77).
    """
    assignee = links.get("assignee") or {}
    if not assignee.get("href"):
        return "Unassigned"
    return assignee.get("title") or "Unknown"


def version_links(links: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """A work package's version links, from its ``_links``, each version once.

    Up to OpenProject 17.6 it is the ``version`` link. 17.7 adds
    ``targetVersions``, a list, next to it; from 17.8 the list replaces
    ``version`` while the work_package_multiple_versions setting is on, its
    default, and with the setting off ``version`` repeats the first of the
    list (#161, #350).
    """
    seen: set[str] = set()
    result = []
    for link in [links.get("version"), *(links.get("targetVersions") or [])]:
        if isinstance(link, Mapping) and link.get("href") and link["href"] not in seen:
            seen.add(link["href"])
            result.append(link)
    return result


def is_milestone(wp: Mapping[str, Any]) -> bool:
    """Whether a work package is a milestone.

    A milestone has a single ``date`` instead of ``startDate``/``dueDate``
    (OpenProject 15-18 render one or the other); the embedded type says so
    too, when it is embedded.
    """
    if "date" in wp and "startDate" not in wp and "dueDate" not in wp:
        return True
    work_type = (wp.get("_embedded") or {}).get("type") or {}
    return bool(work_type.get("isMilestone"))


def due_date(wp: Mapping[str, Any]) -> str | None:
    """The day a work package is due: a milestone's single ``date``, otherwise
    its ``dueDate``; None when unset (OpenProject sends null, #91)."""
    value = wp.get("date") if is_milestone(wp) else wp.get("dueDate")
    return str(value) if value else None


def date_fields(wp: Mapping[str, Any]) -> list[tuple[str, str, Any]]:
    """(label, API field, value) of the dates a work package has.

    A milestone has one date, shown as "Date"; other work packages have a
    start and a due date.
    """
    if is_milestone(wp):
        return [("Date", "date", wp.get("date"))]
    return [
        ("Start Date", "startDate", wp.get("startDate")),
        ("Due Date", "dueDate", wp.get("dueDate")),
    ]


def progress_label(done: Any) -> str:
    """% complete as text: "N%", or "not set" when OpenProject sends null.

    OpenProject leaves ``percentageDone`` null until someone sets progress
    (on 15+ that is the default for a new work package); say so rather than
    showing "None%".
    """
    return "not set" if done is None else f"{done}%"


def scheduling_mode(wp: Mapping[str, Any]) -> str | None:
    """The scheduling mode (``scheduleManually``) as text, or None if not shown.

    Manual: the dates stay as set, but OpenProject may switch the work package to
    automatic when it gets a predecessor. Automatic: its
    dates follow its predecessors and, for a parent, its children.
    """
    manual = wp.get("scheduleManually")
    if manual is None:
        return None
    if manual:
        return "manual (its dates stay as set; OpenProject may switch it to automatic when it gets a predecessor)"
    return "automatic (its dates follow its predecessors and children)"


def found_work_packages(total: int, at_least: bool = False) -> str:
    """The count every work package list's header gives: "Found N work
    package(s)", N the size of the whole result, not of the page shown (#233).

    Args:
        total: Work packages that match, as OpenProject reports them
        at_least: ``total`` is a lower bound (not every row was checked)
    """
    return f"Found {'at least ' if at_least else ''}{total} work package(s)"


# The sprint lists' text (list_sprint_work_packages, list_backlog_work_packages),
# unchanged until their area moves to result models (#277 area 6); the other
# lists of work packages print through presentation/work_packages.py, which
# also gives each reference's ID and a listed work package's parent (#277
# area 5).
def format_work_package_list(
    work_packages: Sequence[Mapping[str, Any]],
    show_days_overdue: bool = False,
    show_days_until: bool = False,
    heading: str | None = None,
    total: int | None = None,
    at_least: bool = False,
) -> str:
    """Format work package list with embedded data and prominent status display.

    Args:
        work_packages: List of work package dictionaries from API
        show_days_overdue: If True, show how many days overdue each task is (for overdue filter)
        show_days_until: If True, show how many days until due (for due soon filter)
        heading: First line of the list, replacing the default
            "✅ Found N work package(s):", for a tool with a title of its own
            (one header, not two: #194)
        total: N in the default heading: the size of the whole result, of
            which work_packages may be one page (#233); default
            len(work_packages)
        at_least: ``total`` is a lower bound: "Found at least N"

    Returns:
        Formatted markdown string with enhanced status visibility. With no
        work packages: "No work packages found." when the whole result is
        empty, else (a page past the end) the heading alone, without rows;
        the caller's pagination footer says where the page is (#233).
    """
    if not work_packages:
        if not total:
            return "No work packages found."
        if heading is None:
            heading = f"✅ {found_work_packages(total, at_least)}"
        return f"{heading}\n"

    if heading is None:
        count = len(work_packages) if total is None else total
        heading = f"✅ {found_work_packages(count, at_least)}:"
    text = f"{heading}\n\n"
    for wp in work_packages:
        wp_id = wp.get("id", "N/A")
        # A subject, an assignee's name and a status, type or priority name
        # can hold a line break (OpenProject 15-18; only an administrator can
        # set the last three, outside the API): each is printed on one line,
        # so its next line can't read as another work package (#423).
        subject = wp.get("subject", "No title")
        if isinstance(subject, str):
            subject = one_line(subject)

        # Extract data from both _embedded and _links (OpenProject uses both)
        embedded = wp.get("_embedded", {})
        links = wp.get("_links", {})

        # Get status - try _embedded first, then _links as fallback
        status_data = embedded.get("status", {})
        if not status_data or not status_data.get("name"):
            # Fallback: try getting from _links
            status_link = links.get("status", {})
            status_name = one_line(str(status_link.get("title", "Unknown")))
            is_closed = "closed" in status_name.lower() or "done" in status_name.lower()
        else:
            status_name = one_line(str(status_data.get("name", "Unknown")))
            is_closed = status_data.get("isClosed", False)

        # Status emoji indicator
        if is_closed:
            status_emoji = "✅"
            status_label = f"{status_name} (CLOSED)"
        elif "progress" in status_name.lower():
            status_emoji = "🔄"
            status_label = status_name
        elif "blocked" in status_name.lower():
            status_emoji = "🚫"
            status_label = status_name
        elif "new" in status_name.lower() or "open" in status_name.lower():
            status_emoji = "📋"
            status_label = status_name
        else:
            status_emoji = "⚪"
            status_label = status_name

        # Main entry with prominent status
        text += f"### {status_emoji} #{wp_id}: {subject}\n"
        text += f"**Status**: {status_label}\n"

        # Type - try _embedded first, then _links
        type_data = embedded.get("type", {})
        if type_data and type_data.get("name"):
            text += f"  Type: {one_line(str(type_data.get('name')))}\n"
        elif "type" in links:
            type_name = one_line(str(links["type"].get("title", "Unknown")))
            text += f"  Type: {type_name}\n"

        # Priority - try _embedded first, then _links
        priority_data = embedded.get("priority", {})
        if priority_data and priority_data.get("name"):
            priority_name = priority_data.get("name", "Unknown")
        elif "priority" in links:
            priority_name = links["priority"].get("title", "Unknown")
        else:
            priority_name = None
        if isinstance(priority_name, str):
            priority_name = one_line(priority_name)

        if priority_name:
            # Add priority emoji
            if (
                "immediate" in priority_name.lower()
                or "urgent" in priority_name.lower()
            ):
                priority_display = f"🔴 {priority_name}"
            elif "high" in priority_name.lower():
                priority_display = f"🟠 {priority_name}"
            elif "low" in priority_name.lower():
                priority_display = f"🟢 {priority_name}"
            else:
                priority_display = priority_name
            text += f"  Priority: {priority_display}\n"

        text += f"  Assignee: {one_line(assignee_label(links))}\n"
        # Every entry, so a list filtered or sorted by progress shows the
        # values that matched (#237). The collection elements carry
        # percentageDone (null when unset) on 15-18: no extra request.
        text += f"  Progress: {progress_label(wp.get('percentageDone'))}\n"

        # Date fields with enhanced display for overdue/due soon. A milestone
        # has a single date, shown as "Date" (#174).
        if is_milestone(wp):
            due_label, due_date = "Date", wp.get("date")
        else:
            due_label, due_date = "Due", wp.get("dueDate")
            if wp.get("startDate"):
                text += f"  Start: {wp['startDate']}\n"
        if due_date:
            # Show days overdue if requested
            if show_days_overdue and "_days_overdue" in wp:
                days = wp["_days_overdue"]
                if days == 1:
                    text += f"  {due_label}: {due_date} ⚠️ **{days} day overdue**\n"
                else:
                    text += f"  {due_label}: {due_date} ⚠️ **{days} days overdue**\n"
            # Show days until if requested
            elif show_days_until and "_days_until" in wp:
                days = wp["_days_until"]
                if days == 0:
                    text += f"  {due_label}: {due_date} 🔴 **Due today!**\n"
                elif days == 1:
                    text += f"  {due_label}: {due_date} 🟠 **Due tomorrow**\n"
                else:
                    text += f"  {due_label}: {due_date} ⏰ **Due in {days} days**\n"
            else:
                text += f"  {due_label}: {due_date}\n"

        text += "\n"
    return text


# --- work-package reference lists, activities and allowed values ---------------

# The text of list_types, list_statuses, list_priorities,
# list_work_package_activities and get_work_package_allowed_values, unchanged
# until their area moves to result models (#277 area 7), and the value helpers
# that get_work_package_allowed_values and the work-package writes print with.

DESCRIPTION_EXCERPT = 200
DEFAULT_ALLOWED_VALUE_FIELDS = ["status", "type", "priority", "assignee", "version"]
ALLOWED_VALUES_LIMIT = 50


def excerpt(text: str, limit: int = DESCRIPTION_EXCERPT) -> str:
    """The text on one line, cut to ``limit`` characters."""
    flat = one_line(text)
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def href_id(href: str | None) -> str:
    return str(href).rstrip("/").split("/")[-1] if href else ""


def links_value(links: Iterable[Any]) -> str | None:
    """A list of links as "title (ID: n), ...", or None if it has none."""
    values = [
        f"{v.get('title') or '?'} (ID: {href_id(v['href'])})"
        for v in links
        if isinstance(v, dict) and v.get("href")
    ]
    return ", ".join(values) or None


def link_value(resource: Mapping[str, Any], field: str) -> str | None:
    """Display value of a field on a work package or form payload, or None if unset.

    A link prints as "title (ID: n)"; a list of links (``targetVersions``,
    OpenProject 17.7+, or a multi-value custom field) as its items. Text, plain
    or formatted ({"raw": ...}), prints on one line, cut by ``excerpt``: the
    rule depends on the value only, not on the field's kind (#350).

    A multi-value custom field (list, user, version, hierarchy) is a list of
    links under ``_links``, and a long-text one is formattable ({"raw": ...}):
    seen on 17.9.8, and the same in the 15.5.1, 16.6.10, 17.9.10 and 18.0.1
    source (API::V3::Utilities::CustomFieldInjector).
    """
    link = (resource.get("_links") or {}).get(field)
    if isinstance(link, dict):
        if not link.get("href"):
            return None
        return f"{link.get('title') or '?'} (ID: {href_id(link['href'])})"
    if isinstance(link, list):
        return links_value(link)
    value = resource.get(field)
    if isinstance(value, dict):
        # Formatted text; any other object has no display value.
        value = value.get("raw")
        if not isinstance(value, str):
            return None
    if isinstance(value, str):
        return excerpt(value) or None
    return None if value is None else display_value(value)


def hrefs(link: Any) -> list[str]:
    """The targets of a link or a list of links, sorted: a list's order is no change."""
    links = link if isinstance(link, list) else [link]
    return sorted(
        str(v["href"]) for v in links if isinstance(v, dict) and v.get("href")
    )


def differs(before: Mapping[str, Any], after: Mapping[str, Any], field: str) -> bool:
    """Whether a field differs between two work packages or form payloads.

    Decided on what the field holds, not on how it prints: a link or a list
    of links on its targets (``hrefs``, so a list's order is no change),
    formatted text on its raw text, anything else on its value. Text that
    differs only past the excerpt, or in its spacing, differs.
    """
    before_links = before.get("_links") or {}
    after_links = after.get("_links") or {}
    if field in before_links or field in after_links:
        return hrefs(before_links.get(field)) != hrefs(after_links.get(field))

    def value(resource: Mapping[str, Any]) -> Any:
        raw = resource.get(field)
        if isinstance(raw, dict):
            raw = raw.get("raw")
        return None if raw == "" else raw

    return bool(value(before) != value(after))


def describe_error(error: dict[str, Any]) -> list[str]:
    """Readable lines for an OpenProject error object (single or MultipleErrors)."""
    subs = (error.get("_embedded") or {}).get("errors") or []
    if subs:
        return [line for sub in subs for line in describe_error(sub)]
    message = error.get("message") or "Invalid value"
    attribute = ((error.get("_embedded") or {}).get("details") or {}).get("attribute")
    return [f"{message} (attribute: {attribute})" if attribute else message]


# Where an allowed value carries its name when not in "name", by its _type,
# on OpenProject 15-18 (#356).
ALLOWED_VALUE_NAME_KEYS = {
    "CustomOption": "value",  # list custom fields
    "WorkPackage": "subject",  # parent candidates
    "Budget": "subject",
    "HierarchyItem": "label",  # hierarchy and weighted item list custom fields
}


def allowed_value_name(value: Mapping[str, Any]) -> str | None:
    """The name of an allowed value, or None if it has none.

    A resource carries it in the property its _type names (``name`` for every
    other kind: users, groups, placeholder users, projects, versions, statuses,
    types, priorities, categories, sprints...); a link carries it as its title.
    """
    key = ALLOWED_VALUE_NAME_KEYS.get(str(value.get("_type")), "name")
    name = value.get(key) or value.get("title")
    return str(name) if name else None


def allowed_field(field: str, schema: Mapping[str, Any]) -> str:
    """The form field a requested field names: "version" is
    ``targetVersions`` where the form has no ``version`` (OpenProject 17.8+,
    by default; #161)."""
    if field == "version" and "version" not in schema:
        return "targetVersions"
    return field


def linked_allowed_values(field_schema: Mapping[str, Any]) -> str | None:
    """The href of the collection of a field's allowed values, which op-mcp
    reads (its first ``ALLOWED_VALUES_LIMIT``), or None when the form gives
    them itself or gives none."""
    embedded = (field_schema.get("_embedded") or {}).get("allowedValues")
    if isinstance(embedded, list):
        return None
    linked = (field_schema.get("_links") or {}).get("allowedValues")
    if isinstance(linked, dict) and linked.get("href"):
        href = str(linked["href"])
        return href + ("&" if "?" in href else "?") + f"pageSize={ALLOWED_VALUES_LIMIT}"
    return None


def allowed_values(
    field_schema: Mapping[str, Any], collection: Mapping[str, Any] | None
) -> tuple[list[tuple[str, str]], int] | None:
    """Allowed values of a schema field as ([(id, name)], total), or None if
    unrestricted. ``collection`` is what ``linked_allowed_values``' href
    answered, for a field whose values are linked."""
    embedded = (field_schema.get("_embedded") or {}).get("allowedValues")
    if isinstance(embedded, list):
        return [
            (str(v.get("id", "")), allowed_value_name(v) or "?") for v in embedded
        ], len(embedded)

    linked = (field_schema.get("_links") or {}).get("allowedValues")
    if isinstance(linked, list):
        return [
            (href_id(v.get("href")), allowed_value_name(v) or "?") for v in linked
        ], len(linked)
    if isinstance(linked, dict) and linked.get("href") and collection is not None:
        elements = (collection.get("_embedded") or {}).get("elements") or []
        values = [
            (str(v.get("id", "")), allowed_value_name(v) or "?") for v in elements
        ]
        return values, collection.get("total", len(values))

    plain = field_schema.get("allowedValues")
    if isinstance(plain, list):
        return [("", display_value(v)) for v in plain], len(plain)
    return None


def format_allowed_values(
    *,
    form: Mapping[str, Any],
    current: Mapping[str, Any] | None,
    requested: Sequence[str],
    linked: Mapping[str, Mapping[str, Any]],
    work_package_id: int | None,
    project_id: int | None,
    changes: Mapping[str, Any],
) -> str:
    """get_work_package_allowed_values' answer: work package
    ``work_package_id``'s edit form, ``current`` the work package as it is,
    or, without one, the create form of a new work package in project
    ``project_id``; ``changes`` the proposed changes (type_id, status_id,
    project_id); ``linked`` the collections of the requested fields' linked
    allowed values, by field."""
    if work_package_id is not None:
        text = f"✅ Allowed values for work package #{work_package_id}"
    else:
        text = f"✅ Allowed values for a new work package in project {project_id}"

    if changes:
        text += " with proposed changes: " + ", ".join(
            f"{k}={v}" for k, v in changes.items()
        )
    text += "\n(dry run, nothing was saved)\n\n"

    embedded = form.get("_embedded") or {}
    schema = embedded.get("schema") or {}
    payload = embedded.get("payload") or {}

    unknown = []
    for field in requested:
        field = allowed_field(field, schema)
        field_schema = schema.get(field)
        if not isinstance(field_schema, dict):
            unknown.append(field)
            continue

        label = field_schema.get("name") or field
        # The form payload only carries writable fields; a field missing
        # from it is unchanged, not unset.
        in_payload = field in (payload.get("_links") or {}) or field in payload
        # Each value, and each allowed value below, on one line: a name or a
        # subject can hold a line break (OpenProject 15-18), which would
        # start a line that reads as another field (#423).
        after = one_line(link_value(payload, field) or "") or "none"
        line = f"**{label}** (`{field}`)"
        if current is not None:
            before = one_line(link_value(current, field) or "") or "none"
            line += f": {before}"
            if in_payload and differs(current, payload, field):
                line += f" → **{after}** after the change"
                if field == "status":
                    # Observed on OpenProject 17: the allowed statuses are
                    # the transitions from the *saved* status.
                    line += (
                        " (allowed statuses below are the transitions from the "
                        "saved status; re-check after the update)"
                    )
        else:
            line += f": {after}"
        if field_schema.get("writable") is False:
            line += " (read-only)"
        text += line + "\n"

        allowed = allowed_values(field_schema, linked.get(field))
        if allowed is None:
            text += "  Allowed: any value\n"
            continue
        values, total = allowed
        if not values:
            text += "  Allowed: none\n"
            continue
        shown = values[:ALLOWED_VALUES_LIMIT]
        count = f"{len(shown)} of {total}" if total > len(shown) else str(len(shown))
        listed = ", ".join(
            f"{vid}: {one_line(name)}" if vid else one_line(name) for vid, name in shown
        )
        text += f"  Allowed ({count}): {listed}\n"

    if unknown:
        known = sorted(
            k
            for k, v in schema.items()
            if isinstance(v, dict) and "type" in v and not k.startswith("_")
        )
        text += f"\n⚠️ Unknown field(s): {', '.join(unknown)}. Available: {', '.join(known)}\n"

    errors = dict(embedded.get("validationErrors") or {})
    if work_package_id is None:
        # A create-form preview has no subject yet; that error is noise.
        errors.pop("subject", None)
    if errors:
        text += (
            "\n⚠️ Validation errors (an update with these changes would be rejected):\n"
        )
        for field, error in errors.items():
            for message in describe_error(error if isinstance(error, dict) else {}):
                text += f"  - {field}: {message}\n"
    elif changes:
        text += "\nNo validation errors: OpenProject would accept these changes.\n"

    return text


def format_type_list(types: Sequence[Mapping[str, Any]]) -> str:
    """list_types' answer."""
    if not types:
        return "No work package types found."

    text = "✅ **Available Work Package Types:**\n\n"
    for type_item in types:
        # A name on one line: it can hold a line break (#423).
        name = one_line(str(type_item.get("name", "Unnamed")))
        text += f"- **{name}** (ID: {type_item.get('id', 'N/A')})\n"
        if type_item.get("isDefault"):
            text += "  ✓ Default type\n"
        if type_item.get("isMilestone"):
            text += "  ✓ Milestone\n"

    return text


def format_status_list(statuses: Sequence[Mapping[str, Any]]) -> str:
    """list_statuses' answer."""
    if not statuses:
        return "No statuses found."

    text = "✅ **Available Work Package Statuses:**\n\n"
    for status in statuses:
        # A name on one line: it can hold a line break (#423).
        name = one_line(str(status.get("name", "Unnamed")))
        text += f"- **{name}** (ID: {status.get('id', 'N/A')})\n"
        text += f"  Position: {status.get('position', 'N/A')}\n"
        if status.get("isDefault"):
            text += "  ✓ Default status\n"
        if status.get("isClosed"):
            text += "  ✓ Closed status\n"

    return text


def format_priority_list(priorities: Sequence[Mapping[str, Any]]) -> str:
    """list_priorities' answer."""
    if not priorities:
        return "No priorities found."

    text = "✅ **Available Work Package Priorities:**\n\n"
    for priority in priorities:
        # A name on one line: it can hold a line break (#423).
        name = one_line(str(priority.get("name", "Unnamed")))
        text += f"- **{name}** (ID: {priority.get('id', 'N/A')})\n"
        text += f"  Position: {priority.get('position', 'N/A')}\n"
        if priority.get("isDefault"):
            text += "  ✓ Default priority\n"
        if priority.get("isActive"):
            text += "  ✓ Active\n"

    return text


def user_name(link: Mapping[str, Any], names: Mapping[int, str]) -> str:
    """Who made an activity: the user link's title, else the name looked up
    (``services.users.names``), else "Unknown" (no link, or a user the API
    key can't see)."""
    if link.get("title"):
        return str(link["title"])
    user_id = id_of_href(link.get("href"))
    return names.get(user_id, "Unknown") if user_id is not None else "Unknown"


def format_activities(
    activities: Sequence[Mapping[str, Any]],
    work_package_id: int,
    names: Mapping[int, str],
) -> str:
    """list_work_package_activities' answer: ``names`` the users looked up,
    by ID."""
    if not activities:
        return f"No activities found for work package #{work_package_id}."

    text = format_success(
        f"Work Package #{work_package_id} Activities ({len(activities)}):\n\n"
    )

    for activity in activities:
        activity_id = activity.get("id", "N/A")
        activity_type = activity.get("_type", "Activity")
        created_at = activity.get("createdAt", "Unknown")

        # Get user from _links. A user's name, a comment and a change's text
        # (which quotes the values, a subject included) can hold line breaks
        # (OpenProject 15-18): each is printed on one line, so its next line
        # can't read as another activity (#423).
        links = activity.get("_links", {})
        name = one_line(user_name(links.get("user") or {}, names))

        text += f"**Activity #{activity_id}** - {activity_type}\n"
        text += f"  By: {name}\n"
        text += f"  Date: {created_at}\n"

        # Show comment if available
        comment_data = activity.get("comment", {})
        if comment_data:
            comment_raw = one_line(comment_data.get("raw") or "")
            if comment_raw:
                # Truncate long comments, once their lines are joined
                comment_preview = comment_raw[:150]
                if len(comment_raw) > 150:
                    comment_preview += "..."
                text += f"  Comment: {comment_preview}\n"

        # Show if internal
        if activity.get("internal"):
            text += "  🔒 Internal comment\n"

        # Show details of changes (if available). In API v3 each detail is a
        # Formattable ({"format", "raw", "html"}); show its plain text (#93).
        details = activity.get("details") or []
        if details:
            text += "  Changes:\n"
            for detail in details[:3]:  # Show max 3 changes
                if isinstance(detail, dict):
                    detail = detail.get("raw") or ""
                detail = one_line(str(detail or ""))
                if detail:
                    text += f"    - {detail}\n"
            if len(details) > 3:
                text += f"    - ... and {len(details) - 3} more\n"

        text += "\n"

    return text


def format_success(message: str) -> str:
    """Format success message consistently.

    Args:
        message: Success message string

    Returns:
        Formatted success string with ✅ prefix
    """
    return f"✅ {message}"
