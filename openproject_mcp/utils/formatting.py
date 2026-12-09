"""Response formatting utilities for consistent output across all tools."""

from collections.abc import Iterable, Mapping
from typing import Any

from openproject_mcp.mapping import id_of_href

# Shared with the renderers; defined in presentation, where they stay when this
# module goes (ADR 0002, part 2).
from openproject_mcp.presentation.common import display_value as display_value
from openproject_mcp.presentation.common import excerpt as excerpt
from openproject_mcp.presentation.common import one_line as one_line
from openproject_mcp.presentation.common import yes_no as yes_no
from openproject_mcp.services import relations as relation_queries
from openproject_mcp.utils.paging import truncation_warning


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


def format_success(message: str) -> str:
    """Format success message consistently.

    Args:
        message: Success message string

    Returns:
        Formatted success string with ✅ prefix
    """
    return f"✅ {message}"


# --- relations -----------------------------------------------------------------

# What create_work_package_relation, list_work_package_relations,
# get_work_package_relation, update_work_package_relation and
# delete_work_package_relation wrote before they returned result models
# (#277 area 9), moved here unchanged from tools/relations.py: the
# byte-identity tests compare presentation/relations.py with it until the
# area's parity text pull request (ADR 0006, Q8). A write's answer ends with
# the rescheduling report (services.rescheduling.report), which the tool adds.


def relation_ends(
    relation: Mapping[str, Any], from_label: str, to_label: str, *, listed: bool = False
) -> str:
    """The "From"/"To" lines of a relation: subject and ID of each work package.

    Read from the embedded work packages or, where the relation only links
    them (the relation list does), from the links (#172). ``listed``, in the
    relation list, prints each subject on one line (#423).
    """
    lines = ""
    sides: tuple[tuple[relation_queries.Side, str], ...] = (
        ("from", from_label),
        ("to", to_label),
    )
    for side, label in sides:
        wp_id, subject = relation_queries.end(relation, side)
        if wp_id is not None:
            if listed and subject:
                subject = one_line(subject)
            lines += f"{label}: {subject or 'Unknown'} (#{wp_id})\n"
    return lines


def relation_lag(relation: Mapping[str, Any], label: str) -> str:
    """The "Lag" line of a relation, also for a lag of 0 (#193).

    OpenProject (checked on 17.9) leaves ``lag`` out of relations that don't
    schedule (relates, blocks, ...) and returns null for a precedes/follows
    relation created without one; neither gets a line. A lag that was set,
    0 included, is shown, so 0 can be told apart from "not reported".
    """
    lag = relation.get("lag")
    if lag is None:
        return ""
    return f"{label}: {lag} days\n"


def format_created_relation(result: Mapping[str, Any], relation_id: int) -> str:
    """create_work_package_relation's text, before the rescheduling report."""
    text = format_success("Relation created successfully!\n\n")
    text += f"**ID**: #{relation_id}\n"
    text += f"**Type**: {result.get('type', 'Unknown')}\n"

    # OpenProject keeps "follows" as given but stores the reverse types
    # the other way round: "A precedes B" becomes "B follows A" (checked
    # on 17.9, #172). Show what it stored, with its own IDs.
    text += relation_ends(result, "**From**", "**To**")

    text += relation_lag(result, "**Lag**")
    if result.get("description"):
        text += f"**Description**: {result['description']}\n"
    return text


def format_relation_list(result: Mapping[str, Any], wp_id: int) -> str:
    """list_work_package_relations' text: the relations of work package
    ``wp_id``, read whole up to the client's safety limit."""
    relations = result.get("_embedded", {}).get("elements", [])

    if not relations:
        return f"Work package #{wp_id} has no relations."

    text = f"✅ **Relations for Work Package #{wp_id} ({len(relations)}):**\n\n"
    text += truncation_warning(result, "relations")
    for rel in relations:
        text += f"**Relation #{rel.get('id', 'N/A')}**\n"
        text += f"  Type: {rel.get('type', 'Unknown')}\n"

        # A subject or a description can hold a line break (OpenProject
        # 15-18): each is printed on one line, so its next line can't read as
        # another relation (#423).
        text += relation_ends(rel, "  From", "  To", listed=True)

        text += relation_lag(rel, "  Lag")
        description = one_line(str(rel.get("description") or ""))
        if description:
            text += f"  Description: {description}\n"

        text += "\n"

    return text


def format_relation(rel: Mapping[str, Any]) -> str:
    """get_work_package_relation's text."""
    text = f"✅ **Relation #{rel.get('id')}**\n\n"
    text += f"**Type**: {rel.get('type', 'Unknown')}\n"

    text += relation_ends(rel, "**From**", "**To**")

    text += relation_lag(rel, "**Lag**")
    if rel.get("description"):
        text += f"**Description**: {rel['description']}\n"

    return text


def format_updated_relation(result: Mapping[str, Any], relation_id: int) -> str:
    """update_work_package_relation's text, before the rescheduling report."""
    text = format_success(f"Relation #{relation_id} updated successfully!\n\n")
    text += f"**Type**: {result.get('type', 'Unknown')}\n"

    text += relation_lag(result, "**Lag**")
    if result.get("description"):
        text += f"**Description**: {result['description']}\n"
    return text


def format_deleted_relation(relation_id: int) -> str:
    """delete_work_package_relation's text, before the rescheduling report."""
    return format_success(f"Relation #{relation_id} deleted successfully\n")


# --- the work-package writes' values ------------------------------------------

# How the work-package writes printed a field's value and a comment's author
# before they returned result models (#277 area 8), for the text below; and
# create_work_package still compares a status link with href_id. The
# reference lists, the activities and the allowed-values report print through
# presentation/work_packages.py since their parity text pull request (#277
# area 7).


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


def user_name(link: Mapping[str, Any], names: Mapping[int, str]) -> str:
    """Who made an activity: the user link's title, else the name looked up
    (``services.users.names``), else "Unknown" (no link, or a user the API
    key can't see)."""
    if link.get("title"):
        return str(link["title"])
    user_id = id_of_href(link.get("href"))
    return names.get(user_id, "Unknown") if user_id is not None else "Unknown"


# --- the work-package writes' text --------------------------------------------
#
# What create_work_package, update_work_package and add_work_package_comment
# wrote before they returned result models (#277 area 8), moved here
# unchanged: the byte-identity tests compare the renderers with it (ADR 0002,
# part 6), until the area's parity text pull request moves them off it
# (ADR 0006, Q8).
#
# The answer shows the work package as OpenProject stored it. A field the call
# set or cleared is always shown ("(cleared)" when empty now), so no second
# read is needed to confirm it (#175); fields OpenProject set or changed on its
# own are listed separately.


def work_package_description(wp: Mapping[str, Any]) -> str:
    desc = wp.get("description")
    raw = desc.get("raw") if isinstance(desc, dict) else desc
    return str(raw or "")


def version_value(wp: Mapping[str, Any]) -> str | None:
    """The version(s), each once, from ``version`` and ``targetVersions``
    (``version_links``; #161, #350)."""
    return links_value(version_links(wp.get("_links") or {}))


def parent_value(wp: Mapping[str, Any]) -> str | None:
    parent = (wp.get("_links") or {}).get("parent") or {}
    if not parent.get("href"):
        return None
    return f"#{href_id(parent['href'])} {parent.get('title') or ''}".rstrip()


def work_package_lines(wp: Mapping[str, Any], data: Mapping[str, Any]) -> str:
    """The fields of a created or updated work package, one per line.

    ``data`` is what the call sent (create/update data keys): those fields are
    shown even when empty, as "(cleared)" when the call emptied them.
    """
    embedded = wp.get("_embedded") or {}
    lines = [f"**Subject**: {wp.get('subject')}"]

    def show(label: str, value: Any, *keys: str) -> None:
        sent = [data[k] for k in keys if k in data]
        if value not in (None, ""):
            lines.append(f"**{label}**: {value}")
        elif sent and all(is_empty(v) for v in sent):
            lines.append(f"**{label}**: (cleared)")
        elif sent:
            lines.append(f"**{label}**: none (OpenProject didn't store it)")

    project = embedded.get("project")
    if isinstance(project, dict):
        lines.append(
            f"**Project**: {project.get('name', 'Unknown')} (ID: {project.get('id')})"
        )
    for name in ("type", "status", "priority"):
        if isinstance(embedded.get(name), dict):
            lines.append(f"**{name.title()}**: {embedded[name].get('name', 'Unknown')}")
    links = wp.get("_links") or {}
    if isinstance(embedded.get("assignee"), dict):
        assignee: str | None = embedded["assignee"].get("name") or "Unknown"
    else:
        assignee = (
            assignee_label(links) if links.get("assignee", {}).get("href") else None
        )
    show("Assignee", assignee, "assignee_id")
    show("Parent", parent_value(wp), "parent_id")
    show("Version", version_value(wp), "version_id")
    for label, field, value in date_fields(wp):
        # A milestone's one date is set through either parameter (#174).
        show(label, value, *(("startDate", "dueDate") if field == "date" else (field,)))
    mode = scheduling_mode(wp)
    if mode:
        lines.append(f"**Scheduling mode**: {mode}")
    progress = wp.get("percentageDone")
    show("Progress", None if progress is None else f"{progress}%", "percentage_done")
    if "description" in data:
        show("Description", excerpt(work_package_description(wp)), "description")
    for key in sorted(k for k in data if k.startswith("customField")):
        show(key, link_value(wp, key), key)
    return "\n".join(lines) + "\n"


def is_empty(value: Any) -> bool:
    """Whether a value the call sent empties the field.

    Besides None and "", a custom field is emptied with an empty list (a
    multi-value field), {"raw": ""} (a long-text field) or {"href": null}
    (a link).
    """
    if value in (None, "") or value == []:
        return True
    if isinstance(value, dict):
        for key in ("raw", "href"):
            if key in value:
                return bool(value[key] in (None, ""))
    return False


def milestone_note(wp: Mapping[str, Any], data: Mapping[str, Any]) -> str:
    """What became of start_date/due_date on a milestone, or "" (#174).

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
        return ""
    stored = wp.get("date")
    given = ", ".join(f"{name} {data[key] or '(cleared)'}" for name, key in sent)
    text = (
        f"\nℹ️ This is a milestone: it has a single date, not a start and a due "
        f"date. From {given}, OpenProject stored the date {stored or '(none)'}."
    )
    dropped = [
        f"{name} {data[key]}" for name, key in sent if data[key] and data[key] != stored
    ]
    if dropped:
        text += f" Not kept: {', '.join(dropped)}."
    return text + "\n"


def schedule_mode_note(wp: Mapping[str, Any], data: Mapping[str, Any]) -> str:
    """A warning when the requested scheduling mode was not applied, or "" (#174).

    OpenProject 15+ answers 200 to schedule_manually=false but keeps a work
    package without predecessors or children in manual scheduling
    (SetScheduleService#reschedule; checked on 17.9.8, and in the 15.5.1 and
    16.6.10 source; 14 has no such rule).
    """
    wanted = data.get("schedule_manually")
    stored = wp.get("scheduleManually")
    if wanted is None or stored is None or bool(stored) == bool(wanted):
        return ""
    if wanted:
        return (
            "\n⚠️ schedule_manually=true was not applied: OpenProject kept "
            "automatic scheduling.\n"
        )
    return (
        "\n⚠️ schedule_manually=false was not applied: OpenProject kept manual "
        "scheduling. On OpenProject 15 and later, only a work package with "
        "predecessors or children is scheduled automatically.\n"
    )


# Links OpenProject may fill in on create without being asked, with the
# create data key that would ask for each. Status and priority are always
# the defaults when not given, and the answer shows them anyway.
CREATE_DEFAULT_LINKS = {
    "assignee": "assignee_id",
    "responsible": None,
    "category": None,
}


def set_on_create(wp: Mapping[str, Any], data: Mapping[str, Any]) -> list[str]:
    """Fields OpenProject filled in on a new work package that the call didn't set.

    E.g. a child created without dates gets its parent's dates (15-18), and a
    type with a description template fills in the description.
    """
    asked = set(data)
    changes = []
    for _, field, value in date_fields(wp):
        keys = {"startDate", "dueDate"} if field == "date" else {field}
        if value and not keys & asked:
            changes.append(f"{field}: {value}")
    for field, key in CREATE_DEFAULT_LINKS.items():
        value = link_value(wp, field)
        if value and key not in asked:
            changes.append(f"{field}: {value}")
    if "version_id" not in asked and version_value(wp):
        changes.append(f"version: {version_value(wp)}")
    description = work_package_description(wp)
    if description and "description" not in asked:
        changes.append(f"description: {excerpt(description, 80)}")
    return changes


def create_answer(wp: Mapping[str, Any], data: Mapping[str, Any]) -> str:
    text = format_success(f"Work package #{wp.get('id')} created successfully!\n\n")
    text += work_package_lines(wp, data)
    text += milestone_note(wp, data)
    defaults = set_on_create(wp, data)
    if defaults:
        text += "\n⚠️ Set by OpenProject (not requested):\n"
        # One line each: a value can quote a name or a subject that holds a
        # line break (OpenProject 15-18; #423).
        text += "".join(f"  - {one_line(change)}\n" for change in defaults)
        if "parent_id" in data and any(
            c.split(":")[0] in ("startDate", "dueDate", "date") for c in defaults
        ):
            text += (
                "A new child without dates gets its parent's dates; change them "
                "with update_work_package if they don't fit.\n"
            )
    return text


def update_answer(
    before: Mapping[str, Any],
    after: Mapping[str, Any],
    data: Mapping[str, Any],
    requested: set[str],
    readonly_note: str = "",
) -> str:
    """update_work_package's answer: the stored fields, notes, and side effects."""
    text = format_success(f"Work package #{after.get('id')} updated successfully!\n\n")
    text += work_package_lines(after, data)
    text += milestone_note(after, data)
    text += schedule_mode_note(after, data)
    text += readonly_note

    side_effects = unrequested_changes(before, after, requested)
    if side_effects:
        text += "\n⚠️ Also changed by OpenProject (not requested):\n"
        for change in side_effects:
            # One line each, as in the create answer (#423).
            text += f"  - {one_line(change)}\n"
        text += (
            "Check these are acceptable; use get_work_package_allowed_values "
            "to see which values are allowed now.\n"
        )
    return text


# Fields compared before/after an update, with the update_work_package
# parameter (data key) that requests a change to each.
TRACKED_LINK_FIELDS = {
    "status": "status_id",
    "type": "type_id",
    "priority": "priority_id",
    "assignee": "assignee_id",
    "responsible": None,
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
TRACKED_PLAIN_FIELDS: dict[str, tuple[str, ...]] = {
    "startDate": ("startDate",),
    "dueDate": ("dueDate",),
    # A milestone's single date (#174), set through start_date/due_date.
    "date": ("startDate", "dueDate"),
    "percentageDone": ("percentage_done",),
    "scheduleManually": ("schedule_manually",),
}


def unrequested_changes(
    before: Mapping[str, Any], after: Mapping[str, Any], requested: set[Any]
) -> list[str]:
    """Fields that differ between before and after although the caller did not set them.

    OpenProject applies side effects on update: a type change can reset the
    status, a status change can recompute % complete, a date change can shift
    the other date. These are reported so they are not missed.
    """
    if not isinstance(before, dict) or not isinstance(after, dict):
        return []
    changes = []
    before_links = before.get("_links") or {}
    after_links = after.get("_links") or {}
    old_links: Any
    new_links: Any
    for field, key in TRACKED_LINK_FIELDS.items():
        if key in requested or field not in after_links:
            continue
        if field == "version" and "targetVersions" in after_links:
            continue  # reported once, with targetVersions (#350)
        if field in ("version", "targetVersions"):
            # OpenProject 17.7, and 17.8+ with the multiple-versions setting
            # off, send both links: each version counts once (#350).
            old_links, new_links = (
                version_links(before_links),
                version_links(after_links),
            )
            old, new = version_value(before), version_value(after)
        else:
            old_links, new_links = before_links.get(field), after_links.get(field)
            old, new = link_value(before, field), link_value(after, field)
        if hrefs(old_links) != hrefs(new_links):
            changes.append(f"{field}: {old or 'none'} → {new or 'none'}")
    for field, keys in TRACKED_PLAIN_FIELDS.items():
        if requested.intersection(keys) or field not in after:
            continue
        if before.get(field) != after.get(field):
            old_value = before.get(field)
            new_value = after.get(field)
            changes.append(
                f"{field}: {'none' if old_value is None else display_value(old_value)} → "
                f"{'none' if new_value is None else display_value(new_value)}"
            )
    return changes


def comment_answer(
    result: Mapping[str, Any],
    wp_id: int,
    activity_id: int,
    comment: str,
    internal: bool,
    names: Mapping[int, str],
    internal_since: str,
) -> str:
    """add_work_package_comment's answer: ``result`` is OpenProject's answer,
    ``names`` the names looked up for its untitled user link, and
    ``internal_since`` the version from which OpenProject stores internal
    comments ("16.1")."""
    comment_data = result.get("comment", {})
    comment_raw = comment_data.get("raw", comment)
    # What OpenProject stored, never the argument: an older server whose
    # version and spec couldn't be read answers without "internal".
    stored_internal = result.get("internal") is True

    text = format_success(f"Comment added to work package #{wp_id} successfully!\n\n")
    if internal and not stored_internal:
        text += (
            "⚠️ The comment was posted publicly: OpenProject didn't store it "
            "as internal (internal comments need OpenProject "
            f"{internal_since} or later), so "
            "everyone who can see the work package can read it.\n\n"
        )
    text += f"**Activity ID**: {activity_id}\n"
    text += f"**Internal**: {'Yes' if stored_internal else 'No'}\n"
    text += (
        f"**Comment**: {comment_raw[:200]}{'...' if len(comment_raw) > 200 else ''}\n"
    )

    # Show author info if available
    links = result.get("_links", {})
    user_link = links.get("user") or {}
    if user_link:
        # A failed lookup leaves "Unknown" (user_queries.names): the comment
        # is posted, and a reported failure would invite posting it twice.
        text += f"**Posted by**: {user_name(user_link, names)}\n"

    if result.get("createdAt"):
        text += f"**Created**: {result['createdAt']}\n"

    return text
