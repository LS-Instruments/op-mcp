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

# How the work-package writes print a field's value and a comment's author,
# until their own area (#277 area 8). The reference lists, the activities and
# the allowed-values report print through presentation/work_packages.py since
# their parity text pull request (#277 area 7).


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
