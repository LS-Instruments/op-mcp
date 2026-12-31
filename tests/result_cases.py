"""The result table: every tool with structured output, run on the responses
recorded from OpenProject 15-18 (``tests/contract/fixtures/<major>/``).

Each ``ResultCase`` is an adapter: which recorded response each client
method the tool calls returns, and the arguments of the call. This module
also holds what runs a tool through it, offline: the recordings (``FIXTURES``,
``VERSIONS``, ``load``), a fake client (``FakeClient``) and ``run_tool``. Two
checks use them:

- the contract test (``tests/contract/test_contract.py``): every result of a
  recorded response fits the tool's published output schema;
- the parity check (``tests/parity.py``, ADR 0006): every published fact
  reaches the text, and the text holds nothing the JSON lacks.

An area's migration to structured output (#277) adds one case per tool here;
``tests/test_parity.py`` fails while a tool with an output schema has none.
A case passes every parameter that shapes the call or the result (paging,
filters, flags), with the value the recorded call used: the parity check
changes only the arguments a case gives, so a parameter left to its default
is never changed. A tool whose arguments may decide what the text shows
has a case per value of that choice, told apart by ``label``: update_news
runs with and without a summary, which its text printed only when the call
changed it until #395. A tool fed by several responses (test_connection: the API root
and /users/me) names one fixture per method: the parity check changes each
in turn.
"""

import atexit
import base64
import copy
import json
import re
import shutil
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, get_args
from urllib.parse import parse_qs, urlsplit

from openproject_mcp.api.errors import OpenProjectAPIError
from openproject_mcp.api.time_entries import allowed_activities
from openproject_mcp.api.transport import Transport, normalize_collection
from openproject_mcp.mapping import id_of_href
from openproject_mcp.registry import ToolFunction
from openproject_mcp.services import relations as relation_queries
from openproject_mcp.tools import AREAS
from openproject_mcp.tools.relations import RelationType

Bodies = Mapping[str, Any]

FIXTURES = Path(__file__).resolve().parent / "contract" / "fixtures"
VERSIONS = sorted((d.name for d in FIXTURES.iterdir() if d.is_dir()), key=int)


def load(version: str, fixture: str) -> Any | None:
    """The body of a recorded response; None when the major lacks it. A
    case runs only on recorded successes: an error recording fails here.

    ``fixture`` may name alternatives, ``"a|b"``: the first one the major
    recorded as a success, for a call whose form depends on the major (the
    time entries of a work package: one filter on 15, another on 16+). The
    others may be recorded as errors."""
    names = fixture.split("|")
    for name in names:
        path = FIXTURES / version / f"{name}.json"
        if not path.exists():
            continue
        recorded = json.loads(path.read_text(encoding="utf-8"))
        if len(names) > 1 and recorded["status"] not in (200, 201):
            continue
        assert recorded["status"] in (200, 201), (version, name, recorded["status"])
        return recorded["body"]
    return None


def tools_by_name() -> dict[str, ToolFunction]:
    return {fn.__name__: fn for area in AREAS for fn in area.tools}


class _Pages:
    """A transport whose every request answers ``body``: the one page
    ``Transport._get_all_pages`` reads of a recorded collection."""

    def __init__(self, body: Any):
        self.body = body

    async def _request(self, *args: Any, **kwargs: Any) -> Any:
        return copy.deepcopy(self.body)


async def _all_pages(body: Any) -> Any:
    """A recorded collection as a gateway that reads every page returns it:
    ``count`` the elements read, ``total`` at least as many."""
    return await Transport._get_all_pages(_Pages(body), "/recorded")


async def _activities(form: Any) -> Any:
    return allowed_activities(form)


# What a gateway makes of the recorded response before the tool reads it,
# for a method that returns more or less than the body (the gateway's own
# code, run on it): the parity check changes the body, and only what the
# gateway passes on reaches the tool.
VIEWS: Mapping[str, Callable[[Any], Any]] = {
    "get_time_entries": _all_pages,
    "get_time_entry_activities": _activities,
    "get_users": _all_pages,
    "get_memberships": _all_pages,
    "get_all_projects": _all_pages,
    "list_work_package_relations": _all_pages,
    "list_file_links": _all_pages,
    "get_all_work_packages": _all_pages,
    "list_views": _all_pages,
}


def json_copy(value: Any) -> Any:
    """A copy of a JSON value, as ``copy.deepcopy`` makes it, in half the
    time: the parity check copies a response for each of its tool runs."""
    if isinstance(value, dict):
        return {key: json_copy(item) for key, item in value.items()}
    if isinstance(value, list):
        return [json_copy(item) for item in value]
    return value


class FakeClient:
    """An OpenProject client whose methods return the given bodies: a fresh
    copy on each call, a collection normalized as the gateways do, and a
    body some gateway reads into something else (``VIEWS``) as it does."""

    base_url = "https://op.example.test"

    def __init__(
        self, bodies: Mapping[str, Any], fixed: Mapping[str, Any], collections: set[str]
    ):
        self._bodies, self._fixed, self._collections = bodies, fixed, collections

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_") or name not in {*self._bodies, *self._fixed}:
            raise AttributeError(name)

        async def method(*args: Any, **kwargs: Any) -> Any:
            if name in self._fixed:
                value = self._fixed[name]
                if callable(value):
                    value = value(self._bodies, *args, **kwargs)
                return copy.deepcopy(value)
            body = json_copy(self._bodies[name])
            if name in VIEWS:
                return await VIEWS[name](body)
            return normalize_collection(body) if name in self._collections else body

        return method


def collections_of(bodies: Mapping[str, Any]) -> set[str]:
    """The methods whose recorded response is a collection, which the
    gateways normalize (``normalize_collection``)."""
    return {
        method
        for method, body in bodies.items()
        if isinstance(body, dict) and body.get("_type") == "Collection"
    }


async def run_tool(
    fn: ToolFunction,
    bodies: Mapping[str, Any],
    arguments: Mapping[str, Any],
    *,
    fixed: Mapping[str, Any],
    collections: set[str] | None = None,
) -> tuple[str, Any]:
    """The text and the structured content of one call on ``bodies``
    (``collections``: precomputed ``collections_of(bodies)``)."""
    if collections is None:
        collections = collections_of(bodies)
    client = FakeClient(bodies, fixed, collections)
    result = await fn(**arguments, client=client)
    return result.content[0].text, result.structured_content


def _no_arguments(bodies: Bodies) -> dict[str, Any]:
    return {}


@dataclass(frozen=True)
class ResultCase:
    """One way to call ``tool`` on recorded responses.

    - ``responses``: client method -> fixture name (``<name>.json`` under
      each major's directory); the fake client returns that response's body
      (a collection normalized as the gateway does). A major without the
      fixture is skipped for this case.
    - ``fixed``: client method -> what it returns, unchanged by the parity
      check, for a method whose result isn't a recorded body
      (``delete_news`` returns True). A callable is called with the bodies
      and the call's arguments and returns the answer, for one that depends
      on them (``successor_answers``).
    - ``arguments``: the call's arguments, from the recorded bodies (keyed
      by method), so they are the ones the recorded call used. The parity
      check holds them while it changes a response, then changes each alone.
      Give every parameter that shapes the call or the result, also one
      whose default is the recorded value: a parameter left out is never
      changed.
    - ``label``: tells cases of one tool apart ("without summary"), for a
      tool whose arguments change what the text shows. It starts the
      "where" of the case's differential findings (tests/parity.py).
    - ``values``: path pattern (``_embedded.elements[].status``) -> the
      other valid values of that leaf, for a leaf whose type has a fixed
      set of values (an enum, a URN), or whose null must read apart from a
      value (% complete: "not set", "0%"): the parity check changes it only
      to those, a null leaf of the pattern too (ADR 0006, Q6). An argument's key is "argument <pattern>"
      ("argument clear[]"); an argument typed as a ``Literal`` or an enum
      needs none, its values come from the tool's signature.
    """

    tool: str
    responses: Mapping[str, str] = field(default_factory=dict)
    arguments: Callable[[Bodies], dict[str, Any]] = _no_arguments
    fixed: Mapping[str, Any] = field(default_factory=dict)
    label: str = ""
    values: Mapping[str, tuple[Any, ...]] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return f"{self.tool} ({self.label})" if self.label else self.tool


def _news_id(method: str) -> Callable[[Bodies], dict[str, Any]]:
    return lambda bodies: {"news_id": bodies[method]["id"]}


def _created_news(bodies: Bodies) -> dict[str, Any]:
    """The arguments that published the recorded entry."""
    news = bodies["create_news"]
    return {
        "project_id": id_of_href(news["_links"]["project"]["href"]),
        "title": news["title"],
        "summary": news["summary"],
        "description": news["description"]["raw"],
    }


def _listed_news(bodies: Bodies) -> dict[str, Any]:
    """The first page of the recorded entry's project, newest first, as
    recorded; the parity check changes each argument alone."""
    first = bodies["get_news"]["_embedded"]["elements"][0]
    return {
        "project_id": id_of_href(first["_links"]["project"]["href"]),
        "sort_by_created": True,
        "offset": 0,
        "page_size": 20,
    }


def _updated_news(*, summary: bool) -> Callable[[Bodies], dict[str, Any]]:
    """An update of the title, and of the summary too when ``summary``: the
    text shows the published summary either way (#395), which both cases
    check."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        news = bodies["update_news"]
        given = {"news_id": news["id"], "title": news["title"]}
        return given | {"summary": news["summary"]} if summary else given

    return arguments


def _listed_versions(method: str) -> Callable[[Bodies], dict[str, Any]]:
    """The versions of the recorded collection's project, whose ID is in
    its self href (".../projects/3/versions", ".../workspaces/3/versions")."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        href = bodies[method]["_links"]["self"]["href"]
        return {"project_id": int(href.rstrip("/").split("/")[-2])}

    return arguments


def _created_version(*, minimal: bool) -> Callable[[Bodies], dict[str, Any]]:
    """The arguments that created the recorded version: its project and
    name, and unless ``minimal`` its description, dates and status."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        version = bodies["create_version"]
        given = {
            "project_id": id_of_href(version["_links"]["definingProject"]["href"]),
            "name": version["name"],
        }
        if minimal:
            return given
        return given | {
            "description": version["description"]["raw"],
            "start_date": version["startDate"],
            "due_date": version["endDate"],
            "status": version["status"],
            "sharing": version["sharing"],
        }

    return arguments


def _version_id(method: str) -> Callable[[Bodies], dict[str, Any]]:
    return lambda bodies: {"version_id": bodies[method]["id"]}


def _updated_version(bodies: Bodies) -> dict[str, Any]:
    """The recorded update: renamed, with every other field set."""
    version = bodies["update_version"]
    return {
        "version_id": version["id"],
        "name": version["name"],
        "description": version["description"]["raw"],
        "start_date": version["startDate"],
        "due_date": version["endDate"],
        "status": version["status"],
        "sharing": version["sharing"],
    }


def _cleared_version(bodies: Bodies) -> dict[str, Any]:
    """The recorded update that emptied the dates and the description, and
    set the status and the sharing back."""
    version = bodies["update_version"]
    return {
        "version_id": version["id"],
        "status": version["status"],
        "sharing": version["sharing"],
        "clear": ["start_date", "due_date", "description"],
    }


def _defined_elsewhere(bodies: Bodies, *args: Any, **kwargs: Any) -> dict[str, Any]:
    """The version before a narrowing change, shared with descendants. The
    recorded work packages are in the version's own project, which a sharing
    change never takes it from: here it is defined by another project, so
    that they are the subproject's work packages the change unlinks."""
    version = copy.deepcopy(bodies["update_version"])
    version["sharing"] = "descendants"
    version["_links"]["definingProject"] = {"href": "/api/v3/projects/7999"}
    return version


# A work-package query that finds none: after a narrower sharing, every
# work package update_version watched has lost the version.
NO_WORK_PACKAGES = {
    "_type": "Collection",
    "total": 0,
    "count": 0,
    "_embedded": {"elements": []},
}


# --- attachments ------------------------------------------------------------------
#
# upload_attachment reads a local file and download_attachment can write one,
# so their cases use files in a directory of their own, removed at exit.
FILES = Path(tempfile.mkdtemp(prefix="op-mcp-result-cases-"))
atexit.register(shutil.rmtree, FILES, ignore_errors=True)
# The file the recorder uploaded (tests/contract/record_fixtures.py,
# ATTACHMENT_TEXT), and another local file: the parity check changes the
# path to it (``values=``), since a path to no file fails the call before
# OpenProject is asked anything.
ATTACHMENT_TEXT = b"contract fixture attachment\n"
ATTACHMENT_BASE64 = base64.b64encode(ATTACHMENT_TEXT).decode("ascii")
UPLOADED_FILE = FILES / "contract.txt"
UPLOADED_FILE.write_bytes(ATTACHMENT_TEXT)
OTHER_FILE = FILES / "other.txt"
OTHER_FILE.write_bytes(b"another local file\n")
# Where the saved download goes; the check changes the path's name.
SAVED = FILES / "saved"
SAVED.mkdir()
# What the gateway's download_attachment returns for the recorded file: its
# content, and the name and content type from its metadata. The content
# endpoint's answer isn't a recorded body (record_fixtures.py records only
# that it matches the upload), so the parity check doesn't change it; the
# samples (tests/result_samples.py) cover other files.
DOWNLOAD = {
    "content": ATTACHMENT_TEXT,
    "file_name": "contract.txt",
    "content_type": "text/plain",
}
DOWNLOADED_ID = 3


def _listed_attachments(bodies: Bodies) -> dict[str, Any]:
    """The attachments of the recorded work package, the container of the
    first one."""
    first = bodies["list_work_package_attachments"]["_embedded"]["elements"][0]
    return {"work_package_id": id_of_href(first["_links"]["container"]["href"])}


def _uploaded_to_wiki_page(bodies: Bodies) -> dict[str, Any]:
    """The arguments that attached the recorded file to its wiki page (#539),
    under its name with its description, as the recorder did."""
    attachment = bodies["upload_wiki_page_attachment"]
    return {
        "file_path": str(UPLOADED_FILE),
        "wiki_page_id": id_of_href(attachment["_links"]["container"]["href"]),
        "file_name": attachment["fileName"],
        "description": attachment["description"]["raw"],
    }


def _uploaded(*, described: bool) -> Callable[[Bodies], dict[str, Any]]:
    """The arguments that uploaded the recorded attachment: the local file to
    its work package, and, when ``described``, under its name with its
    description, as the recorder did."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        attachment = bodies["upload_attachment"]
        given = {
            "work_package_id": id_of_href(attachment["_links"]["container"]["href"]),
            "file_path": str(UPLOADED_FILE),
        }
        if not described:
            return given
        return given | {
            "file_name": attachment["fileName"],
            "description": attachment["description"]["raw"],
        }

    return arguments


def _uploaded_as(**content: str) -> Callable[[Bodies], dict[str, Any]]:
    """The arguments that upload the recorded attachment by sending its
    ``content`` in the call instead of a path (#297)."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        given = _uploaded(described=True)(bodies)
        del given["file_path"]
        return given | content

    return arguments


# --- time entries -----------------------------------------------------------------
#
# The time entries of the recorded work package: the collection of the
# work-package filter the major accepts, entity_* on 16+ and work_package on
# 15 (compat._time_entry_wp_filters; the other is recorded as its error).
TIME_ENTRIES = "time_entries_by_entity|time_entries_by_work_package"


def _work_package_of(entry: Bodies) -> int | None:
    """The work package a recorded time entry is logged on."""
    return id_of_href(entry["_links"]["workPackage"]["href"])


def _listed_time_entries(bodies: Bodies) -> dict[str, Any]:
    """The time entries of the recorded work package, as recorded."""
    first = bodies["get_time_entries"]["_embedded"]["elements"][0]
    return {"work_package_id": _work_package_of(first)}


def _project_time_entries(bodies: Bodies) -> dict[str, Any]:
    """The time entries of the recorded project (#258): on a work package,
    and on the project alone (15) or on a meeting (16+)."""
    first = bodies["get_time_entries"]["_embedded"]["elements"][0]
    return {"project_id": id_of_href(first["_links"]["project"]["href"])}


def _logged_time(bodies: Bodies) -> dict[str, Any]:
    """The arguments that logged the recorded entry (the recorder sent "PT1H30M",
    1.5 hours)."""
    entry = bodies["create_time_entry"]
    return {
        "work_package_id": _work_package_of(entry),
        "hours": 1.5,
        "spent_on": entry["spentOn"],
        "activity_id": id_of_href(entry["_links"]["activity"]["href"]),
        "comment": entry["comment"]["raw"],
    }


def _updated_time_entry(bodies: Bodies) -> dict[str, Any]:
    """The update of the recorded entry's hours ("PT2H") and comment."""
    entry = bodies["update_time_entry"]
    return {
        "time_entry_id": entry["id"],
        "hours": 2.0,
        "comment": entry["comment"]["raw"],
    }


def _activities_scope(bodies: Bodies) -> dict[str, Any]:
    """The work package (15: workPackage; 16+: entity) or else the project the
    recorded form was asked for."""
    links = bodies["get_time_entry_activities"]["_embedded"]["payload"]["_links"]
    work_package = (links.get("workPackage") or links.get("entity") or {}).get("href")
    if work_package:
        return {"work_package_id": id_of_href(work_package)}
    return {"project_id": id_of_href(links["project"]["href"])}


# --- users and roles --------------------------------------------------------------
#
# The fake client answers every get_roles call with the one recorded body, the
# whole list: the filters that tell the roles' kinds apart (tools/users.py,
# _role_kinds) then find every role a project role. The samples
# (tests/result_samples.py) give the other kinds, and the contract test reads
# the recorded filtered lists (test_real_roles_map_their_kinds).


def _user_id(bodies: Bodies) -> dict[str, Any]:
    return {"user_id": bodies["get_user"]["id"]}


def _role_id(bodies: Bodies) -> dict[str, Any]:
    return {"role_id": bodies["get_role"]["id"]}


# --- memberships ------------------------------------------------------------------


def _listed_memberships(*, by: str) -> Callable[[Bodies], dict[str, Any]]:
    """The recorded list's filter: the first membership's member (``by``
    "user_id", which takes a group's ID too) or its project ("project_id")."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        links = bodies["get_memberships"]["_embedded"]["elements"][0]["_links"]
        given: dict[str, Any] = {"project_id": None, "user_id": None}
        link = links["principal"] if by == "user_id" else links["project"]
        return given | {by: id_of_href(link["href"])}

    return arguments


def _role_ids(membership: Bodies) -> list[int | None]:
    return [id_of_href(role["href"]) for role in membership["_links"]["roles"]]


def _created_membership(bodies: Bodies) -> dict[str, Any]:
    """The arguments that added the recorded member: a user, or a group."""
    links = bodies["create_membership"]["_links"]
    principal = links["principal"]["href"]
    member = "group_id" if "/groups/" in principal else "user_id"
    return {
        "project_id": id_of_href(links["project"]["href"]),
        member: id_of_href(principal),
        "role_ids": _role_ids(bodies["create_membership"]),
    }


def _updated_membership(bodies: Bodies) -> dict[str, Any]:
    """The update of the recorded membership's roles."""
    membership = bodies["update_membership"]
    return {"membership_id": membership["id"], "role_ids": _role_ids(membership)}


# --- work-package reference lists, activities and allowed values (#277 area 7) ----
#
# The recorded types are every type, and one project's (under /projects on
# every major, under /workspaces on 17+); the activities are a commented and
# edited work package's; the forms are a work package's edit form as it is,
# with a type, a status or a blank subject proposed, and with a version, and
# a project's create form (tests/contract/record_fixtures.py). The edit form
# as it is also proposes its own project, so the project the heading echoes is
# checked.


def _typed_project(bodies: Bodies) -> dict[str, Any]:
    """The project of the recorded types, whose ID is in the collection's
    self href (".../projects/3/types", ".../workspaces/3/types")."""
    href = bodies["get_types"]["_links"]["self"]["href"]
    return {"project_id": int(href.rstrip("/").split("/")[-2])}


def _activities_of(bodies: Bodies) -> dict[str, Any]:
    """The recorded activities' work package."""
    first = bodies["get_work_package_activities"]["_embedded"]["elements"][0]
    return {"work_package_id": id_of_href(first["_links"]["workPackage"]["href"])}


EMPTY_COLLECTION = {
    "_type": "Collection",
    "total": 0,
    "count": 0,
    "_embedded": {"elements": []},
}

# The fields the allowed-values cases ask for beyond the default ones: a link
# whose values a collection gives (assignee), a field without allowed values
# of each kind (text, formatted text, dates, a duration in hours and one in
# days, a number, a boolean), a read-only one, a link to a collection rather
# than a resource (costsByType, on 15-16), and one the form doesn't have.
EVERY_KIND = [
    "assignee",
    "subject",
    "description",
    "startDate",
    "dueDate",
    "estimatedTime",
    "duration",
    "percentageDone",
    "scheduleManually",
    "spentTime",
    "costsByType",
    "bogus",
]


def _form_of(bodies: Bodies) -> int:
    """The work package whose edit form was recorded: its ID is in the form's
    self href (".../work_packages/43/form")."""
    href = bodies["get_work_package_form"]["_links"]["self"]["href"]
    return int(href.rstrip("/").split("/")[-2])


def _allowed_edit(
    *, propose: str = "", fields: list[str] | None = None
) -> Callable[[Bodies], dict[str, Any]]:
    """An edit form's arguments: its work package, the fields asked for (the
    default ones unless ``fields``), and the type or status the recorded call
    proposed (``propose``), read from the form's payload; or its project,
    proposed as the project to move to (moving a work package to its own
    project is no change, so the recorded form is OpenProject's answer)."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        given: dict[str, Any] = {
            "work_package_id": _form_of(bodies),
            "project_id": None,
            "type_id": None,
            "status_id": None,
            "fields": fields,
        }
        if propose:
            links = bodies["get_work_package_form"]["_embedded"]["payload"]["_links"]
            given[f"{propose}_id"] = id_of_href(links[propose]["href"])
        return given

    return arguments


def _allowed_new(bodies: Bodies) -> dict[str, Any]:
    """A create form's arguments: its project, and the type and status it
    was recorded with (its default status), from its payload."""
    links = bodies["get_create_form"]["_embedded"]["payload"]["_links"]
    return {
        "work_package_id": None,
        "project_id": id_of_href(links["project"]["href"]),
        "type_id": id_of_href(links["type"]["href"]),
        "status_id": id_of_href(links["status"]["href"]),
        "fields": None,
    }


# --- work packages and their children (#277 area 5) ---------------------------------
#
# The recorded lists are a project's work packages, its overdue ones by due
# date, a search for "Contract" in it, and a parent's children, each read
# with a page size of 5 (tests/contract/record_fixtures.py).


def _project_of(work_package: Bodies) -> int | None:
    return id_of_href(work_package["_links"]["project"]["href"])


def _categorised(bodies: Bodies) -> list[int | None]:
    """The category of the recorded list's first work package, which the
    recording filtered by."""
    first = bodies["get_work_packages"]["_embedded"]["elements"][0]
    return [id_of_href(first["_links"]["category"]["href"])]


def _categories_of(bodies: Bodies) -> dict[str, Any]:
    """The project of the recorded categories: their project link (the
    collection's self href names it by identifier on 18)."""
    first = bodies["get_categories"]["_embedded"]["elements"][0]
    return {"project_id": id_of_href(first["_links"]["project"]["href"])}


def _custom_fields_of(bodies: Bodies) -> dict[str, Any]:
    """The project and type of the recorded schema, from its self link
    (".../work_packages/schemas/<project>-<type>")."""
    href = bodies["get_work_package_schema"]["_links"]["self"]["href"]
    project, type_id = href.rsplit("/", 1)[1].split("-")
    return {"project_id": int(project), "type_id": int(type_id)}


# The types of the recorded project (custom_fields_types: Task, Milestone,
# Summary task), the only ones the tool accepts. The first of them is the one
# the calls ask for, so its ID can't change alone; the user field's values,
# whose IDs have the same path, can. The call for a type without custom fields
# asks for the second: the other IDs can change to it.
_CUSTOM_FIELD_TYPES = {"argument type_id": (1, 2, 3)}
_CUSTOM_FIELD_IDS = {**_CUSTOM_FIELD_TYPES, "_embedded.elements[].id": (1,)}


def _custom_field_searched(bodies: Bodies) -> dict[str, Any]:
    """One field, and part of the name of one of its values (Raw)."""
    schema = bodies["get_work_package_schema"]
    key = next(
        k for k, v in schema.items() if k[-1:].isdigit() and v["name"][9:] == "finish"
    )
    return {**_custom_fields_of(bodies), "field": key, "value_contains": "aw"}


def _form_refused(*args: Any, **kwargs: Any) -> Any:
    """The create form for a key that may not create work packages, as
    recorded (error_403_custom_fields_form)."""
    raise OpenProjectAPIError(403, "You are not authorized to access this resource.")


def _listed_work_packages(**given: Any) -> Callable[[Bodies], dict[str, Any]]:
    """The recorded list's project, its first page of 5, and ``given``: the
    filters of the case, each a value or a function of the bodies."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        first = bodies["get_work_packages"]["_embedded"]["elements"][0]
        listed = {"project_id": _project_of(first), "offset": 0, "page_size": 5}
        return listed | {
            name: value(bodies) if callable(value) else value
            for name, value in given.items()
        }

    return arguments


# --- sprints (#277 area 6) --------------------------------------------------------
#
# Recorded on 17 and 18 only (sprints need 17.3; 15 and 16 skip): a sprint
# in progress and one in planning, a project's sprints and every sprint, the
# active sprint's work packages and the project's backlog
# (tests/contract/record_fixtures.py).

# A sprint's status is a URN with a fixed set of values: the check changes it
# only to the others (ADR 0006, Q6).
_SPRINT_STATUS = "urn:openproject-org:api:v3:sprints:status:"
# The project statuses OpenProject 15-18 link (Project.status_code; #484),
# and none.
_PROJECT_STATUSES = (
    *(
        "/api/v3/project_statuses/" + code
        for code in (
            "on_track",
            "at_risk",
            "off_track",
            "not_started",
            "finished",
            "discontinued",
        )
    ),
    None,
)
_SPRINT_STATUSES = tuple(
    _SPRINT_STATUS + value for value in ("in_planning", "active", "completed")
)


def _sprint_project(sprint: Bodies) -> int | None:
    return id_of_href(sprint["_links"]["definingWorkspace"]["href"])


def _listed_sprints(
    *, status: str | None, scoped: bool
) -> Callable[[Bodies], dict[str, Any]]:
    """The recorded sprints as the recorded call read them: the project's
    (``scoped``: sprints_collection) or every sprint (sprints_all_collection,
    read without a project), a page of 25 from the start (the recordings
    hold fewer), and ``status``: the filter of the case."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        given: dict[str, Any] = {"offset": 0, "page_size": 25}
        if scoped:
            first = bodies["get_sprints"]["_embedded"]["elements"][0]
            given["project_id"] = _sprint_project(first)
        return given | ({"status": status} if status else {})

    return arguments


def _sprint_of(bodies: Bodies) -> dict[str, Any]:
    """The recorded sprint's work packages: the sprint of the first one,
    open and closed, the default page."""
    first = bodies["get_work_packages"]["_embedded"]["elements"][0]
    return {
        "sprint_id": id_of_href(first["_links"]["sprint"]["href"]),
        "active_only": False,
        "page_size": 50,
    }


def _backlog_of(bodies: Bodies) -> dict[str, Any]:
    """The recorded backlog: the first work package's project, open work,
    the default page."""
    first = bodies["get_work_packages"]["_embedded"]["elements"][0]
    return {"project_id": _project_of(first), "active_only": True, "page_size": 50}


# --- work-package writes (#277 area 8) --------------------------------------------
#
# Recorded on 15-18 (tests/contract/record_fixtures.py): a work package
# created with a subject alone; a child created without dates, which takes
# its parent's; a milestone created with a start and a due date, which keeps
# the due date; the child updated with an assignee and a version, then with
# new dates; the milestone updated to schedule_manually=false, which
# OpenProject keeps manual; a work package's percentage done updated; a
# comment posted; and a delete. Each update reads the work package as it was
# before (``get_work_package``).

# What the rescheduling check of a write reads (#176), the same before and
# after it: no other work package the API key can see moves with the one
# written, so the answer says none depend on it. Its text and JSON for work
# packages that moved are the samples' (tests/result_samples.py).
NOTHING_MOVES = {
    "get_work_packages": EMPTY_COLLECTION,
    "list_work_package_relations": EMPTY_COLLECTION,
}


def custom_field_schema(bodies: Bodies, href: str) -> dict[str, Any]:
    """The schema of the work package an update read before it
    (``get_work_package``), as far as an update reads it: the name of each
    of its custom fields, for those a move hid or a type change removed
    (#568). No recording has a
    work package schema with a custom field: the names are made up, in the
    shape every form's schema gives a field (``name``)."""
    before = bodies["get_work_package"]
    keys = {*before, *(before.get("_links") or {})}
    return {
        "_type": "Schema",
        **{
            key: {"type": "String", "name": f"Contract field {key[11:]}"}
            for key in keys
            if re.fullmatch(r"customField\d+", key)
        },
    }


# What an update reads: nothing moves, and the schema names the custom fields
# a move hid or a type change removed.
UPDATE_READS = {**NOTHING_MOVES, "get_by_href": custom_field_schema}


def _created_work_package(
    *, parent: bool = False, dates: bool = False, category: bool = False
):
    """The call that created the recorded work package: its project, subject
    and type as stored, the parent of a child, a milestone's two dates
    (the recording gave both; a milestone keeps one), and its category."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        created = bodies["create_work_package"]
        given: dict[str, Any] = {
            "project_id": _project_of(created),
            "subject": created["subject"],
            "type_id": id_of_href(created["_links"]["type"]["href"]),
        }
        if parent:
            given["parent_id"] = id_of_href(created["_links"]["parent"]["href"])
        if dates:
            given |= {"start_date": "2027-03-01", "due_date": "2027-03-05"}
        if category:
            given["category_id"] = id_of_href(created["_links"]["category"]["href"])
        return given

    return arguments


def _updated_work_package(
    *fields: str, clear: tuple[str, ...] = ()
) -> Callable[[Bodies], dict[str, Any]]:
    """The update that gave the recorded work package ``fields`` as stored:
    "assignee", "version", "dates", "schedule_manually" (to false),
    "percentage_done" or "project" (a move); and emptied ``clear``, fields
    the recorded answer holds empty."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        updated = bodies["update_work_package"]
        links = updated["_links"]
        given: dict[str, Any] = {"work_package_id": updated["id"]}
        if "assignee" in fields:
            given["assignee_id"] = id_of_href(links["assignee"]["href"])
        if "version" in fields:
            versions = [links.get("version"), *(links.get("targetVersions") or [])]
            hrefs = [v["href"] for v in versions if v and v.get("href")]
            given["version_id"] = id_of_href(hrefs[0])
        if "dates" in fields:
            given |= {
                "start_date": updated["startDate"],
                "due_date": updated["dueDate"],
            }
        if "schedule_manually" in fields:
            given["schedule_manually"] = False
        if "percentage_done" in fields:
            given["percentage_done"] = updated["percentageDone"]
        if "project" in fields:
            given["project_id"] = _project_of(updated)
        if clear:
            given["clear"] = list(clear)
        return given

    return arguments


def _deleted_work_package(bodies: Bodies) -> dict[str, Any]:
    """The work package every recorded relation involves, deleted: its
    relations go with it, and the work packages at their other end stay."""
    elements = bodies["list_work_package_relations"]["_embedded"]["elements"]
    ends = [
        {id_of_href(rel["_links"][side]["href"]) for side in ("from", "to")}
        for rel in elements
    ]
    (work_package_id,) = set.intersection(*ends)
    return {"work_package_id": work_package_id}


def _comment_of(bodies: Bodies) -> dict[str, Any]:
    """The comment as posted on the recorded work package."""
    posted = bodies["add_work_package_comment"]
    return {
        "work_package_id": id_of_href(posted["_links"]["workPackage"]["href"]),
        "comment": posted["comment"]["raw"],
        "internal": False,
    }


def _edited_comment(bodies: Bodies) -> dict[str, Any]:
    """The recorded edit: the comment read before it, and the text sent."""
    before = bodies["get_activity"]
    return {
        "work_package_id": id_of_href(before["_links"]["workPackage"]["href"]),
        "activity_id": before["id"],
        "comment": bodies["update_work_package_comment"]["comment"]["raw"],
    }


# --- relations (#277 area 9) -------------------------------------------------------
#
# Recorded on 15-18 (tests/contract/record_fixtures.py): a follows relation
# with a lag and a description, read and created; one created as precedes,
# which OpenProject stores as follows with the two work packages swapped
# (#172); a relates one; the first after an update of its lag and
# description; and the relations of their common work package.

# A relation's type is one of a fixed set: the check changes it only to the
# others (ADR 0006, Q6).
RELATION_TYPES = get_args(RelationType)


# What the rescheduling check of a write reads (#176), the same before and
# after it, as on a live instance: the relation's successor, which the
# recorded relation embeds, and no work package that depends on it. So the
# write's answer says "(1 related work package checked)". Its text and JSON
# for work packages that moved are the samples' (tests/result_samples.py).
def successor_answers(method: str) -> dict[str, Any]:
    """The ``fixed`` answers of the check of a write whose relation is the
    recorded body of ``method``."""

    def get_work_packages(
        bodies: Bodies, *args: Any, filters: str | None = None, **kwargs: Any
    ) -> dict[str, Any]:
        relation = bodies[method]
        follower = relation_queries.successor(relation)
        asked = {
            int(value)
            for query in json.loads(filters or "[]")
            for value in query.get("id", {}).get("values", [])
        }
        found = [
            work_package
            for work_package in relation.get("_embedded", {}).values()
            if work_package.get("id") == follower and follower in asked
        ]
        # The successor by its ID; it has no children.
        return {
            "_type": "Collection",
            "total": len(found),
            "count": len(found),
            "_embedded": {"elements": found},
        }

    return {
        "get_work_packages": get_work_packages,
        "list_work_package_relations": EMPTY_COLLECTION,
    }


def _end(relation: Bodies, side: str) -> int | None:
    return id_of_href(relation["_links"][side]["href"])


def _relation_id(method: str) -> Callable[[Bodies], dict[str, Any]]:
    return lambda bodies: {"relation_id": bodies[method]["id"]}


def _created_relation(
    *, asked: str | None = None
) -> Callable[[Bodies], dict[str, Any]]:
    """The call that created the recorded relation: its ends, type, lag and
    description as stored, or, for one asked for as ``asked`` ("precedes"),
    the ends the other way round, as the call gave them (#172)."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        relation = bodies["create_work_package_relation"]
        ends = (_end(relation, "from"), _end(relation, "to"))
        if asked is not None:
            ends = ends[::-1]
        given: dict[str, Any] = {
            "from_id": ends[0],
            "to_id": ends[1],
            "type": asked or relation["type"],
        }
        if relation.get("lag") is not None:
            given["lag"] = relation["lag"]
        if relation.get("description"):
            given["description"] = relation["description"]
        return given

    return arguments


def _updated_relation(bodies: Bodies) -> dict[str, Any]:
    """The update that gave the recorded relation its lag and description."""
    relation = bodies["update_work_package_relation"]
    return {
        "relation_id": relation["id"],
        "lag": relation["lag"],
        "description": relation["description"],
    }


def _listed_relations(bodies: Bodies) -> dict[str, Any]:
    """The relations of the work package every recorded one involves."""
    elements = bodies["list_work_package_relations"]["_embedded"]["elements"]
    common = set.intersection(
        *({_end(rel, "from"), _end(rel, "to")} for rel in elements)
    )
    (work_package_id,) = common
    return {"work_package_id": work_package_id}


def _relation_candidates(*, query: bool) -> Callable[[Bodies], dict[str, Any]]:
    """The recorded call's work package, type and query, read from the
    filters OpenProject echoes in the collection's self href (the
    ``relatable`` filter's operator and value, the ``typeahead`` filter's
    value); its first page. Without ``query``, the same list unmatched."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        href = bodies["list_relation_candidates"]["_links"]["self"]["href"]
        (raw,) = parse_qs(urlsplit(href).query)["filters"]
        filters = {
            key: value for item in json.loads(raw) for key, value in item.items()
        }
        return {
            "work_package_id": int(filters["relatable"]["values"][0]),
            "type": filters["relatable"]["operator"],
            "query": filters["typeahead"]["values"][0] if query else None,
            "offset": 0,
            "page_size": 20,
        }

    return arguments


# --- watchers ----------------------------------------------------------------------


def _watched(bodies: Bodies) -> dict[str, Any]:
    """The recorded collection's work package, from its self href
    (/api/v3/work_packages/<id>/watchers)."""
    href = bodies["list_work_package_watchers"]["_links"]["self"]["href"]
    return {"work_package_id": id_of_href(href.removesuffix("/watchers"))}


def _listed_meetings(timing: str) -> Callable[[Bodies], dict[str, Any]]:
    """The first page of the ``timing`` meetings of the recorded project."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        elements = bodies["get_meetings"]["_embedded"]["elements"]
        links = elements[0]["_links"] if elements else {"project": {"href": "/7421"}}
        return {
            "project_id": id_of_href(links["project"]["href"]),
            "timing": timing,
            "offset": 0,
            "page_size": 20,
        }

    return arguments


def _meeting_page(offset: int, page_size: int) -> Callable[[Bodies], dict[str, Any]]:
    return lambda bodies: {
        "meeting_id": bodies["get_meeting"]["id"],
        "offset": offset,
        "page_size": page_size,
    }


def _created_meeting(bodies: Bodies) -> dict[str, Any]:
    """The arguments that created the recorded meeting."""
    meeting = bodies["create_meeting"]
    return {
        "project_id": id_of_href(meeting["_links"]["project"]["href"]),
        "title": meeting["title"],
        "starts_at": datetime.fromisoformat(meeting["startTime"]),
        "duration_hours": 1.5,
        "location": meeting["location"],
    }


def _updated_meeting(bodies: Bodies) -> dict[str, Any]:
    """The arguments that opened the recorded meeting and replaced its
    participants."""
    meeting = bodies["update_meeting"]
    people = meeting["_links"]["participants"]
    return {
        "meeting_id": meeting["id"],
        "state": "open",
        "participant_ids": [id_of_href(person["href"]) for person in people],
    }


def _written_item(method: str, **arguments: Any) -> Callable[[Bodies], dict[str, Any]]:
    """An agenda tool's arguments for the recorded item of ``method``."""

    def given(bodies: Bodies) -> dict[str, Any]:
        found = {"meeting_id": bodies["get_meeting"]["id"], **arguments}
        if method != "create_meeting_agenda_item":
            found["agenda_item_id"] = bodies[method]["id"]
        return found

    return given


_EMPTY: Mapping[str, Any] = {"_embedded": {"elements": []}}
_MEETING_KINDS = {
    "_embedded.elements[].itemType": ("simple", "work_package"),
    "_embedded.elements[]._embedded.outcomes[].kind": (
        "information",
        "decision",
        "work_package",
    ),
}
_MEETING_ITEM_KINDS = {
    "itemType": ("simple", "work_package"),
    "_embedded.outcomes[].kind": ("information", "decision", "work_package"),
}


def _available_watchers(bodies: Bodies) -> dict[str, Any]:
    """The recorded call's page, from the collection's self href, which names
    the users OpenProject filtered, not the work package."""
    href = bodies["list_available_watchers"]["_links"]["self"]["href"]
    query = parse_qs(urlsplit(href).query)
    page_size = int(query["pageSize"][0])
    offset = (int(query["offset"][0]) - 1) * page_size
    return {"work_package_id": 7411, "offset": offset, "page_size": page_size}


# --- file links -------------------------------------------------------------------

_FILE_STATES = tuple(
    f"urn:openproject-org:api:v3:file-links:{state}"
    for state in (
        "permission:ViewAllowed",
        "permission:ViewNotAllowed",
        "NotFound",
        "Error",
    )
)
_SIGN_INS = tuple(
    f"urn:openproject-org:api:v3:storages:authorization:{state}"
    for state in ("NotConnected", "FailedAuthorization", "Connected", "Error")
)


def _linked_files(bodies: Bodies) -> dict[str, Any]:
    return {"work_package_id": 7411, "offset": 0, "page_size": 20}


def _file_address(bodies: Bodies, file_link_id: int) -> str:
    return f"https://files.example.test/index.php/f/{file_link_id}?openfile=1"


# --- saved queries -----------------------------------------------------------------


def _listed_queries(bodies: Bodies) -> dict[str, Any]:
    """The recorded collection's project, from the filter in its self href."""
    href = bodies["list_queries"]["_links"]["self"]["href"]
    filters = json.loads(parse_qs(urlsplit(href).query)["filters"][0])
    return {
        "project_id": int(filters[0]["project_id"]["values"][0]),
        "offset": 1,
        "page_size": 2,
    }


def _query_run(offset: int, page_size: int) -> Callable[[Bodies], dict[str, Any]]:
    return lambda bodies: {
        "query_id": bodies["run_query"]["id"],
        "offset": offset,
        "page_size": page_size,
    }


# --- notifications -----------------------------------------------------------------


def _listed_notifications(show: str) -> Callable[[Bodies], dict[str, Any]]:
    """The recorded call's page. The reason and the project only narrow it."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        return {
            "show": show,
            "reasons": None,
            "project_id": None,
            "offset": 0,
            "page_size": 20,
        }

    return arguments


MARKS = {"mark_notifications_read": True, "mark_notifications_unread": True}


def _marked(read: bool) -> Callable[[Bodies], dict[str, Any]]:
    """The notifications the recording read back."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        elements = bodies["get_notifications"]["_embedded"]["elements"]
        return {"notification_ids": [n["id"] for n in elements], "read": read}

    return arguments


# --- projects ---------------------------------------------------------------------


def _listed_projects(
    *, hierarchy: bool, active_only: bool = False
) -> Callable[[Bodies], dict[str, Any]]:
    """The recorded list's arguments: recorded without filters (every
    project, archived ones too), shown flat or as a tree."""
    return lambda bodies: {
        "active_only": active_only,
        "show_hierarchy": hierarchy,
        "name_contains": None,
        "parent_id": None,
    }


def _first_project(bodies: Bodies) -> Bodies:
    element: Bodies = bodies["get_all_projects"]["_embedded"]["elements"][0]
    return element


def _listed_subprojects(bodies: Bodies) -> dict[str, Any]:
    """The active subprojects of the recorded subproject's parent."""
    parent = _first_project(bodies)["_links"]["parent"]["href"]
    return {
        "active_only": True,
        "show_hierarchy": False,
        "name_contains": None,
        "parent_id": id_of_href(parent),
    }


def _listed_workspaces(*, hierarchy: bool) -> Callable[[Bodies], dict[str, Any]]:
    """The active projects whose name holds the recorded workspaces' tag
    (OpenProject 17+: a portfolio, a program in it, and a project in that)."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        identifier = _first_project(bodies)["identifier"]
        return {
            "active_only": True,
            "show_hierarchy": hierarchy,
            "name_contains": identifier.rsplit("-", 1)[-1],
            "parent_id": None,
        }

    return arguments


def _searched_work_packages(bodies: Bodies) -> dict[str, Any]:
    """The recorded search: "Contract", open work packages of the first
    result's project, its first page of 5."""
    first = bodies["get_work_packages"]["_embedded"]["elements"][0]
    return {
        "query": "Contract",
        "project_id": _project_of(first),
        "active_only": True,
        "offset": 0,
        "page_size": 5,
    }


# A search that finds nothing, as OpenProject answers it: no recording holds
# one, so the answer is fixed. Its case lets the parity check change the
# arguments the empty answer states (the query, the project, the open-only
# flag) and the offset, which no recorded search shows alone (#277 area 5,
# decision 4 (a)). A work package without children gets the same answer: its
# case changes the offset, so an empty list past the end must give its total
# of 0.
EMPTY_WORK_PACKAGES = {
    "_type": "Collection",
    "total": 0,
    "count": 0,
    "pageSize": 5,
    "offset": 1,
    "_embedded": {"elements": []},
}


def _searched_nothing(bodies: Bodies) -> dict[str, Any]:
    """A search for a subject no work package has, open work packages of
    one project, its first page of 5."""
    return {
        "query": "Periscope",
        "project_id": 7,
        "active_only": True,
        "offset": 0,
        "page_size": 5,
    }


def _no_children(bodies: Bodies) -> dict[str, Any]:
    """The children of a work package that has none, the first page of 5."""
    return {"work_package_id": 9, "offset": 0, "page_size": 5}


# The other values of a work package's % complete: 0 and none (null) read
# differently ("0%", "not set"), and a value of a list or detail that has
# one is changed to each (ADR 0006, Q6).
_PROGRESS = (0, 80, None)


def _children_of(bodies: Bodies) -> dict[str, Any]:
    """The children of the recorded parent, the first child's parent."""
    first = bodies["list_work_package_children"]["_embedded"]["elements"][0]
    parent = first["_links"]["parent"]["href"]
    return {"work_package_id": id_of_href(parent), "offset": 0, "page_size": 5}


def _created_project(bodies: Bodies) -> dict[str, Any]:
    """The arguments that created the recorded project, under its parent."""
    project = bodies["create_project"]
    arguments = {
        "name": project["name"],
        "identifier": project["identifier"],
        "parent_id": id_of_href(project["_links"]["parent"]["href"]),
    }
    if project["description"]["raw"]:
        arguments["description"] = project["description"]["raw"]
    return arguments


def _updated_project(bodies: Bodies) -> dict[str, Any]:
    """The recorded update: the name, and the project made public."""
    project = bodies["update_project"]
    return {"project_id": project["id"], "name": project["name"], "public": True}


# create_project reads the parent first, to refuse an archived one: an active
# parent, whatever its ID. Fixed, so the parity check doesn't archive it.
ACTIVE_PARENT = {"_type": "Project", "id": 1, "active": True}


def _copied_project(*, parts: list[str] | None) -> Callable[[Bodies], dict[str, Any]]:
    """The recorded copy (#571): the template the form belongs to, whose ID
    is in its self href (".../projects/3/copy/form"), the copy's name,
    identifier and parent, and the parts to copy (None: every one)."""

    def arguments(bodies: Bodies) -> dict[str, Any]:
        form = bodies["get_project_copy_form"]["_links"]["self"]["href"]
        project = bodies["get_project"]
        given = {
            "template_id": int(form.rstrip("/").split("/")[-3]),
            "name": project["name"],
            "identifier": project["identifier"],
            "parent_id": id_of_href(project["_links"]["parent"]["href"]),
        }
        if parts is not None:
            given["copy"] = parts
        return given

    return arguments


def _copy_job_id(bodies: Bodies, *args: Any, **kwargs: Any) -> str:
    """The ID of the copy's job, as the copy's redirect names it: the
    recorded job status's."""
    return str(bodies["get_job_status"]["jobId"])


RESULT_CASES: tuple[ResultCase, ...] = (
    # news
    ResultCase("list_news", {"get_news": "news_collection"}, _listed_news),
    ResultCase("get_news", {"get_news_item": "news"}, _news_id("get_news_item")),
    ResultCase("create_news", {"create_news": "news_created"}, _created_news),
    ResultCase(
        "update_news",
        {"update_news": "news_updated"},
        _updated_news(summary=True),
        label="with summary",
    ),
    ResultCase(
        "update_news",
        {"update_news": "news_updated"},
        _updated_news(summary=False),
        label="without summary",
    ),
    ResultCase(
        "delete_news",
        arguments=lambda bodies: {"news_id": 7},
        fixed={"delete_news": True},
    ),
    # versions: an admin's list, and a member's, which holds a version shared
    # by a project the member can't see
    ResultCase(
        "list_versions",
        {"get_versions": "versions_collection"},
        _listed_versions("get_versions"),
        label="admin key",
    ),
    ResultCase(
        "list_versions",
        {"get_versions": "versions_collection_member"},
        _listed_versions("get_versions"),
        label="member key",
    ),
    ResultCase(
        "create_version",
        {"create_version": "version_created"},
        _created_version(minimal=False),
        label="every field",
    ),
    ResultCase(
        "create_version",
        {"create_version": "version_created_minimal"},
        _created_version(minimal=True),
        label="name only",
    ),
    ResultCase("get_version", {"get_version": "version"}, _version_id("get_version")),
    # update_version reads the version first when the call gives a sharing,
    # and after a narrower one which of its work packages lost it (#58):
    # here, every one the recorded collection holds.
    ResultCase(
        "update_version",
        {
            "get_version": "version",
            "update_version": "version_updated",
            "get_all_work_packages": "work_packages_collection",
        },
        _updated_version,
        fixed={"get_work_packages": NO_WORK_PACKAGES},
        label="every field",
    ),
    ResultCase(
        "update_version",
        {
            "get_version": "version",
            "update_version": "version_updated_cleared",
            "get_all_work_packages": "work_packages_collection",
        },
        _cleared_version,
        fixed={"get_work_packages": NO_WORK_PACKAGES},
        label="cleared",
    ),
    ResultCase(
        "update_version",
        {
            "update_version": "version_updated_cleared",
            "get_all_work_packages": "work_packages_collection",
        },
        _cleared_version,
        fixed={
            "get_version": _defined_elsewhere,
            "get_work_packages": NO_WORK_PACKAGES,
        },
        label="narrowed sharing",
    ),
    ResultCase(
        "delete_version",
        arguments=lambda bodies: {"version_id": 7},
        fixed={"delete_version": True},
    ),
    # connection: an admin's key (the version reported), a member's (not
    # reported), and the System user's
    *(
        ResultCase(
            "test_connection",
            {"test_connection": root, "check_permissions": me},
            label=label,
        )
        for label, root, me in (
            ("admin key", "root", "users_me"),
            ("member key", "root_member", "users_me_member"),
            ("System user", "root", "users_me_system"),
        )
    ),
    *(
        ResultCase("check_permissions", {"check_permissions": me}, label=label)
        for label, me in (
            ("admin key", "users_me"),
            ("member key", "users_me_member"),
            ("System user", "users_me_system"),
        )
    ),
    # attachments: a work package's two (one described), one alone, the
    # uploads with and without a description, by path and by content, a
    # download returned as text (whole and cut), as base64 and saved to a
    # file, and a delete
    ResultCase(
        "list_attachments",
        {"list_work_package_attachments": "attachments_collection"},
        _listed_attachments,
    ),
    *(
        ResultCase(
            "get_attachment",
            {"get_attachment": fixture},
            lambda bodies: {"attachment_id": bodies["get_attachment"]["id"]},
            label=label,
        )
        for label, fixture in (
            ("without description", "attachment"),
            ("with description", "attachment_uploaded_described"),
            ("on a wiki page", "wiki_page_attachment"),
        )
    ),
    # a wiki page (#539): the recorder reads it before it attaches a file,
    # so its attachments are []; tests/test_wiki_pages.py maps it with the
    # recorded file too
    ResultCase(
        "get_wiki_page",
        {"get_wiki_page": "wiki_page"},
        lambda bodies: {"wiki_page_id": bodies["get_wiki_page"]["id"]},
    ),
    *(
        ResultCase(
            "upload_attachment",
            {"upload_attachment": fixture},
            _uploaded(described=described),
            label=label,
            values={"argument file_path": (str(OTHER_FILE),)},
        )
        for label, fixture, described in (
            ("without description", "attachment_uploaded", False),
            ("with description", "attachment_uploaded_described", True),
        )
    ),
    # the same file, its content in the call (#297)
    ResultCase(
        "upload_attachment",
        {"upload_attachment": "attachment_uploaded_described"},
        _uploaded_as(content_text=ATTACHMENT_TEXT.decode()),
        label="as text",
    ),
    ResultCase(
        "upload_attachment",
        {"upload_attachment": "attachment_uploaded_described"},
        _uploaded_as(content_base64=ATTACHMENT_BASE64),
        label="as base64",
        values={"argument content_base64": ("b3RoZXI=",)},
    ),
    ResultCase(
        "upload_attachment",
        {"upload_wiki_page_attachment": "wiki_page_attachment_uploaded"},
        _uploaded_to_wiki_page,
        label="to a wiki page",
        values={"argument file_path": (str(OTHER_FILE),)},
    ),
    *(
        ResultCase(
            "download_attachment",
            arguments=lambda bodies, given=given: dict(given),
            fixed={"download_attachment": DOWNLOAD},
            label=label,
        )
        for label, given in (
            ("inline", {"attachment_id": DOWNLOADED_ID, "max_inline_chars": 50000}),
            ("cut", {"attachment_id": DOWNLOADED_ID, "max_inline_chars": 10}),
            (
                "saved",
                {
                    "attachment_id": DOWNLOADED_ID,
                    "save_path": str(SAVED / "contract.txt"),
                },
            ),
        )
    ),
    # as base64 the tool reads the size from the metadata first; the answer's
    # own facts all come from the download (#297)
    ResultCase(
        "download_attachment",
        arguments=lambda bodies: {"attachment_id": DOWNLOADED_ID, "as_base64": True},
        fixed={
            "download_attachment": DOWNLOAD,
            "get_attachment": {
                "fileName": DOWNLOAD["file_name"],
                "fileSize": len(ATTACHMENT_TEXT),
            },
        },
        label="as base64",
    ),
    ResultCase(
        "delete_attachment",
        arguments=lambda bodies: {"attachment_id": DOWNLOADED_ID},
        fixed={"delete_attachment": True},
    ),
    # time entries: a work package's and a project's, the entry logged, then
    # updated, a delete, and the activities of a work package's and a
    # project's form
    ResultCase(
        "list_time_entries",
        {"get_time_entries": TIME_ENTRIES},
        _listed_time_entries,
        label="work package",
    ),
    ResultCase(
        "list_time_entries",
        {"get_time_entries": "time_entries_by_project"},
        _project_time_entries,
        label="project",
    ),
    ResultCase(
        "create_time_entry", {"create_time_entry": "time_entry_created"}, _logged_time
    ),
    ResultCase(
        "update_time_entry",
        {"update_time_entry": "time_entry_updated"},
        _updated_time_entry,
    ),
    ResultCase(
        "delete_time_entry",
        arguments=lambda bodies: {"time_entry_id": 1},
        fixed={"delete_time_entry": True},
    ),
    *(
        ResultCase(
            "list_time_entry_activities",
            {"get_time_entry_activities": form},
            _activities_scope,
            label=label,
        )
        for label, form in (
            ("work package", "time_entry_form_work_package"),
            ("project", "time_entry_form_project"),
        )
    ),
    # users and roles: an admin's list (recorded without filters), a user as
    # an admin sees them, a member's own user as the member sees it (no
    # admin flag), the System user (no email, an empty login), and the roles
    ResultCase(
        "list_users",
        {"get_users": "users_collection"},
        lambda bodies: {"name": None, "status": None},
    ),
    *(
        ResultCase("get_user", {"get_user": fixture}, _user_id, label=label)
        for label, fixture in (
            ("admin key", "user"),
            ("member key", "users_me_member"),
            ("System user", "users_me_system"),
        )
    ),
    ResultCase("list_roles", {"get_roles": "roles_collection"}),
    ResultCase(
        "get_role",
        {"get_role": "role", "get_roles": "roles_collection"},
        _role_id,
    ),
    # memberships: a user's (one of them global, outside projects) and a
    # project's, one alone, a user and a group added, an update of the roles
    # and a delete
    *(
        ResultCase(
            "list_memberships",
            {"get_memberships": fixture},
            _listed_memberships(by=by),
            label=label,
        )
        for label, fixture, by in (
            ("by user", "memberships_collection", "user_id"),
            ("by project", "memberships_collection_project", "project_id"),
        )
    ),
    ResultCase(
        "get_membership",
        {"get_membership": "membership"},
        lambda bodies: {"membership_id": bodies["get_membership"]["id"]},
    ),
    *(
        ResultCase(
            "create_membership",
            {"create_membership": fixture},
            _created_membership,
            label=label,
        )
        for label, fixture in (
            ("user", "membership_created"),
            ("group", "membership_group_created"),
        )
    ),
    ResultCase(
        "update_membership",
        {"update_membership": "membership_updated"},
        _updated_membership,
    ),
    ResultCase(
        "delete_membership",
        arguments=lambda bodies: {"membership_id": 5},
        fixed={"delete_membership": True},
    ),
    # work packages: a project's, its overdue ones, the same counted as due
    # soon, its top-level ones (op-mcp checks the parent itself) and with a
    # progress filter (a notice); a search, and one that finds nothing; one
    # work package with children, a child, a milestone and a plain one; a
    # parent's children, and a work package without any. Their % complete
    # also goes to 0 and to none (_PROGRESS).
    *(
        ResultCase(
            "list_work_packages",
            {"get_work_packages": fixture, "get_statuses": "statuses_collection"},
            _listed_work_packages(**given),
            label=label,
            values={"_embedded.elements[].percentageDone": _PROGRESS},
        )
        for label, fixture, given in (
            ("all", "work_packages_collection", {}),
            ("overdue", "work_packages_overdue_collection", {"overdue_only": True}),
            ("due soon", "work_packages_overdue_collection", {"due_within_days": 30}),
            ("top level", "work_packages_overdue_collection", {"no_parent_only": True}),
            ("progress", "work_packages_collection", {"percentage_done_min": 10}),
            (
                "by category",
                "work_packages_by_category",
                {"category_ids": _categorised},
            ),
        )
    ),
    ResultCase(
        "search_work_packages",
        {
            "get_work_packages": "work_packages_search_collection",
            "get_statuses": "statuses_collection",
        },
        _searched_work_packages,
        values={"_embedded.elements[].percentageDone": _PROGRESS},
    ),
    ResultCase(
        "search_work_packages",
        arguments=_searched_nothing,
        fixed={"get_work_packages": EMPTY_WORK_PACKAGES},
        label="nothing found",
    ),
    *(
        ResultCase(
            "get_work_package",
            {"get_work_package": fixture},
            lambda bodies: {"work_package_id": bodies["get_work_package"]["id"]},
            label=label,
            values={"percentageDone": _PROGRESS},
        )
        for label, fixture in (
            ("parent", "work_package_full"),
            ("child", "work_package_child"),
            ("milestone", "work_package_milestone"),
            ("plain", "work_package"),
            ("category", "work_package_with_category"),
        )
    ),
    ResultCase(
        "list_work_package_children",
        {
            "list_work_package_children": "work_package_children_collection",
            "get_statuses": "statuses_collection",
        },
        _children_of,
    ),
    ResultCase(
        "list_work_package_children",
        arguments=_no_children,
        fixed={"list_work_package_children": EMPTY_WORK_PACKAGES},
        label="no children",
    ),
    # saved queries (#54): a project's, and none; what one finds, grouped with
    # sums, in manual order (which op-mcp pages itself), someone else's public
    # one, and one without filters
    ResultCase(
        "list_queries",
        {"list_queries": "queries_collection", "list_views": "views_collection"},
        _listed_queries,
    ),
    ResultCase(
        "list_queries",
        {"list_queries": "queries_collection_empty"},
        lambda bodies: {"project_id": 7421, "offset": 0, "page_size": 50},
        label="none",
    ),
    *(
        ResultCase(
            "run_query",
            {"run_query": fixture, "get_statuses": "statuses_collection"},
            _query_run(*page),
            label=label,
            values={"_embedded.results._embedded.elements[].percentageDone": _PROGRESS},
        )
        for label, fixture, page in (
            ("grouped", "query_run_grouped", (0, 2)),
            ("by hand", "query_run_by_hand", (1, 2)),
            ("public", "query_run_public", (0, 20)),
            ("no filters", "query_run_dropped_filter", (0, 20)),
        )
    ),
    # work-package reference lists, activities and allowed values (#277 area
    # 7): every type and one project's (17+: also under /workspaces), the
    # statuses, the priorities; a work package's activities, and none; an
    # edit form as it is (the default fields, and every kind of field), with
    # a type, a status, its own project or a blank subject proposed, with a
    # version, and a project's create form with its type and status (17+:
    # also under /workspaces)
    ResultCase(
        "list_types",
        {"get_types": "types_collection"},
        lambda bodies: {"project_id": None},
        label="every type",
    ),
    *(
        ResultCase("list_types", {"get_types": fixture}, _typed_project, label=label)
        for label, fixture in (
            ("project", "types_project_collection"),
            ("workspace", "types_workspace_collection"),
        )
    ),
    # a project's categories (17+: under /workspaces), and none (#57)
    ResultCase(
        "list_categories", {"get_categories": "categories_collection"}, _categories_of
    ),
    ResultCase(
        "list_categories",
        arguments=lambda bodies: {"project_id": 3},
        fixed={"get_categories": EMPTY_COLLECTION},
        label="no categories",
    ),
    # a type's custom fields (#56): with the values they accept, for a key
    # that may not create work packages and so can't read them, and none
    ResultCase(
        "list_custom_fields",
        {
            "get_types": "custom_fields_types",
            "get_work_package_schema": "custom_fields_schema",
            "get_create_form": "custom_fields_form",
            "get_by_href": "custom_fields_users",
        },
        _custom_fields_of,
        values=_CUSTOM_FIELD_IDS,
    ),
    ResultCase(
        "list_custom_fields",
        {
            "get_types": "custom_fields_types",
            "get_work_package_schema": "custom_fields_schema",
            "get_create_form": "custom_fields_form",
        },
        _custom_field_searched,
        label="searched",
        # The multi-value list and the date field, on every recorded major.
        values={
            **_CUSTOM_FIELD_IDS,
            "argument field": ("customField10", "customField6"),
        },
    ),
    ResultCase(
        "list_custom_fields",
        {
            "get_types": "custom_fields_types",
            "get_work_package_schema": "custom_fields_schema_as_viewer",
        },
        _custom_fields_of,
        fixed={"get_create_form": _form_refused},
        label="as a viewer",
        values=_CUSTOM_FIELD_IDS,
    ),
    ResultCase(
        "list_custom_fields",
        {
            "get_types": "custom_fields_types",
            "get_work_package_schema": "custom_fields_schema_none",
        },
        _custom_fields_of,
        label="no custom fields",
        values={**_CUSTOM_FIELD_TYPES, "_embedded.elements[].id": (2,)},
    ),
    ResultCase("list_statuses", {"get_statuses": "statuses_collection"}),
    ResultCase("list_priorities", {"get_priorities": "priorities_collection"}),
    ResultCase(
        "list_work_package_activities",
        {
            "get_work_package_activities": "work_package_activities",
            "get_user": "users_me",
        },
        _activities_of,
    ),
    ResultCase(
        "list_work_package_activities",
        arguments=lambda bodies: {"work_package_id": 37},
        fixed={"get_work_package_activities": EMPTY_COLLECTION},
        label="none",
    ),
    *(
        ResultCase(
            "get_work_package_allowed_values",
            {
                "get_work_package": current,
                "get_work_package_form": form,
                "get_by_href": "allowed_assignees",
            },
            arguments,
            label=label,
        )
        for label, current, form, arguments in (
            ("edit form", "work_package", "work_package_form", _allowed_edit()),
            (
                "every kind",
                "work_package",
                "work_package_form",
                _allowed_edit(fields=EVERY_KIND),
            ),
            (
                "type change",
                "work_package_child",
                "work_package_form_type_change",
                _allowed_edit(propose="type"),
            ),
            (
                "status change",
                "work_package_child",
                "work_package_form_status_change",
                _allowed_edit(propose="status"),
            ),
            (
                "project proposed",
                "work_package",
                "work_package_form",
                _allowed_edit(propose="project"),
            ),
            (
                "invalid",
                "work_package_child",
                "work_package_form_invalid",
                _allowed_edit(),
            ),
            (
                "with version",
                "work_package_full",
                "work_package_form_with_version",
                _allowed_edit(),
            ),
        )
    ),
    *(
        ResultCase(
            "get_work_package_allowed_values",
            {"get_create_form": form, "get_by_href": "allowed_assignees"},
            _allowed_new,
            label=label,
        )
        for label, form in (
            ("create form", "work_package_create_form"),
            ("create form, workspace", "work_package_create_form_workspace"),
        )
    ),
    # work-package writes (#277 area 8): created bare, as a child that takes
    # its parent's dates, and as a milestone given two dates; updated with
    # links, with dates, with a scheduling mode OpenProject keeps and with a
    # percentage done that also clears the description (which the text then
    # gives as none); a comment; a delete that takes relations and logged
    # time with it
    *(
        ResultCase(
            "create_work_package",
            {"create_work_package": fixture},
            arguments,
            fixed=NOTHING_MOVES,
            label=label,
        )
        for label, fixture, arguments in (
            ("bare", "work_package_created", _created_work_package()),
            (
                "child",
                "work_package_child_created",
                _created_work_package(parent=True),
            ),
            (
                "milestone",
                "work_package_milestone_created",
                _created_work_package(dates=True),
            ),
            (
                "category",
                "work_package_with_category",
                _created_work_package(category=True),
            ),
        )
    ),
    *(
        ResultCase(
            "update_work_package",
            {"get_work_package": before, "update_work_package": after},
            _updated_work_package(*fields, clear=clear),
            fixed=UPDATE_READS,
            label=label,
        )
        for label, before, after, fields, clear in (
            (
                "links",
                "work_package_child_created",
                "work_package_updated_links",
                ("assignee", "version"),
                (),
            ),
            (
                "dates",
                "work_package_updated_links",
                "work_package_updated_dates",
                ("dates",),
                (),
            ),
            (
                "scheduling kept",
                "work_package_milestone_created",
                "work_package_schedule_mode_kept",
                ("schedule_manually",),
                (),
            ),
            (
                "percentage done",
                "work_package",
                "percentage_done_update_work_based",
                ("percentage_done",),
                # the recorded work package has no description
                ("description",),
            ),
            # a move: the category relinked to the target's of the same
            # name, and emptied where the target has none (#57, #571); the
            # second hides a custom field the target doesn't use (#568)
            (
                "move, category relinked",
                "work_package_with_category",
                "work_package_moved_category",
                ("project",),
                (),
            ),
            (
                "move, category emptied",
                "work_package_with_custom_field",
                "work_package_moved_dropping",
                ("project",),
                (),
            ),
        )
    ),
    ResultCase(
        "add_work_package_comment",
        {
            "add_work_package_comment": "activity_comment_created",
            "get_user": "users_me",
        },
        _comment_of,
    ),
    # a comment edited by its author (#59)
    ResultCase(
        "update_work_package_comment",
        {
            "get_activity": "activity_comment",
            "update_work_package_comment": "activity_comment_updated",
            "get_user": "users_me",
        },
        _edited_comment,
    ),
    ResultCase(
        "delete_work_package",
        {
            "get_work_package": "work_package",
            "list_work_package_relations": "relations_collection",
            "get_time_entries": TIME_ENTRIES,
        },
        _deleted_work_package,
        fixed={
            "delete_work_package": True,
            "get_work_packages": EMPTY_COLLECTION,
        },
    ),
    # projects: an admin's list (recorded without filters), flat and as a
    # tree; a member's list with a hidden parent, flat and as a tree; a
    # project's subprojects; OpenProject 17+'s workspaces (a
    # portfolio, a program in it, a project in that), flat and as a tree; a
    # project alone (top-level, a subproject, one with a hidden parent, a
    # program, a project in a program); a subproject and a project in a
    # program created; an update; a delete
    *(
        ResultCase(
            "list_projects",
            {"get_all_projects": fixture},
            arguments,
            label=label,
        )
        for label, fixture, arguments in (
            ("admin key", "projects_collection", _listed_projects(hierarchy=False)),
            (
                "admin key, tree",
                "projects_collection",
                _listed_projects(hierarchy=True),
            ),
            ("subprojects", "projects_collection_subprojects", _listed_subprojects),
            (
                "workspaces",
                "projects_collection_workspaces",
                _listed_workspaces(hierarchy=False),
            ),
            (
                "workspaces, tree",
                "projects_collection_workspaces",
                _listed_workspaces(hierarchy=True),
            ),
        )
    ),
    # A member's list: one project's parent href is the undisclosed URN. The
    # check changes it only to what OpenProject 15-18 send instead (no
    # parent, a listed project, one outside the list), not to a URN no answer
    # holds (ADR 0006, Q6).
    *(
        ResultCase(
            "list_projects",
            {"get_all_projects": "projects_collection_as_member"},
            _listed_projects(hierarchy=tree),
            label=label,
            values={
                "_embedded.elements[]._links.parent.href": (
                    None,
                    "/api/v3/projects/2",
                    "/api/v3/projects/99",
                )
            },
        )
        for label, tree in (("member key", False), ("member key, tree", True))
    ),
    *(
        ResultCase(
            "get_project",
            {"get_project": fixture},
            lambda bodies: {"project_id": bodies["get_project"]["id"]},
            label=label,
        )
        for label, fixture in (
            ("top-level", "project"),
            ("subproject", "project_subproject"),
            ("program", "project_program"),
            ("in a program", "project_in_program"),
        )
    ),
    # A project status and its explanation (#484): the check changes the
    # status href only to what OpenProject 15-18 send (another code, none).
    ResultCase(
        "get_project",
        {"get_project": "project_with_status"},
        lambda bodies: {"project_id": bodies["get_project"]["id"]},
        label="with a status",
        values={"_links.status.href": _PROJECT_STATUSES},
    ),
    # The parent href is the undisclosed URN: the check changes it only to
    # what OpenProject 15-18 send instead (no parent, a visible parent), not
    # to a URN no answer holds (ADR 0006, Q6).
    ResultCase(
        "get_project",
        {"get_project": "project_undisclosed_parent"},
        lambda bodies: {"project_id": bodies["get_project"]["id"]},
        label="hidden parent",
        values={"_links.parent.href": (None, "/api/v3/projects/2")},
    ),
    *(
        ResultCase(
            "create_project",
            {"create_project": fixture},
            _created_project,
            fixed={"get_project": ACTIVE_PARENT},
            label=label,
        )
        for label, fixture in (
            ("subproject", "project_created"),
            ("in a program", "project_created_in_program"),
        )
    ),
    ResultCase(
        "update_project",
        {"update_project": "project_updated"},
        _updated_project,
    ),
    # Archiving and restoring (#541). Both read the subprojects first: the
    # recorded list has one, archived, whose parent is the project.
    ResultCase(
        "archive_project",
        {
            "set_project_active": "project_archived",
            "get_all_projects": "projects_collection_archived",
        },
        arguments=lambda bodies: {"project_id": bodies["set_project_active"]["id"]},
    ),
    ResultCase(
        "unarchive_project",
        {
            "set_project_active": "project_unarchived",
            "get_all_projects": "projects_collection_archived",
        },
        arguments=lambda bodies: {"project_id": bodies["set_project_active"]["id"]},
    ),
    ResultCase(
        "delete_project",
        arguments=lambda bodies: {"project_id": 5},
        fixed={"delete_project": True},
    ),
    # The copy (#61): every part, and none (members left out, so a notice
    # says what that takes with it). A copy that still runs is a sample's.
    *(
        ResultCase(
            "copy_project",
            {
                "get_project_copy_form": "project_copy_form",
                "get_job_status": "job_status_ended",
                "get_project": "project_copied",
            },
            _copied_project(parts=parts),
            fixed={"copy_project": _copy_job_id},
            label=label,
        )
        for label, parts in (("every part", None), ("no part", []))
    ),
    # a project's budgets with what was spent: every cost, labor costs the
    # key may not see, and a budget without work (#63). The recorded sums are
    # one budget's; both budgets of the list get them
    *(
        ResultCase(
            "list_budgets",
            {"get_budgets": "budgets_collection", "get_cost_sums": sums},
            lambda bodies: {"project_id": 3, "offset": 0, "page_size": 20},
            label=label,
            # at most 50 a page: each budget costs a request
            values={"argument page_size": (30,)},
        )
        for label, sums in (
            ("spent", "budget_work_packages"),
            ("labor hidden", "budget_work_packages_as_member"),
            ("no work", "budget_work_packages_none"),
        )
    ),
    # a project's file storages, one in each folder mode, and none (#540)
    ResultCase(
        "list_project_storages",
        {"get_project_storages": "project_storages_collection"},
        lambda bodies: {
            "project_id": id_of_href(
                bodies["get_project_storages"]["_embedded"]["elements"][0]["_links"][
                    "project"
                ]["href"]
            )
        },
    ),
    ResultCase(
        "list_project_storages",
        {"get_project_storages": "project_storages_collection_empty"},
        lambda bodies: {"project_id": 3},
        label="no storage",
    ),
    # sprints: a project's, every one, and those in progress (the status
    # filter reads every sprint and keeps them); a sprint in progress and one
    # in planning, without dates; the sprint's work packages and the backlog
    *(
        ResultCase(
            "list_sprints",
            {"get_sprints": fixture},
            _listed_sprints(status=status, scoped=fixture == "sprints_collection"),
            label=label,
            values={"_embedded.elements[]._links.status.href": _SPRINT_STATUSES},
        )
        for label, fixture, status in (
            ("project", "sprints_collection", None),
            ("every sprint", "sprints_all_collection", None),
            ("active", "sprints_all_collection", "active"),
        )
    ),
    *(
        ResultCase(
            "get_sprint",
            {"get_sprint": fixture},
            lambda bodies: {"sprint_id": bodies["get_sprint"]["id"]},
            label=label,
            values={"_links.status.href": _SPRINT_STATUSES},
        )
        for label, fixture in (("active", "sprint"), ("planned", "sprint_planned"))
    ),
    ResultCase(
        "list_sprint_work_packages",
        {
            "get_work_packages": "sprint_work_packages_collection",
            "get_statuses": "statuses_collection",
        },
        _sprint_of,
    ),
    ResultCase(
        "list_backlog_work_packages",
        {
            "get_work_packages": "backlog_work_packages_collection",
            "get_statuses": "statuses_collection",
        },
        _backlog_of,
    ),
    # relations (#277 area 9): read, listed, created as follows, as precedes
    # (stored as follows the other way round) and as relates, updated, and
    # deleted, each write with its rescheduling check where its type
    # schedules
    ResultCase(
        "get_work_package_relation",
        {"get_work_package_relation": "relation"},
        _relation_id("get_work_package_relation"),
        values={"type": RELATION_TYPES},
    ),
    ResultCase(
        "list_work_package_relations",
        {"list_work_package_relations": "relations_collection"},
        _listed_relations,
        values={"_embedded.elements[].type": RELATION_TYPES},
    ),
    # watchers: a work package with one, and with none; the candidates; the
    # answer is the user when they are added (201) and when they watched it
    # already (200)
    *(
        ResultCase(
            "list_work_package_watchers",
            {"list_work_package_watchers": fixture},
            _watched,
            label=label,
        )
        for label, fixture in (
            ("watched", "watchers_collection"),
            ("nobody", "watchers_collection_empty"),
        )
    ),
    ResultCase(
        "list_available_watchers",
        {"list_available_watchers": "available_watchers_collection"},
        _available_watchers,
    ),
    *(
        ResultCase(
            "add_work_package_watcher",
            {"add_work_package_watcher": fixture},
            lambda bodies: {
                "work_package_id": 7411,
                "user_id": bodies["add_work_package_watcher"]["id"],
            },
            label=label,
        )
        for label, fixture in (
            ("added", "watcher_added"),
            ("already watching", "watcher_added_again"),
        )
    ),
    # file links: files in every state, a storage nobody signed in to behind
    # the unknown ones; and none, where the work package says that the key's
    # user would see them
    ResultCase(
        "list_work_package_file_links",
        {"list_file_links": "file_links_collection", "get_storage": "storage_new"},
        _linked_files,
        fixed={"get_file_link_address": _file_address},
        values={
            "_embedded.elements[]._links.status.href": _FILE_STATES,
            "_links.authorizationState.href": _SIGN_INS,
        },
    ),
    ResultCase(
        "list_work_package_file_links",
        {
            "list_file_links": "file_links_collection_empty",
            "get_work_package": "work_package_files_visible",
        },
        _linked_files,
        # No file to ask for: the tool only names them.
        fixed={"get_storage": {}, "get_file_link_address": _file_address},
        label="none",
    ),
    ResultCase(
        "remove_work_package_watcher",
        arguments=lambda bodies: {"work_package_id": 7411, "user_id": 7412},
        fixed={"remove_work_package_watcher": True},
    ),
    # meetings (#661): the project's, by time, and none; a meeting as every
    # version sends it, with an agenda without sections; and from 17 on its
    # agenda, whole, one page of it, and as someone reads it who can't see one
    # of its work packages, and a meeting of a series
    *(
        ResultCase(
            "list_meetings",
            {"get_meetings": f"meetings_collection{fixture}"},
            _listed_meetings(timing),
            fixed={
                "get_project": {"id": 7421},
                "test_connection": {"coreVersion": "16.6.10"},
            },
            label=label,
        )
        for label, fixture, timing in (
            ("all", "", "all"),
            ("upcoming", "_upcoming", "upcoming"),
            ("past", "_past", "past"),
            ("none", "_no_permission", "upcoming"),
        )
    ),
    ResultCase(
        "get_meeting",
        {"get_meeting": "meeting"},
        _meeting_page(0, 50),
        fixed={
            "get_meeting_agenda_items": _EMPTY,
            "get_meeting_sections": _EMPTY,
            "test_connection": {"coreVersion": "16.6.10"},
        },
        label="without agenda",
    ),
    *(
        ResultCase(
            "get_meeting",
            {
                "get_meeting": meeting,
                "get_meeting_agenda_items": f"{agenda}agenda_items{reader}",
                "get_meeting_sections": f"{agenda}sections",
            },
            _meeting_page(offset, page_size),
            fixed={"test_connection": {"coreVersion": "17.5.1"}},
            label=label,
            values=_MEETING_KINDS,
        )
        for label, meeting, agenda, reader, offset, page_size in (
            ("agenda", "meeting", "meeting_", "", 0, 50),
            ("page of the agenda", "meeting", "meeting_", "", 1, 2),
            ("as a reader", "meeting", "meeting_", "_as_reader", 0, 50),
            ("series", "meeting_in_series", "meeting_in_series_", "", 0, 50),
        )
    ),
    # and what the tools that write meetings answer: a new one, one opened with
    # other participants, one deleted with its agenda, a date of a series
    # cancelled; a section and items added, changed and deleted; outcomes
    ResultCase(
        "create_meeting",
        {"create_meeting": "meeting_created"},
        _created_meeting,
        fixed={"get_project": {"id": 7423}},
    ),
    ResultCase(
        "update_meeting",
        {
            "get_meeting": "meeting_updated",
            "update_meeting": "meeting_updated_participants_replaced",
            "get_meeting_sections": "meeting_sections",
        },
        _updated_meeting,
        fixed={"test_connection": {"coreVersion": "18.0.3"}},
    ),
    *(
        ResultCase(
            "delete_meeting",
            {
                "get_meeting": meeting,
                "get_meeting_agenda_items": f"{meeting}_agenda_items",
                "get_meeting_sections": f"{meeting}_sections",
            },
            lambda bodies: {"meeting_id": bodies["get_meeting"]["id"]},
            fixed={"get_meeting_series": {"notify": False}, "delete_meeting": True},
            label=label,
            values=_MEETING_KINDS,
        )
        for label, meeting in (("single", "meeting"), ("series", "meeting_in_series"))
    ),
    ResultCase(
        "add_meeting_section",
        {"get_meeting": "meeting", "create_meeting_section": "meeting_section_created"},
        lambda bodies: {
            "meeting_id": bodies["get_meeting"]["id"],
            "title": bodies["create_meeting_section"]["title"],
        },
    ),
    ResultCase(
        "delete_meeting_section",
        {
            "get_meeting": "meeting",
            "get_meeting_section": "meeting_section",
            "get_meeting_agenda_items": "meeting_agenda_items_of_section",
        },
        lambda bodies: {
            "meeting_id": bodies["get_meeting"]["id"],
            "section_id": bodies["get_meeting_section"]["id"],
        },
        fixed={"delete_meeting_section": True},
        values=_MEETING_KINDS,
    ),
    *(
        ResultCase(
            "add_meeting_agenda_item",
            {
                "get_meeting": "meeting",
                "create_meeting_agenda_item": f"meeting_agenda_item_created{kind}",
            },
            _written_item("create_meeting_agenda_item", **arguments),
            label=label,
            values=_MEETING_ITEM_KINDS,
        )
        for label, kind, arguments in (
            ("topic", "", {"title": "Contract order"}),
            ("work package", "_work_package", {"work_package_id": 7424}),
        )
    ),
    ResultCase(
        "update_meeting_agenda_item",
        {
            "get_meeting": "meeting",
            "get_meeting_agenda_item": "meeting_agenda_item_before_update",
            "update_meeting_agenda_item": "meeting_agenda_item_updated",
        },
        _written_item(
            "update_meeting_agenda_item",
            title="Contract new order",
            notes="Contract new notes",
        ),
        values=_MEETING_ITEM_KINDS,
    ),
    ResultCase(
        "delete_meeting_agenda_item",
        {"get_meeting": "meeting", "get_meeting_agenda_item": "meeting_agenda_item"},
        _written_item("get_meeting_agenda_item"),
        fixed={"delete_meeting_agenda_item": True},
        values=_MEETING_ITEM_KINDS,
    ),
    *(
        ResultCase(
            "add_meeting_outcome",
            {
                "get_meeting": "meeting",
                "get_meeting_agenda_item": "meeting_agenda_item",
                "create_meeting_outcome": f"meeting_outcome_created{kind}",
            },
            _written_item("get_meeting_agenda_item", **arguments),
            label=label,
            values={"kind": ("information", "decision", "work_package")},
        )
        for label, kind, arguments in (
            ("decision", "", {"notes": "Contract yes", "kind": "decision"}),
            ("work package", "_work_package", {"work_package_id": 7425}),
        )
    ),
    # notifications: every reason, read ones among them, and none; what
    # marking some and all of them reads back (OpenProject answers 204)
    *(
        ResultCase(
            "list_notifications",
            {"get_notifications": fixture},
            _listed_notifications(show),
            label=show,
        )
        for show, fixture in (
            ("unread", "notifications_collection"),
            ("read", "notifications_collection_empty"),
            ("all", "notifications_collection_all"),
        )
    ),
    ResultCase(
        "mark_notifications_read",
        {"get_notifications": "notifications_marked_collection"},
        _marked(read=True),
        fixed=MARKS,
        label="some read",
    ),
    ResultCase(
        "mark_notifications_read",
        {"get_notifications": "notifications_collection"},
        _marked(read=False),
        fixed=MARKS,
        label="some unread",
    ),
    ResultCase(
        "mark_notifications_read",
        {"get_notifications": "notifications_unread_count_none"},
        lambda bodies: {"mark_all": True, "read": True},
        fixed=MARKS,
        label="all read",
        # Without notification_ids, true is its only valid value.
        values={"argument mark_all": (True,)},
    ),
    *(
        ResultCase(
            "list_relation_candidates",
            {"list_relation_candidates": "relation_candidates"},
            _relation_candidates(query=query),
            label=label,
        )
        for label, query in (("", True), ("without query", False))
    ),
    *(
        ResultCase(
            "create_work_package_relation",
            {"create_work_package_relation": fixture},
            _created_relation(asked=asked),
            fixed=successor_answers("create_work_package_relation"),
            label=label,
            values={"type": RELATION_TYPES},
        )
        for label, fixture, asked in (
            ("follows", "relation_created", None),
            ("precedes", "relation_created_precedes", "precedes"),
            ("relates", "relation_created_relates", None),
        )
    ),
    ResultCase(
        "update_work_package_relation",
        {
            "update_work_package_relation": "relation_updated",
            "get_work_package_relation": "relation",
        },
        _updated_relation,
        fixed=successor_answers("get_work_package_relation"),
        values={"type": RELATION_TYPES},
    ),
    ResultCase(
        "delete_work_package_relation",
        {"get_work_package_relation": "relation"},
        _relation_id("get_work_package_relation"),
        fixed={
            "delete_work_package_relation": True,
            **successor_answers("get_work_package_relation"),
        },
        values={"type": RELATION_TYPES},
    ),
)
