"""copy_project (#61): copy a project from a template. Network-free.

The copy runs in three steps on OpenProject 15-18 (#571): the template's
copy form, which offers the parts that can be copied and counts them; the
copy, answered 303 to its background job; and the job, read until it ends,
then the new project read back. The tests run on the responses recorded
from each major (``tests/contract/fixtures/<major>/``), changed where a test
needs another answer, and check the payload sent, the text, the structured
content and each way the copy can fail.
"""

import copy as copying
import json
from pathlib import Path

import pytest
from aioresponses import aioresponses
from fastmcp.exceptions import ToolError
from pydantic import ValidationError as PydanticValidationError
from tool_args import validate_args

from openproject_mcp.api.errors import (
    ErrorDetail,
    OpenProjectAPIError,
    TransportError,
    UnreadableAnswer,
    ValidationError,
)
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.mapping import projects as projects_mapping
from openproject_mcp.tools import projects as project_tools
from openproject_mcp.utils import compat_docs

CONTRACT = Path(__file__).resolve().parent / "contract" / "fixtures"
VERSIONS = sorted((d.name for d in CONTRACT.iterdir() if d.is_dir()), key=int)

JOB = "eb9ee16d-348c-4328-9aa2-f31929e02284"


def _recorded(version, name):
    return json.loads(
        (CONTRACT / version / f"{name}.json").read_text(encoding="utf-8")
    )["body"]


def _id(link):
    return int(link["href"].rsplit("/", 1)[-1])


# The copy the recorded job made, and the parent it has.
COPY = _id(_recorded("18", "job_status_ended")["payload"]["_links"]["project"])
PARENT = _id(_recorded("18", "project_copied")["_links"]["parent"])


def _top_level():
    """The recorded copy, at the top level: the recorded one has a parent."""
    project = _recorded("18", "project_copied")
    project["_links"]["parent"] = {"href": None}
    return project


def _with_count(form, key, text):
    """The form, with the description of option ``key`` counting ``text``."""
    form = copying.deepcopy(form)
    form["_embedded"]["schema"][key]["description"] = {"raw": text}
    return form


def _without_members():
    """The recorded form, of a template without members."""
    return _with_count(
        _recorded("18", "project_copy_form"), "copyMembers", "No objects of this type"
    )


class _Client:
    """A fake OpenProject client for the copy: the recorded form, job and
    copied project of ``version``, or the answers a test gives."""

    def __init__(
        self,
        version="18",
        *,
        form=None,
        jobs=None,
        project=None,
        form_error=None,
        copy_error=None,
        job_error=None,
        project_error=None,
    ):
        self.form = form or _recorded(version, "project_copy_form")
        self.jobs = list(jobs or [_recorded(version, "job_status_ended")])
        self.project = project or _recorded(version, "project_copied")
        self.form_error, self.copy_error = form_error, copy_error
        self.job_error, self.project_error = job_error, project_error
        self.calls = []

    async def get_project_copy_form(self, project_id, payload):
        self.calls.append(("form", project_id, payload))
        if self.form_error:
            raise self.form_error
        return copying.deepcopy(self.form)

    async def copy_project(self, project_id, payload):
        self.calls.append(("copy", project_id, payload))
        if self.copy_error:
            raise self.copy_error
        return JOB

    async def get_job_status(self, job_id):
        self.calls.append(("job", job_id))
        if self.job_error:
            raise self.job_error
        # The last answer repeats, as a job that still runs.
        job = self.jobs.pop(0) if len(self.jobs) > 1 else self.jobs[0]
        return copying.deepcopy(job)

    async def get_project(self, project_id):
        self.calls.append(("project", project_id))
        if self.project_error:
            raise self.project_error
        return copying.deepcopy(self.project)

    def sent(self, step):
        return [call for call in self.calls if call[0] == step]


ARGS = {"template_id": 3, "name": "Assembly X", "identifier": "assembly-x"}


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    """No pause between two reads of the job."""
    monkeypatch.setattr(project_tools, "COPY_POLL_FIRST", 0)
    monkeypatch.setattr(project_tools, "COPY_POLL_MAX", 0)


# --- the copy ----------------------------------------------------------------


@pytest.mark.parametrize("version", VERSIONS)
async def test_a_copy_of_every_part(version, call_tool):
    fake = _Client(version)
    project = fake.project
    parent = projects_mapping.id_of_href(project["_links"]["parent"]["href"])
    result = await call_tool("copy_project", {**ARGS, "parent_id": parent}, fake)
    assert not result.is_error, result.content[0].text

    [(_, template, target)] = fake.sent("form")
    assert template == 3
    assert target == {
        "name": "Assembly X",
        "identifier": "assembly-x",
        "_links": {"parent": {"href": f"/api/v3/projects/{parent}"}},
    }
    [(_, _, payload)] = fake.sent("copy")
    offered = [
        key
        for key, field in fake.form["_embedded"]["schema"].items()
        if key.startswith("copy") and field.get("location") == "_meta"
    ]
    assert payload == {
        **target,
        "_meta": {**dict.fromkeys(offered, True), "sendNotifications": False},
    }
    assert fake.sent("project") == [("project", project["id"])]

    data = result.structured_content
    assert data["template_id"] == 3
    assert data["finished"] is True
    assert data["project"]["id"] == project["id"]
    assert data["project"]["parent"]["id"] == parent
    assert data["job_id"] == JOB
    assert data["job_status"] == "success"
    assert all(part["copied"] for part in data["parts"])
    assert {part["part"] for part in data["parts"]} >= {
        "work_packages",
        "members",
        "categories",
        "versions",
        "wiki",
    }
    assert data["errors"] == [] and data["notices"] == []

    text = result.content[0].text
    assert text.startswith(f"✅ Project #3 copied as project #{project['id']}.\n\n")
    assert "- Work packages: categories (categories): 2 in the template\n" in text
    assert "**Parts left out**: none\n" in text
    assert f"**Job status**: /api/v3/job_statuses/{JOB}\n" in text


def test_the_parts_differ_by_major():
    """phases from 16, sprints and backlog buckets from 17 (#571)."""
    parts = {
        version: {
            option.part
            for option in projects_mapping.copy_options(
                _recorded(version, "project_copy_form")
            )
        }
        for version in VERSIONS
    }
    common = {
        "members",
        "versions",
        "categories",
        "work_packages",
        "work_package_attachments",
        "work_package_shares",
        "wiki",
        "wiki_page_attachments",
        "forums",
        "queries",
        "boards",
        "overview",
        "storages",
        "storage_project_folders",
        "file_links",
    }
    assert parts["15"] == common
    assert parts["16"] == common | {"phases"}
    assert (
        parts["17"]
        == parts["18"]
        == common
        | {
            "phases",
            "sprints",
            "backlog_buckets",
        }
    )


@pytest.mark.parametrize(
    "text, count",
    [
        ("No objects of this type", 0),
        ("One object of this type", 1),
        ("1 object of this type", 1),
        ("26 objects of this type", 26),
        ("Keine Objekte dieses Typs", None),
        ("", None),
    ],
)
def test_how_many_the_template_holds(text, count):
    form = _with_count(_recorded("18", "project_copy_form"), "copyWiki", text)
    [wiki] = [o for o in projects_mapping.copy_options(form) if o.part == "wiki"]
    assert wiki.in_template == count


def test_only_booleans_at_meta_are_parts():
    """sendNotifications is no part; nor is an option of another type or
    place. An option without a count has none."""
    form = _recorded("18", "project_copy_form")
    schema = form["_embedded"]["schema"]
    schema["copyText"] = {**schema["copyWiki"], "type": "String"}
    schema["copyElsewhere"] = {**schema["copyWiki"], "location": "_links"}
    schema["copyUncounted"] = {"type": "Boolean", "location": "_meta"}
    options = {o.part: o for o in projects_mapping.copy_options(form)}
    assert {"text", "elsewhere", "send_notifications"}.isdisjoint(options)
    assert options["uncounted"].name == "uncounted"
    assert options["uncounted"].in_template is None


@pytest.mark.parametrize(
    "key, part",
    [
        ("copyWorkPackages", "work_packages"),
        ("copyStorageProjectFolders", "storage_project_folders"),
        ("copyWiki", "wiki"),
        ("copy", ""),
    ],
)
def test_a_form_key_as_a_part(key, part):
    assert projects_mapping.copy_part(key) == part


async def test_only_the_parts_asked_for(call_tool):
    """Named in any of the forms a caller may write them; the members left
    out, which the template has, take their assignees with them."""
    form = _with_count(
        _with_count(
            _recorded("18", "project_copy_form"),
            "copyMembers",
            "3 objects of this type",
        ),
        "copyCategories",
        "2 objects of this type",
    )
    fake = _Client(form=form, project=_top_level())
    result = await call_tool(
        "copy_project",
        {
            **ARGS,
            "copy": ["work_packages", "Versions", "copyCategories", "file-links"],
        },
        fake,
    )
    [(_, _, payload)] = fake.sent("copy")
    chosen = {key for key, value in payload["_meta"].items() if value}
    assert chosen == {
        "copyWorkPackages",
        "copyVersions",
        "copyCategories",
        "copyFileLinks",
    }
    assert "_links" not in payload  # no parent asked for
    data = result.structured_content
    copied = {part["part"] for part in data["parts"] if part["copied"]}
    assert copied == {"work_packages", "versions", "categories", "file_links"}
    [notice] = data["notices"]
    assert notice["code"] == "members_not_copied"
    text = result.content[0].text
    assert "\n**Parts left out**:\n" in text
    assert "- Project members (members): 3 in the template\n" in text
    assert "⚠️ Members are left out of the copy" in text
    assert "OpenProject 15 and 16 don't copy a work package" in text
    assert "A category whose default assignee isn't a member of the copy" in text


@pytest.mark.parametrize(
    ("count", "copy"),
    [
        ("2 objects of this type", ["work_packages"]),
        ("No objects of this type", ["work_packages", "categories"]),
    ],
    ids=["categories left out too", "a template without categories"],
)
async def test_members_left_out_with_no_category_to_lose(call_tool, count, copy):
    """The warning names categories only when some are copied (#626)."""
    form = _with_count(
        _with_count(
            _recorded("18", "project_copy_form"),
            "copyMembers",
            "3 objects of this type",
        ),
        "copyCategories",
        count,
    )
    fake = _Client(form=form, project=_top_level())
    result = await call_tool("copy_project", {**ARGS, "copy": copy}, fake)
    [notice] = result.structured_content["notices"]
    assert notice["code"] == "members_not_copied"
    assert "default assignee" not in notice["message"]


async def test_none_of_the_parts(call_tool):
    fake = _Client(form=_without_members(), project=_top_level())
    result = await call_tool("copy_project", {**ARGS, "copy": []}, fake)
    [(_, _, payload)] = fake.sent("copy")
    assert not any(payload["_meta"].values())
    assert "**Parts copied**: none\n" in result.content[0].text
    # The template has no members: nothing to warn about.
    assert result.structured_content["notices"] == []


async def test_an_unknown_part_is_refused_before_the_copy(tool_text):
    """OpenProject ignores a part it doesn't know (#571): sprints exist from
    17 on."""
    fake = _Client("15")
    with pytest.raises(ToolError) as caught:
        await tool_text("copy_project", fake, **ARGS, copy=["work_packages", "sprints"])
    offered = ", ".join(
        o.part
        for o in projects_mapping.copy_options(_recorded("15", "project_copy_form"))
    )
    assert str(caught.value) == (
        "Invalid input: Failed to copy project #3: unknown part(s) to copy: "
        f"sprints; this OpenProject can copy: {offered}"
    )
    assert fake.sent("copy") == []


async def test_a_form_without_parts_is_op_mcps_error(tool_text):
    form = _recorded("18", "project_copy_form")
    form["_embedded"]["schema"] = {}
    fake = _Client(form=form)
    with pytest.raises(ToolError) as caught:
        await tool_text("copy_project", fake, **ARGS)
    assert str(caught.value) == (
        "Internal error: Failed to copy project #3: the copy form offers no "
        "part to copy"
    )
    assert fake.sent("copy") == []


# --- waiting for the job -----------------------------------------------------


async def test_the_job_is_read_until_it_ends(tool_text):
    fake = _Client(
        jobs=[_recorded("18", "job_status_first"), _recorded("18", "job_status_ended")]
    )
    text = await tool_text("copy_project", fake, **ARGS)
    assert fake.sent("job") == [("job", JOB), ("job", JOB)]
    assert text.startswith(f"✅ Project #3 copied as project #{COPY}.")


async def test_a_copy_that_outlasts_the_wait(call_tool, monkeypatch):
    monkeypatch.setattr(project_tools, "COPY_WAIT_SECONDS", 0)
    fake = _Client(form=_without_members(), jobs=[_recorded("18", "job_status_first")])
    result = await call_tool("copy_project", {**ARGS, "copy": ["wiki"]}, fake)
    assert not result.is_error
    assert fake.sent("project") == []
    data = result.structured_content
    assert data["finished"] is False and data["project"] is None
    assert data["job_status"] == "in_process" and data["job_message"] is None
    [running] = data["notices"]
    assert running["code"] == "copy_running"
    text = result.content[0].text
    assert text.startswith("⏳ Project #3 is still being copied: ")
    assert "\n**Parts being copied**:\n- Wiki pages (wiki): 0 in the template\n" in (
        text
    )
    assert 'list_projects(name_contains="assembly-x")' in text
    assert f"/api/v3/job_statuses/{JOB}" in text


def test_the_wait_is_the_one_described():
    """The docstring and the compatibility note name the wait (ENGINEERING.md,
    practice 3)."""
    seconds = f"{project_tools.COPY_WAIT_SECONDS:g}"
    assert f"up to {seconds} seconds" in " ".join(
        (project_tools.copy_project.__doc__ or "").split()
    )
    assert f"up to {seconds} s " in compat_docs.NOTES["copy_project"]


# --- a copy that fails ---------------------------------------------------------


def _ended(**changes):
    job = _recorded("18", "job_status_ended")
    job.update(changes)
    return job


async def test_a_success_without_a_project_is_a_failure(tool_text):
    """OpenProject 16 and 18 ended a failed copy "success" (#571)."""
    message = "Cannot copy project Template: Copying failed due to an internal error."
    fake = _Client(jobs=[_ended(message=message, payload={"title": "Copy project"})])
    with pytest.raises(ToolError) as caught:
        await tool_text("copy_project", fake, **ARGS)
    assert str(caught.value) == (
        "OpenProject error: Failed to copy project #3: OpenProject's copy job "
        f'ended "success" without the new project: {message}. Its status is at '
        f"/api/v3/job_statuses/{JOB}. Look for a copy with "
        'list_projects(name_contains="assembly-x") before retrying.'
    )
    assert fake.sent("project") == []


@pytest.mark.parametrize("status", ["failure", "error", "cancelled"])
async def test_a_failed_job_is_a_failure(status, tool_text):
    fake = _Client(jobs=[_ended(status=status, message=None)])
    with pytest.raises(ToolError) as caught:
        await tool_text("copy_project", fake, **ARGS)
    assert str(caught.value) == (
        "OpenProject error: Failed to copy project #3: OpenProject's copy job "
        f'ended "{status}" without the new project: no message. Its status is '
        f"at /api/v3/job_statuses/{JOB}. It links project #{COPY} all the "
        f"same: check it with get_project (project_id={COPY})."
    )


async def test_what_openproject_couldnt_copy(call_tool):
    """OpenProject 18 lists it with a finished copy (#571)."""
    job = _ended()
    job["payload"]["errors"] = ["Wiki: title\nis taken", {"message": "Forum"}, 7]
    result = await call_tool("copy_project", ARGS, _Client(jobs=[job]))
    assert result.structured_content["errors"] == [
        "Wiki: title\nis taken",
        "Forum",
        "7",
    ]
    assert (
        "\n**Not copied, as OpenProject reported**:\n"
        "- Wiki: title is taken\n- Forum\n- 7\n"
    ) in result.content[0].text


async def test_a_parent_other_than_the_one_asked_for(call_tool):
    result = await call_tool("copy_project", {**ARGS, "parent_id": 99}, _Client())
    [notice] = result.structured_content["notices"]
    assert notice["code"] == "parent_not_applied"
    assert notice["field"] == "parent_id"
    assert (
        f"OpenProject put the copy under project #{PARENT}, not under project #99 as "
        "asked."
    ) in result.content[0].text


async def test_no_parent_where_one_was_asked_for(call_tool):
    result = await call_tool(
        "copy_project", {**ARGS, "parent_id": 5}, _Client(project=_top_level())
    )
    [notice] = result.structured_content["notices"]
    assert notice["message"].startswith(
        "OpenProject put the copy at the top level, not under project #5"
    )


async def test_the_template_s_parent_without_parent_id(call_tool):
    """OpenProject keeps the template's parent when none is given, if the
    key may create subprojects there (#61): the recorded copy has one."""
    fake = _Client()
    result = await call_tool("copy_project", ARGS, fake)
    [(_, _, payload)] = fake.sent("copy")
    assert "_links" not in payload
    assert result.structured_content["project"]["parent"]["id"] == PARENT
    [notice] = result.structured_content["notices"]
    assert notice["code"] == "parent_inherited"
    assert notice["field"] == "parent_id"
    assert (
        f"⚠️ OpenProject put the copy under project #{PARENT}, the template's parent: "
        "without parent_id, a copy keeps the template's parent. Move it with "
        "update_project if needed."
    ) in result.content[0].text


async def test_a_parent_the_key_cant_see_without_parent_id(call_tool):
    project = _recorded("18", "project_copied")
    project["_links"]["parent"] = {"href": "urn:openproject-org:api:v3:undisclosed"}
    result = await call_tool("copy_project", ARGS, _Client(project=project))
    [notice] = result.structured_content["notices"]
    assert notice["message"].startswith(
        "OpenProject put the copy under a project the API key can't see, the "
        "template's parent"
    )


async def test_no_notice_for_a_top_level_copy_without_parent_id(call_tool):
    result = await call_tool("copy_project", ARGS, _Client(project=_top_level()))
    assert result.structured_content["notices"] == []


# --- refusals -----------------------------------------------------------------

PERMISSIONS = (
    'Copying needs the permission "Copy projects" ("Duplicate projects" in '
    'OpenProject 18) in the template project, and with parent_id "Create '
    'subprojects" in the parent project.'
)


async def test_a_copy_the_key_may_not_make_names_the_permissions(tool_text):
    fake = _Client(
        form_error=OpenProjectAPIError(
            403, "You are not authorized to access this resource."
        )
    )
    with pytest.raises(ToolError) as caught:
        await tool_text("copy_project", fake, **ARGS)
    assert str(caught.value) == (
        "Access denied: Failed to copy project #3: You are not authorized to "
        f"access this resource. {PERMISSIONS}"
    )


async def test_a_parent_openproject_refuses_names_the_permissions(tool_text):
    """A parent the key isn't a member of (#571)."""
    refused = ValidationError(
        422,
        "Subproject of is invalid.",
        [ErrorDetail("PropertyConstraintViolation", "parent", "invalid")],
    )
    fake = _Client(copy_error=refused)
    with pytest.raises(ToolError) as caught:
        await tool_text("copy_project", fake, **ARGS, parent_id=5)
    assert str(caught.value) == (
        "Invalid input: Failed to copy project #3: Subproject of is invalid. "
        f"{PERMISSIONS}"
    )


async def test_a_taken_identifier_is_refused_as_it_is(tool_text):
    taken = ValidationError(
        422,
        "Identifier has already been taken.",
        [ErrorDetail("PropertyConstraintViolation", "identifier", "taken")],
    )
    with pytest.raises(ToolError) as caught:
        await tool_text("copy_project", _Client(copy_error=taken), **ARGS, parent_id=5)
    assert str(caught.value) == (
        "Invalid input: Failed to copy project #3: Identifier has already been taken."
    )


async def test_a_rejected_key_gets_no_permission_hint(tool_text):
    fake = _Client(form_error=OpenProjectAPIError(401, "Unauthorized"))
    with pytest.raises(ToolError) as caught:
        await tool_text("copy_project", fake, **ARGS)
    assert str(caught.value) == "Access denied: Failed to copy project #3: Unauthorized"


async def test_a_template_the_key_cant_see(tool_text):
    fake = _Client(
        form_error=OpenProjectAPIError(
            404, "The requested resource could not be found."
        )
    )
    with pytest.raises(ToolError) as caught:
        await tool_text("copy_project", fake, **ARGS)
    assert str(caught.value) == (
        "Not found: Failed to copy project #3: The requested resource could not "
        "be found."
    )


# --- a copy that may have started ------------------------------------------------


@pytest.mark.parametrize(
    "error, category",
    [
        (
            TransportError("Network error accessing https://op.test: timeout"),
            "Connection failed",
        ),
        (OpenProjectAPIError(502, "Bad Gateway"), "OpenProject server error"),
    ],
)
async def test_a_copy_op_mcp_got_no_answer_to(error, category, tool_text):
    """OpenProject copies once on its own before it queues the job, so the
    request can time out, or a proxy fail, after the copy started."""
    with pytest.raises(ToolError) as caught:
        await tool_text("copy_project", _Client(copy_error=error), **ARGS)
    assert str(caught.value) == (
        f"{category}: Failed to copy project #3: {error} OpenProject may have "
        "started the copy: look for it with "
        'list_projects(name_contains="assembly-x") before retrying.'
    )


async def test_an_answer_that_leads_to_no_job(tool_text):
    """The gateway's own text says the copy may have started."""
    unreadable = UnreadableAnswer("OpenProject may have started the copy all the same.")
    with pytest.raises(ToolError) as caught:
        await tool_text("copy_project", _Client(copy_error=unreadable), **ARGS)
    assert str(caught.value) == (
        "Internal error: Failed to copy project #3: OpenProject may have started "
        "the copy all the same. Look for it with "
        'list_projects(name_contains="assembly-x") before retrying.'
    )


async def test_a_form_op_mcp_got_no_answer_to_is_no_copy(tool_text):
    """Only the copy itself may have started one: the form starts nothing."""
    fake = _Client(form_error=TransportError("Network error: timeout"))
    with pytest.raises(ToolError) as caught:
        await tool_text("copy_project", fake, **ARGS)
    assert str(caught.value) == (
        "Connection failed: Failed to copy project #3: Network error: timeout"
    )


# --- failures after the copy started -------------------------------------------


async def test_a_job_op_mcp_cant_follow(tool_text):
    fake = _Client(
        job_error=TransportError("Network error accessing https://op.test: timeout")
    )
    with pytest.raises(ToolError) as caught:
        await tool_text("copy_project", fake, **ARGS)
    assert str(caught.value) == (
        "Connection failed: Failed to copy project #3: OpenProject started the "
        "copy, but op-mcp couldn't follow it (Network error accessing "
        f"https://op.test: timeout). Its status is at /api/v3/job_statuses/{JOB}. "
        'Look for the copy with list_projects(name_contains="assembly-x") '
        "before retrying."
    )


async def test_a_copy_op_mcp_cant_read_back(tool_text):
    fake = _Client(project_error=OpenProjectAPIError(404, "Gone."))
    with pytest.raises(ToolError) as caught:
        await tool_text("copy_project", fake, **ARGS)
    assert str(caught.value) == (
        "Not found: Failed to copy project #3: OpenProject copied it as project "
        f"#{COPY}, but op-mcp couldn't read that back (Gone.). Check it with "
        f"get_project (project_id={COPY}) before retrying."
    )


async def test_a_copy_op_mcp_cant_map(tool_text):
    project = _recorded("18", "project_copied")
    del project["createdAt"]
    with pytest.raises(ToolError) as caught:
        await tool_text("copy_project", _Client(project=project), **ARGS)
    assert str(caught.value) == (
        f"Internal error: OpenProject copied project #3 as project #{COPY}, but op-mcp "
        "couldn't read its answer (KeyError: 'createdAt'). Check it with "
        f"get_project (project_id={COPY}) before retrying."
    )


# --- arguments ------------------------------------------------------------------

# validate_args builds a pydantic model of the arguments, where a field named
# copy shadows BaseModel.copy; fastmcp's own validation doesn't warn.
SHADOWS = pytest.mark.filterwarnings('ignore:Field name "copy"')


@pytest.mark.parametrize(
    "arguments",
    [
        {**ARGS, "template_id": 0},
        {**ARGS, "name": ""},
        {**ARGS, "identifier": ""},
        {**ARGS, "parent_id": 0},
    ],
)
@SHADOWS
def test_arguments_out_of_range(arguments):
    with pytest.raises(PydanticValidationError):
        validate_args(project_tools.copy_project, **arguments)


@SHADOWS
def test_parts_as_a_comma_separated_string():
    args = validate_args(project_tools.copy_project, **ARGS, copy="wiki, versions")
    assert args.copy == ["wiki", "versions"]


# --- the gateway ------------------------------------------------------------------

BASE = "https://op.test"
API = f"{BASE}/api/v3"


@pytest.fixture
async def client():
    async with OpenProjectClient(f"{BASE}/", "secret-key") as c:
        yield c


@pytest.fixture
def http():
    with aioresponses() as mocked:
        yield mocked


@pytest.mark.parametrize(
    "location",
    [
        f"/api/v3/job_statuses/{JOB}",
        f"{BASE}/api/v3/job_statuses/{JOB}",
        f"https://op.test/openproject/api/v3/job_statuses/{JOB}/",
    ],
)
async def test_the_copy_gives_its_job(client, http, location):
    http.post(
        f"{API}/projects/3/copy",
        status=303,
        headers={"Location": location},
        body=f"An alternate resource is located at {location}.",
    )
    assert await client.copy_project(3, {"name": "X"}) == JOB
    [(method, url), [call]] = next(iter(http.requests.items()))
    assert (method, str(url)) == ("POST", f"{API}/projects/3/copy")
    assert call.kwargs["json"] == {"name": "X"}
    assert call.kwargs["allow_redirects"] is False


@pytest.mark.parametrize(
    "status, headers",
    [
        (200, {}),
        (201, {"Location": f"/api/v3/job_statuses/{JOB}"}),
        (303, {}),
        (303, {"Location": "/api/v3/projects/6"}),
        (303, {"Location": "http://[::1"}),
    ],
)
async def test_a_copy_without_a_job(client, http, status, headers):
    http.post(f"{API}/projects/3/copy", status=status, headers=headers, payload={})
    with pytest.raises(UnreadableAnswer, match="may have started the copy"):
        await client.copy_project(3, {"name": "X"})


async def test_a_refused_copy(client, http):
    http.post(
        f"{API}/projects/3/copy",
        status=422,
        payload=_recorded("18", "error_422_copy_identifier_taken"),
    )
    with pytest.raises(ValidationError) as caught:
        await client.copy_project(3, {"name": "X"})
    assert caught.value.has("PropertyConstraintViolation", "identifier")


async def test_the_form_and_the_job(client, http):
    http.post(
        f"{API}/projects/3/copy/form", payload=_recorded("18", "project_copy_form")
    )
    http.get(f"{API}/job_statuses/{JOB}", payload=_recorded("18", "job_status_ended"))
    form = await client.get_project_copy_form(3, {"name": "X"})
    assert form["_type"] == "Form"
    job = await client.get_job_status(JOB)
    assert projects_mapping.copied_project_id(job) == COPY


async def test_an_unknown_job(client, http):
    http.get(
        f"{API}/job_statuses/{JOB}",
        status=404,
        payload=_recorded("18", "error_404_job_status"),
    )
    with pytest.raises(OpenProjectAPIError) as caught:
        await client.get_job_status(JOB)
    assert caught.value.status == 404
