"""Response formatting utilities for consistent output across all tools."""

from collections.abc import Mapping
from typing import Any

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


def progress_label(done: Any) -> str:
    """% complete as text: "N%", or "not set" when OpenProject sends null.

    OpenProject leaves ``percentageDone`` null until someone sets progress
    (on 15+ that is the default for a new work package); say so rather than
    showing "None%".
    """
    return "not set" if done is None else f"{done}%"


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


# --- the work-package writes ---------------------------------------------------

# create_work_package compares a status link with href_id. The writes print
# through presentation/work_packages.py since their parity text pull request
# (#277 area 8), which removed their old text from here.


def href_id(href: str | None) -> str:
    return str(href).rstrip("/").split("/")[-1] if href else ""
