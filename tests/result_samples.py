"""A sample of every result model (ADR 0002, part 6).

tests/test_result_samples.py renders each sample and validates its JSON dump
with jsonschema's Draft202012Validator against the output schema its tool
lists, and fails for a model in ``openproject_mcp/results/`` without a
sample here. Each area's migration adds the samples of its models: with
every field set, and again with what can be null or empty left so, when that
renders differently.
"""

import importlib
import inspect
import pkgutil
from datetime import UTC, date, datetime
from fractions import Fraction
from pathlib import Path

from pydantic.fields import FieldInfo

import openproject_mcp.results as results
from openproject_mcp.mapping.base import page_of_list
from openproject_mcp.mapping.projects import project_storage_list
from openproject_mcp.mapping.sprints import scan_notice
from openproject_mcp.mapping.users import KINDS_UNKNOWN
from openproject_mcp.mapping.work_packages import UNSET_PROGRESS, scan_capped
from openproject_mcp.results import Notice, Page, Ref, ResultModel, SentLink
from openproject_mcp.results.attachments import (
    Attachment,
    AttachmentList,
    DeletedAttachment,
    DownloadedAttachment,
    UploadedAttachment,
    WikiPage,
)
from openproject_mcp.results.budgets import BudgetItem, BudgetList
from openproject_mcp.results.connection import Connection, CurrentUser
from openproject_mcp.results.file_links import FileLink, FileLinkList
from openproject_mcp.results.hierarchy import WorkPackageChildList
from openproject_mcp.results.meetings import (
    AddedMeetingAgendaItem,
    AddedMeetingOutcome,
    AddedMeetingSection,
    Agenda,
    AgendaItem,
    AgendaSection,
    CreatedMeeting,
    DeletedMeeting,
    DeletedMeetingAgendaItem,
    DeletedMeetingSection,
    Meeting,
    MeetingList,
    MeetingOutcome,
    MeetingSummary,
    PlacedAgendaItem,
    UpdatedMeeting,
    UpdatedMeetingAgendaItem,
    WrittenMeeting,
)
from openproject_mcp.results.memberships import (
    CreatedMembership,
    DeletedMembership,
    Membership,
    MembershipItem,
    MembershipList,
    UpdatedMembership,
)
from openproject_mcp.results.news import (
    CreatedNews,
    DeletedNews,
    NewsEntry,
    NewsItem,
    NewsList,
    UpdatedNews,
)
from openproject_mcp.results.notifications import (
    DateAlert,
    MarkedNotifications,
    Notification,
    NotificationList,
)
from openproject_mcp.results.projects import (
    ArchivedProject,
    CopyPart,
    CreatedProject,
    DeletedProject,
    Project,
    ProjectCopy,
    ProjectItem,
    ProjectList,
    ProjectStorage,
    ProjectStorageList,
    UnarchivedProject,
    UpdatedProject,
)
from openproject_mcp.results.queries import (
    QueryFilter,
    QueryGroup,
    QueryRun,
    QuerySums,
    SavedQuery,
    SavedQueryItem,
    SavedQueryList,
)
from openproject_mcp.results.relations import (
    CreatedRelation,
    DeletedRelation,
    Relation,
    RelationCandidate,
    RelationCandidateList,
    RelationList,
    UpdatedRelation,
)
from openproject_mcp.results.rescheduling import (
    RescheduledWorkPackage,
    Rescheduling,
    ScheduleChange,
)
from openproject_mcp.results.sprints import (
    BacklogWorkPackageList,
    Sprint,
    SprintItem,
    SprintList,
    SprintWorkPackageList,
)
from openproject_mcp.results.time_entries import (
    CreatedTimeEntry,
    DeletedTimeEntry,
    TimeEntry,
    TimeEntryActivity,
    TimeEntryActivityList,
    TimeEntryList,
    UpdatedTimeEntry,
)
from openproject_mcp.results.users import Role, RoleList, User, UserItem, UserList
from openproject_mcp.results.versions import (
    CreatedVersion,
    DeletedVersion,
    UnlinkedWorkPackage,
    UpdatedVersion,
    Version,
    VersionList,
)
from openproject_mcp.results.watchers import (
    AddedWatcher,
    AvailableWatcherList,
    RemovedWatcher,
    Watcher,
    WatcherList,
)
from openproject_mcp.results.work_packages import (
    AllowedField,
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
    KeptWorkPackage,
    ParentRef,
    ProjectRef,
    RemovedRelation,
    UpdatedWorkPackage,
    UpdatedWorkPackageComment,
    WorkPackage,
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
    WorkPackageType,
    WorkPackageTypeList,
)
from openproject_mcp.services.users import SYSTEM_USER_NOTE

# Values are distinctive (IDs such as 7301), so the parity check
# (tests/parity.py, ADR 0006) finds each one in the text by value and not by
# chance.

# What the news models hide (Field(exclude=True)): the links and createdAt as
# OpenProject sent them, which only the Markdown reads.
NEWS_SENT = {
    "project_link": SentLink(href="/api/v3/projects/7302", title="Platform"),
    "author_link": SentLink(href="/api/v3/users/7303", title="Jane Smith"),
    "created_at_text": "2026-12-04T09:30:15.123Z",
}
NO_NEWS_SENT = {
    "project_link": None,
    "author_link": None,
    "created_at_text": None,
}
NEWS_ITEM = NewsItem(
    id=7301,
    title="Release 2.0 shipped",
    summary="Version 2.0 is available",
    project=Ref(id=7302, name="Platform"),
    author=Ref(id=7303, name="Jane Smith"),
    created_at=datetime(2026, 12, 4, 9, 30, 15, 123000, tzinfo=UTC),
    **NEWS_SENT,
)
# An entry with what can be null left so.
BARE_NEWS = NewsEntry(
    id=7304,
    title="Bare",
    summary=None,
    project=None,
    author=None,
    created_at=None,
    description=None,
    **NO_NEWS_SENT,
)
# Its description has two heading levels and a fenced block, so a text that
# rewrites it (moving its headings, #367) can't pass the check by holding it
# as a substring.
NEWS_ENTRY = NewsEntry(
    **NEWS_ITEM.model_dump(),
    **NEWS_SENT,
    description=(
        "## Highlights\n\n- Faster search\n\n### Details\n\n```\n# not a heading\n```"
    ),
)
# A summary longer than a list shows (presentation/news.py, SUMMARY_PREVIEW):
# the list shortens it and says so. Its project, author and time are its own,
# so a value a list prints for its first item only is caught.
LONG_SUMMARY = "Every team moves to the new release train this quarter. " * 4
LONG_NEWS_ITEM = NewsItem(
    **{
        **NEWS_ITEM.model_dump(),
        "id": 7306,
        "title": "Release train",
        "summary": LONG_SUMMARY,
        "project": Ref(id=7308, name="Operations"),
        "author": Ref(id=7309, name="Ann Lee"),
        "created_at": datetime(2026, 11, 27, 8, 0, 0, tzinfo=UTC),
    },
    project_link=SentLink(href="/api/v3/projects/7308", title="Operations"),
    author_link=SentLink(href="/api/v3/users/7309", title="Ann Lee"),
    created_at_text="2026-11-27T08:00:00Z",
)
# Summaries with line breaks and tabs (#419). In a list, whitespace is
# layout (maintainers' decision of 2026-12-06 on #419): list_news joins a
# summary's lines with single spaces, and the parity check compares a list
# with whitespace collapsed; get_news and the create and update confirmations
# print the summary exactly as sent, and are compared exactly: CRLF, a lone
# CR, tabs and leading and trailing whitespace included. One summary is
# short, one runs past the 150 characters a list shows once joined, and one
# is whitespace only, which a list doesn't print.
SPACED_SUMMARY = "  Desks move on Monday.\r\nBring\tyour badge.\rSee you.\n"
LONG_SPACED_SUMMARY = (
    "The build farm moves to the new data centre.\n\n"
    "- Jobs pause on Friday evening\n"
    "- Runners return on Saturday morning\r\n"
    "-\tCaches are rebuilt from scratch\n"
    "Ask the platform team about anything that breaks."
)
SPACED_NEWS = NewsEntry(
    id=7310,
    title="Office move",
    summary=SPACED_SUMMARY,
    project=Ref(id=7311, name="Facilities"),
    author=Ref(id=7312, name="Sam Doe"),
    created_at=datetime(2026, 10, 2, 7, 15, 0, tzinfo=UTC),
    description="Floor plan:\n\n\tLevel 3, east wing",
    project_link=SentLink(href="/api/v3/projects/7311", title="Facilities"),
    author_link=SentLink(href="/api/v3/users/7312", title="Sam Doe"),
    created_at_text="2026-10-02T07:15:00Z",
)
LONG_SPACED_NEWS = NewsItem(
    id=7313,
    title="Build farm move",
    summary=LONG_SPACED_SUMMARY,
    project=Ref(id=7314, name="Infrastructure"),
    author=Ref(id=7315, name="Kim Roe"),
    created_at=datetime(2026, 9, 14, 16, 45, 0, tzinfo=UTC),
    project_link=SentLink(href="/api/v3/projects/7314", title="Infrastructure"),
    author_link=SentLink(href="/api/v3/users/7315", title="Kim Roe"),
    created_at_text="2026-09-14T16:45:00Z",
)
BLANK_SUMMARY_NEWS = NewsItem(
    **{
        **LONG_SPACED_NEWS.model_dump(),
        "id": 7316,
        "title": "Blank summary",
        "summary": " \n\t ",
    },
    project_link=LONG_SPACED_NEWS.project_link,
    author_link=LONG_SPACED_NEWS.author_link,
    created_at_text=LONG_SPACED_NEWS.created_at_text,
)

# versions. A name with ``**``, which a list quotes (``list_value``, #463)
# and a detail prints as sent, so the parity check sees both.
VERSION = Version(
    id=7401,
    name="Release **2.0**",
    description="The second major release",
    start_date=date(2027, 1, 4),
    due_date=date(2027, 3, 31),
    status="locked",
    sharing="descendants",
    project=Ref(id=7402, name="Platform"),
)
# A version with what can be null left so: no description, no dates, and a
# defining project the API key can't see, whose link 15 and 16 can leave out:
# a reference without ID or name, as 17 and later report it (#277, decision 1).
BARE_VERSION = Version(
    id=7403,
    name="Hotfix",
    description=None,
    start_date=None,
    due_date=None,
    status="open",
    sharing="none",
    project=Ref(id=None, name=None),
)
# A version shared by a project the API key can't see, as 17 and later send
# it (the undisclosed URN): the same reference, with a due date alone.
UNDISCLOSED_VERSION = Version(
    id=7404,
    name="Shared baseline",
    description=None,
    start_date=None,
    due_date=date(2027, 6, 30),
    status="closed",
    sharing="system",
    project=Ref(id=None, name=None),
)

# connection
SYSTEM_USER = Notice(code="system_user", field=None, message=SYSTEM_USER_NOTE)
UNTESTED = Notice(
    code="version_untested",
    field="supported",
    message="OpenProject 19.7.501 is newer than the supported versions (15–18): "
    "it isn't supported until a release of op-mcp is tested on it, though most "
    "tools should work.",
)
UNREADABLE = Notice(
    code="version_unreadable",
    field="supported",
    message="OpenProject's version 'nightly build 7501' couldn't be read, so "
    "whether it is one of the supported versions (15–18) is unknown; "
    "version-specific checks are skipped.",
)

# attachments
ATTACHMENT = Attachment(
    id=7601,
    file_name="test-plan.md",
    size_bytes=20817,
    content_type="text/markdown",
    description="Acceptance test plan",
    author=Ref(id=7602, name="Grace Hopper"),
    created_at=datetime(2026, 11, 26, 12, 16, 5, 168000, tzinfo=UTC),
    status="uploaded",
    container=Ref(id=7600, name="Write the acceptance tests"),
    container_kind="work_package",
)
# One with what can be null or empty left so: no description, an author
# link without a title (OpenProject sends a user's name as the title), and
# on a meeting. It isn't a finished upload (#449): no recording has one,
# so it is built from the representer here.
BARE_ATTACHMENT = Attachment(
    id=7603,
    file_name="scan.pdf",
    size_bytes=7604,
    content_type="application/pdf",
    description=None,
    author=Ref(id=7605, name=None),
    created_at=datetime(2026, 10, 9, 7, 5, 0, tzinfo=UTC),
    status="quarantined",
    container=Ref(id=7621, name="Weekly sync"),
    container_kind="meeting",
)
# One on a wiki page (#539), and the page.
WIKI_ATTACHMENT = Attachment(
    id=7614,
    file_name="round-3-report.md",
    size_bytes=7615,
    content_type="text/plain",
    description="Report of development round 3",
    author=Ref(id=7616, name="Ada Lovelace"),
    created_at=datetime(2026, 12, 12, 17, 30, 45, 585000, tzinfo=UTC),
    status="uploaded",
    container=Ref(id=7617, name="Round 3"),
    container_kind="wiki_page",
)
WIKI_PAGE = WikiPage(
    id=7617,
    title="Round 3",
    project=Ref(id=7618, name="Optics lab"),
    attachments=[WIKI_ATTACHMENT],
)
# A file whose text is longer than the inline limit: the text is cut.
CUT_TEXT = "Line 1 of the release checklist\nLine 2 of the release checklist"


# time entries. Hours of 100 or more, so the parity check finds them by value;
# one whose minutes aren't a whole hundredth of an hour (7701's 20 minutes),
# which the text gives to every digit, as the JSON does.
TIME_ENTRY_HOURS = Fraction(361, 3)  # PT120H20M, exactly
TIME_ENTRY = TimeEntry(
    id=7701,
    hours=float(TIME_ENTRY_HOURS),
    ongoing=False,
    spent_on=date(2026, 11, 3),
    project=Ref(id=7712, name="Laser lab"),
    work_package=Ref(id=7702, name="Calibrate laser module"),
    user=Ref(id=7703, name="Ada Lovelace"),
    activity=Ref(id=7704, name="Development"),
    comment="Alignment of the second arm",
)
# One with what can be null left so: a running timer (no hours), no work
# package (a meeting), no activity and no comment, and a project and a user
# link without a title.
BARE_TIME_ENTRY = TimeEntry(
    id=7705,
    hours=None,
    ongoing=True,
    spent_on=date(2025, 6, 30),
    project=Ref(id=7713, name=None),
    work_package=None,
    user=Ref(id=7706, name=None),
    activity=None,
    comment=None,
)
# One on a work package the API key can't see (17.6+), with a comment of
# several lines.
HIDDEN_TIME_ENTRY = TimeEntry(
    id=7707,
    hours=101.25,
    ongoing=False,
    spent_on=date(2026, 10, 1),
    project=Ref(id=7719, name="Optics (archive)"),
    work_package=Ref(id=None, name=None),
    user=Ref(id=7708, name="Grace Hopper"),
    activity=Ref(id=7709, name="Testing"),
    comment="Ran the suite.\nTwo failures left.",
)
TIME_ENTRY_ACTIVITY = TimeEntryActivity(id=7710, name="Management", is_default=True)
OTHER_ACTIVITY = TimeEntryActivity(id=7711, name="Specification", is_default=False)

# users and roles
USER = User(
    id=7801,
    name="Ada Lovelace",
    email="ada@example.test",
    login="ada.lovelace",
    status="active",
    admin=True,
    created_at=datetime(2026, 3, 2, 8, 15, 30, 250000, tzinfo=UTC),
    updated_at=datetime(2026, 11, 20, 16, 45, 10, 500000, tzinfo=UTC),
)
# Another user as a member's API key sees them: the ID and the name only.
BARE_USER = User(
    id=7802,
    name="Charles Babbage",
    email=None,
    login=None,
    status=None,
    admin=None,
    created_at=None,
    updated_at=None,
)
# A locked user who isn't an administrator, as an admin sees them.
LOCKED_USER = UserItem(
    id=7803,
    name="Mary Somerville",
    email="mary@example.test",
    login="mary.somerville",
    status="locked",
    admin=False,
)


def _user_item(user: User) -> UserItem:
    return UserItem(**user.model_dump(exclude={"created_at", "updated_at"}))


# One role of each kind, and one whose kind couldn't be found out.
PROJECT_ROLE = Role(id=7811, name="Developer", kind="project")
OTHER_ROLES = [
    Role(id=7812, name="Project auditor", kind="global"),
    Role(id=7813, name="Non member", kind="builtin"),
    Role(id=7814, name="Work package editor", kind="other"),
]

# memberships: a user's in a project with two roles, a group's, a placeholder
# user's, and a global one (no project; admins only)
MEMBERSHIP = Membership(
    id=7901,
    member=Ref(id=7902, name="Ada Lovelace"),
    member_kind="user",
    project=Ref(id=7903, name="Platform"),
    roles=[Ref(id=7904, name="Developer"), Ref(id=7905, name="Reviewer")],
    created_at=datetime(2026, 9, 14, 6, 40, 2, 718000, tzinfo=UTC),
    updated_at=datetime(2026, 11, 3, 15, 21, 49, 64000, tzinfo=UTC),
)
GLOBAL_MEMBERSHIP = Membership(
    id=7906,
    member=Ref(id=7907, name="Optics team"),
    member_kind="group",
    project=None,
    roles=[Ref(id=7908, name="Staff manager")],
    created_at=datetime(2026, 8, 1, 12, 0, 30, 5000, tzinfo=UTC),
    updated_at=datetime(2026, 8, 2, 13, 1, 31, 6000, tzinfo=UTC),
)
PLACEHOLDER_MEMBERSHIP = MembershipItem(
    id=7909,
    member=Ref(id=7910, name="Designer to be hired"),
    member_kind="placeholder_user",
    project=Ref(id=7903, name="Platform"),
    roles=[Ref(id=7911, name="Planner")],
)


def _membership_item(membership: Membership) -> MembershipItem:
    return MembershipItem(**membership.model_dump(exclude={"created_at", "updated_at"}))


# work packages (#277 area 5). A percentage below 100 isn't found by value:
# the samples that publish one give 100. The first subject holds "(ID:",
# which a list quotes (``list_value``, #463).
WORK_PACKAGE_ITEM = WorkPackageItem(
    id=8601,
    display_id="OPT-8601",
    subject="Align the interferometer (ID: see bench log)",
    type=Ref(id=8602, name="Task"),
    status=Ref(id=8603, name="In progress"),
    is_closed=False,
    priority=Ref(id=8604, name="High"),
    assignee=Ref(id=8605, name="Ada Lovelace"),
    parent=ParentRef(id=8606, name="Optics bench", display_id="OPT-8606"),
    start_date=date(2026, 9, 14),
    due_date=date(2026, 10, 2),
    is_milestone=False,
    percentage_done=100,
)
# What can be null left so: nobody assigned, no parent, no dates, progress
# not set, no displayId (before 17.4), names OpenProject didn't send, and
# closed-ness op-mcp couldn't read (#569).
BARE_WORK_PACKAGE_ITEM = WorkPackageItem(
    id=8607,
    display_id=None,
    subject="Order lenses",
    type=Ref(id=8608, name=None),
    status=Ref(id=8609, name=None),
    is_closed=None,
    priority=Ref(id=8610, name=None),
    assignee=None,
    parent=None,
    start_date=None,
    due_date=None,
    is_milestone=False,
    percentage_done=None,
)
# A milestone: one date, as both start_date and due_date; a subject of
# several lines, which a list joins; a closed status.
MILESTONE_ITEM = WorkPackageItem(
    id=8611,
    display_id="8611",
    subject="Beta\nrelease",
    type=Ref(id=8612, name="Milestone"),
    status=Ref(id=8613, name="Closed"),
    is_closed=True,
    priority=Ref(id=8614, name="Normal"),
    assignee=Ref(id=8615, name=None),
    parent=None,
    start_date=date(2026, 12, 21),
    due_date=date(2026, 12, 21),
    is_milestone=True,
    percentage_done=None,
)
OVERDUE_ITEM = WorkPackageListItem(
    **WORK_PACKAGE_ITEM.model_dump(), days_overdue=120, days_left=None
)
DUE_SOON_ITEM = WorkPackageListItem(
    **{**MILESTONE_ITEM.model_dump(), "id": 8616, "display_id": "8616"},
    days_overdue=None,
    days_left=130,
)
WORK_PACKAGE = WorkPackage(
    id=8621,
    display_id="OPT-8621",
    subject="Calibrate the laser",
    description="## Steps\n\n1. Warm up\n2. Measure\n\n```\n# not a heading\n```",
    type=Ref(id=8622, name="Task"),
    status=Ref(id=8623, name="In progress"),
    is_closed=False,
    priority=Ref(id=8624, name="High"),
    project=ProjectRef(id=8625, name="Optics lab", identifier="optics-lab"),
    assignee=Ref(id=8626, name="Grace Hopper"),
    parent=ParentRef(id=8627, name="Laser bench", display_id="OPT-8627"),
    versions=[Ref(id=8628, name="Sprint 12"), Ref(id=8629, name="Release 3")],
    category=Ref(id=8648, name="Optics assembly"),
    start_date=date(2026, 11, 2),
    due_date=date(2026, 11, 20),
    is_milestone=False,
    schedule_manually=True,
    percentage_done=100,
    lock_version=8630,
    created_at=datetime(2026, 10, 28, 9, 12, 0, 120000, tzinfo=UTC),
    updated_at=datetime(2026, 11, 18, 13, 6, 23, 457000, tzinfo=UTC),
)
# What can be null or empty left so, a link without a title, and a project
# from its link alone (no identifier).
BARE_WORK_PACKAGE = WorkPackage(
    id=8631,
    display_id=None,
    subject="Order lenses",
    description=None,
    type=Ref(id=8632, name=None),
    status=Ref(id=8633, name=None),
    is_closed=None,
    priority=Ref(id=8634, name=None),
    project=ProjectRef(id=8635, name=None, identifier=None),
    assignee=None,
    parent=None,
    versions=[],
    category=None,
    start_date=None,
    due_date=None,
    is_milestone=False,
    schedule_manually=False,
    percentage_done=None,
    lock_version=8636,
    created_at=datetime(2025, 5, 6, 7, 8, 9, 10000, tzinfo=UTC),
    updated_at=datetime(2025, 6, 7, 8, 9, 10, 11000, tzinfo=UTC),
)
MILESTONE = WorkPackage(
    **{
        **BARE_WORK_PACKAGE.model_dump(),
        "id": 8637,
        "display_id": "8637",
        "start_date": date(2026, 12, 21),
        "due_date": date(2026, 12, 21),
        "is_milestone": True,
        "assignee": Ref(id=8638, name=None),
        "parent": ParentRef(id=8639, name=None, display_id="8639"),
    }
)


# relation candidates (#241)
CANDIDATE = RelationCandidate(
    id=8941,
    display_id="BENCH-17",
    subject="Calibrate the bench",
    type=Ref(id=8942, name="Task"),
    status=Ref(id=8943, name="In progress"),
    project=Ref(id=8944, name="Bench rebuild"),
)
NUMBERED_CANDIDATE = RelationCandidate(
    id=8945,
    display_id="8945",
    subject="Order the optics",
    type=Ref(id=8946, name="Milestone"),
    status=Ref(id=8947, name="New"),
    project=Ref(id=8948, name="Lab move"),
)
BARE_CANDIDATE = RelationCandidate(
    id=8949,
    display_id=None,
    subject="Line one\nline **two**",
    type=Ref(id=8950, name=None),
    status=Ref(id=8951, name="Done (ID: 3)"),
    project=Ref(id=8952, name="`quoted` project"),
)


# list_custom_fields (#56): a field of any value; a list with several values,
# cut, one of them hidden; one whose values couldn't be read, read-only, with
# a name that could read as list syntax.
QUANTITY_FIELD = CustomField(
    key="customField8981",
    name="Quantity",
    kind="integer",
    multiple=False,
    required=True,
    writable=True,
    restricted=False,
    allowed_values=[],
    allowed_total=None,
)
CUSTOM_FIELDS = CustomFieldList(
    project_id=8982,
    type=Ref(id=8983, name="Purchase **request**"),
    field=None,
    value_contains="ano **8981**",
    items=[
        QUANTITY_FIELD,
        CustomField(
            key="customField8984",
            name="Finish",
            kind="list",
            multiple=True,
            required=False,
            writable=True,
            restricted=True,
            allowed_values=[
                Ref(id=8985, name="Anodised"),
                Ref(id=8986, name="Raw\n**x** (ID: 3)"),
            ],
            allowed_total=8987,
        ),
        CustomField(
            key="customField8988",
            name="Reviewer\n**two** (ID: 4)",
            kind="user",
            multiple=False,
            required=False,
            writable=False,
            restricted=True,
            allowed_values=[],
            allowed_total=None,
        ),
    ],
    page=page_of_list(range(3)),
    notices=[
        Notice(code="values_cut", field="items", message="A sample cut notice."),
        Notice(
            code="values_unavailable", field="items", message="A sample values notice."
        ),
    ],
)

# watchers (#53): one whose name could read as list syntax.
WATCHER = Watcher(id=8961, name="Mara Lindqvist")
SPACED_WATCHER = Watcher(id=8962, name="Line one\nline **two** (ID: 3)")


# files linked to a work package (#707): one with everything, and one that
# OpenProject never read, in a storage whose name could read as list syntax.
FILE_LINK = FileLink(
    id=9101,
    name="Bench drawing (rev 4).pdf",
    mime_type="application/pdf",
    last_modified_by="Mara Lindqvist",
    last_modified_at=datetime(2026, 11, 28, 14, 5, 6, 789000, tzinfo=UTC),
    storage=Ref(id=9102, name="Team drawings"),
    access="allowed",
    storage_url="https://files.example.test/index.php/f/9103?openfile=1",
    openproject_url="https://op.example.test/api/v3/file_links/9101/open",
)
BARE_FILE_LINK = FileLink(
    id=9104,
    name=None,
    mime_type=None,
    last_modified_by=None,
    last_modified_at=None,
    storage=Ref(id=9105, name="Line one\nline **two** (ID: 3)"),
    access="unknown",
    storage_url=None,
    openproject_url="https://op.example.test/api/v3/file_links/9104/open",
)
FOLDER_LINK = FileLink(
    id=9106,
    name="Site photos",
    mime_type="application/x-op-directory",
    last_modified_by="Line one\nline **three** (ID: 4)",
    last_modified_at=datetime(2026, 11, 29, 15, 6, 7, 891000, tzinfo=UTC),
    storage=None,
    access="not_allowed",
    storage_url=None,
    openproject_url="https://op.example.test/api/v3/file_links/9106/open",
)


# saved queries (#54): one with everything, whose name and values could read as
# list syntax, and one saved outside any project, with nothing else.
QUERY_FIELDS = {
    "id": 8981,
    "name": "Line one\nline **two** (ID: 3)",
    "project": Ref(id=8982, name="Optics lab"),
    "public": True,
    "owner": Ref(id=8983, name="Mara Lindqvist"),
    "group_by": "Assignee",
    "filters": [
        QueryFilter(name="Status", operator="open", values=[]),
        QueryFilter(
            name="Target versions", operator="is (OR)", values=["1.0\nbeta", "**2.0**"]
        ),
    ],
}
BARE_QUERY_FIELDS = {
    "id": 8984,
    "name": "Everything",
    "project": None,
    "public": False,
    "owner": None,
    "group_by": None,
    "filters": [],
}
QUERY_SUMS = QuerySums(estimated_hours=898.25, remaining_hours=897.5, story_points=8985)
NO_QUERY_SUMS = QuerySums(estimated_hours=None, remaining_hours=None, story_points=None)
HIDDEN_QUERY = SavedQueryItem(
    **BARE_QUERY_FIELDS
    | {"project": Ref(id=None, name=None), "owner": Ref(id=None, name=None)},
    kind=None,
)


# notifications (#55): a mention with everything set, whose names could read as
# list syntax, and a date alert, which nobody caused, about a date since removed.
MENTION = Notification(
    id=8981,
    read=False,
    reason="mentioned",
    work_package=Ref(id=8982, name="Line one\nline **two** (ID: 3)"),
    project=Ref(id=8983, name="Optics lab"),
    actor=Ref(id=8984, name="Mara Lindqvist"),
    activity_id=8985,
    date_alert=None,
    created_at=datetime(2026, 11, 30, 21, 8, 11, 501000, tzinfo=UTC),
)
DATE_ALERT = DateAlert(field="due_date", value=date(2027, 3, 5))
ALERT = Notification(
    id=8986,
    read=True,
    reason="dateAlert",
    work_package=Ref(id=8987, name="Calibrate the detector"),
    project=Ref(id=8983, name="Optics lab"),
    actor=None,
    activity_id=None,
    date_alert=DATE_ALERT,
    created_at=datetime(2026, 12, 1, 5, 0, 0, tzinfo=UTC),
)
REMOVED_DATE_ALERT = ALERT.model_copy(
    update={"id": 8988, "date_alert": DateAlert(field="start_date", value=None)}
)


def _work_package_page(count: int, total: int, **fields: object) -> Page:
    return Page(
        **{
            "offset": 0,
            "count": count,
            "total": total,
            "total_exact": True,
            "next_offset": None,
            "truncated": False,
            **fields,
        }
    )


# meetings (#661). One with everything: names that could read as list syntax,
# notes and an outcome of several lines, a work package and a participant the
# API key can't see, a deleted work package, the backlog, and a page of a long
# agenda. Then one from a version that gives no agenda, and one from a
# version that gives no outcomes, with a section OpenProject didn't list.
MEETING_SUMMARY = MeetingSummary(
    id=9001,
    title="Steering **group**\nQ1",
    starts_at=datetime(2027, 2, 4, 13, 30, 0, tzinfo=UTC),
    duration_hours=101.25,
    location="Room 4\nfirst floor",
    state="in_progress",
    project=Ref(id=9002, name="Pump redesign"),
    series=Ref(id=9003, name=None),
)
BARE_MEETING_SUMMARY = MeetingSummary(
    id=9004,
    title="Kick-off",
    starts_at=None,
    duration_hours=None,
    location=None,
    state=None,
    project=Ref(id=None, name=None),
    series=None,
)
MEETING_NOTES = "Compare:\n\n- labour\n- parts\n\n```\n  total = 3\n```"
MEETING = Meeting(
    **MEETING_SUMMARY.model_dump(),
    author=Ref(id=9005, name="Ann Lee"),
    participants=[
        Ref(id=9006, name="Sam Doe"),
        Ref(id=9007, name="Kim\n**Roe**"),
        Ref(id=None, name=None),
    ],
    attachments=[ATTACHMENT],
    agenda=Agenda(
        sections=[
            AgendaSection(
                id=9010,
                title="Status `now`",
                backlog=False,
                total_items=104,
                items=[
                    AgendaItem(
                        id=9011,
                        kind="simple",
                        title="Budget (ID: 5)",
                        work_package=None,
                        notes=MEETING_NOTES,
                        duration_hours=100.25,
                        presenter=Ref(id=9012, name="Lou Fox"),
                        outcomes=[
                            MeetingOutcome(
                                id=9013,
                                kind="decision",
                                notes="Buy two pumps:\none now, one in May",
                                work_package=None,
                            ),
                            MeetingOutcome(
                                id=9014,
                                kind="work_package",
                                notes=None,
                                work_package=Ref(id=9015, name="Order the pumps"),
                            ),
                            MeetingOutcome(
                                id=9016,
                                kind="work_package",
                                notes=None,
                                work_package=None,
                            ),
                        ],
                    ),
                    AgendaItem(
                        id=9017,
                        kind="work_package",
                        title=None,
                        work_package=Ref(id=None, name=None),
                        notes=None,
                        duration_hours=None,
                        presenter=None,
                        outcomes=[],
                    ),
                ],
            ),
            AgendaSection(id=9018, title=None, backlog=True, total_items=105, items=[]),
        ],
        total_items=209,
        offset=102,
        next_offset=134,
    ),
    created_at=datetime(2026, 12, 1, 8, 0, 0, tzinfo=UTC),
    updated_at=datetime(2026, 12, 15, 9, 10, 11, tzinfo=UTC),
    notices=[Notice(code="sample", field=None, message="A sample meeting notice.")],
)
assert MEETING.agenda is not None
AGENDA_ITEMS = MEETING.agenda.sections[0].items
WRITTEN_MEETING = {
    **dict(MEETING_SUMMARY),
    "participants": [
        Ref(id=9101, name="Sam Doe"),
        Ref(id=9102, name="Kim\n**Roe**"),
        Ref(id=None, name=None),
    ],
    "notify": True,
    "notices": [
        Notice(code="sample", field="notify", message="A sample write notice.")
    ],
}
PLACED_ITEM = {
    **dict(AGENDA_ITEMS[0]),
    "section": Ref(id=9104, name="Status `now`"),
    "meeting": Ref(id=9105, name="Kick-off"),
}
PLACED_BARE_ITEM = {
    **dict(AGENDA_ITEMS[1]),
    "section": Ref(id=9106, name=None),
    "meeting": Ref(id=9107, name=None),
}
MEETING_WITHOUT_AGENDA = Meeting(
    **BARE_MEETING_SUMMARY.model_dump(),
    author=None,
    participants=None,
    attachments=[],
    agenda=None,
    created_at=datetime(2026, 11, 3, 8, 0, 0, tzinfo=UTC),
    updated_at=datetime(2026, 11, 4, 9, 10, 11, tzinfo=UTC),
    notices=[],
)
MEETING_WITHOUT_OUTCOMES = MEETING.model_copy(
    update={
        "id": 9020,
        "agenda": Agenda(
            sections=[
                AgendaSection(
                    id=9021,
                    title="Agenda backlog",
                    backlog=None,
                    total_items=101,
                    items=[
                        AgendaItem(
                            id=9022,
                            kind="simple",
                            title="Later topic",
                            work_package=None,
                            notes=None,
                            duration_hours=None,
                            presenter=None,
                            outcomes=None,
                        )
                    ],
                )
            ],
            total_items=101,
            offset=100,
            next_offset=None,
        ),
    }
)

# work-package reference lists, activities and allowed values (#277 area 7).
# Positions are distinctive too: the sample check finds them by value.
WORK_PACKAGE_TYPE = WorkPackageType(
    id=8701, name="Calibration", is_default=True, is_milestone=False
)
MILESTONE_TYPE = WorkPackageType(
    id=8702, name="Gate\nreview", is_default=False, is_milestone=True
)
WORK_PACKAGE_STATUS = WorkPackageStatus(
    id=8703, name="Commissioning", position=8704, is_default=True, is_closed=False
)
CLOSED_STATUS = WorkPackageStatus(
    id=8705, name="Shelved", position=8706, is_default=False, is_closed=True
)
WORK_PACKAGE_PRIORITY = WorkPackagePriority(
    id=8707, name="Pressing", position=8708, is_default=True, is_active=True
)
RETIRED_PRIORITY = WorkPackagePriority(
    id=8709, name="Someday", position=8710, is_default=False, is_active=False
)
# A category with a default assignee, one without, and one whose default
# assignee the API key can't name.
WORK_PACKAGE_CATEGORY = WorkPackageCategory(
    id=8750, name="Optics assembly", default_assignee=Ref(id=8751, name="Ada Lovelace")
)
BARE_CATEGORY = WorkPackageCategory(id=8752, name="Spare\nparts", default_assignee=None)
UNNAMED_ASSIGNEE_CATEGORY = WorkPackageCategory(
    id=8753, name="Mounts", default_assignee=Ref(id=8754, name=None)
)
# A comment and more than three changes, all of which the text prints; an
# internal comment of several lines, longer than 1.x's list showed, which
# the text prints whole; changes alone, by a user whose name the API key
# can't read; one by no user OpenProject names; and one by a user OpenProject
# says the API key can't see (the undisclosed link), which reads "hidden",
# unlike the one by no user. The kind "comment" is also in the internal
# comment's "🔒 Internal comment" line, so a list of ACTIVITY alone shows
# the kind can't be found there by chance.
ACTIVITY = WorkPackageActivity(
    id=8711,
    kind="comment",
    user=Ref(id=8712, name="Ada Lovelace"),
    created_at=datetime(2026, 11, 3, 10, 20, 30, 125000, tzinfo=UTC),
    comment="Aligned the **mirrors**.",
    internal=False,
    details=[
        "Status changed from Planned to Commissioning",
        "Priority changed from Someday to Pressing",
        "% Complete changed from 0% to 100%",
        "Assignee set to Ada Lovelace",
    ],
)
INTERNAL_ACTIVITY = WorkPackageActivity(
    id=8713,
    kind="comment",
    user=Ref(id=8714, name="Grace Hopper"),
    created_at=datetime(2026, 11, 4, 11, 21, 31, 250000, tzinfo=UTC),
    comment="Budget note for the team.\n" + "The vendor quote is pending. " * 8,
    internal=True,
    details=[],
)
CHANGES_ACTIVITY = WorkPackageActivity(
    id=8715,
    kind="changes",
    user=Ref(id=8716, name=None),
    created_at=datetime(2026, 11, 5, 12, 22, 32, 375000, tzinfo=UTC),
    comment=None,
    internal=False,
    details=["Subject changed from Old to Align\nthe bench"],
)
ANONYMOUS_ACTIVITY = WorkPackageActivity(
    id=8717,
    kind="changes",
    user=None,
    created_at=datetime(2026, 11, 6, 13, 23, 33, 500000, tzinfo=UTC),
    comment=None,
    internal=False,
    details=["Due date set to 2026-12-24"],
)
HIDDEN_USER_ACTIVITY = WorkPackageActivity(
    id=8748,
    kind="changes",
    user=Ref(id=None, name=None),
    created_at=datetime(2026, 11, 7, 14, 24, 34, 625000, tzinfo=UTC),
    comment=None,
    internal=False,
    details=["Start date set to 2026-12-21"],
)
# The fields of an edit form: a link the proposed changes change (the
# status), a list of links, a link the API key can't see (the undisclosed
# link), a date, a duration, an integer, a decimal and a boolean (whose
# allowed values are booleans), a long text of several lines, which the text
# prints whole, a read-only one, one without a list of allowed values and one
# that accepts none, and a list cut at its limit (the first values of many).
# No current or proposed value is repeated among the allowed values, or as an
# echoed ID labelled as one, so the sample check finds each where it is meant
# to be printed, not through a copy.
STATUS_FIELD = AllowedField(
    field="status",
    name="Status",
    writable=True,
    current=Ref(id=8718, name="Planned"),
    proposed=Ref(id=8719, name="Commissioning"),
    changed=True,
    allowed_values=[
        Ref(id=8746, name="Bench testing"),
        Ref(id=8720, name="Shelved"),
        Ref(id=None, name="Hidden status"),
    ],
    allowed_total=8738,
)
VERSIONS_FIELD = AllowedField(
    field="targetVersions",
    name="Target versions",
    writable=True,
    current=[Ref(id=8721, name="Sprint 87"), Ref(id=8722, name=None)],
    proposed=[Ref(id=8721, name="Sprint 87"), Ref(id=8722, name=None)],
    changed=False,
    # A name holding "(ID:", which the Allowed line quotes (#463).
    allowed_values=[
        Ref(id=8744, name="Sprint 89 (ID: next)"),
        Ref(id=8745, name=None),
    ],
    allowed_total=8739,
)
HIDDEN_VERSION_FIELD = AllowedField(
    field="version",
    name="Version",
    writable=True,
    current=Ref(id=None, name=None),
    proposed=Ref(id=8742, name="Sprint 88"),
    changed=True,
    allowed_values=[Ref(id=8742, name="Sprint 88"), Ref(id=None, name=None)],
    allowed_total=8743,
)
ASSIGNEE_FIELD = AllowedField(
    field="assignee",
    name="Assignee",
    writable=True,
    current=None,
    proposed=None,
    changed=False,
    allowed_values=[
        Ref(id=8723, name="Ada Lovelace"),
        Ref(id=8724, name="Grace\nHopper"),
        Ref(id=8725, name=None),
    ],
    allowed_total=8726,
)
DATE_FIELD = AllowedField(
    field="dueDate",
    name="Finish date",
    writable=True,
    current=date(2026, 8, 7),
    proposed=date(2026, 9, 8),
    changed=True,
    allowed_values=[],
    allowed_total=None,
)
DURATION_FIELD = AllowedField(
    field="estimatedTime",
    name="Work",
    writable=True,
    current="P3DT7H",
    proposed="P3DT7H",
    changed=False,
    allowed_values=[],
    allowed_total=None,
)
POSITION_FIELD = AllowedField(
    field="position",
    name="Position",
    writable=False,
    current=8727,
    proposed=8727,
    changed=False,
    allowed_values=[],
    allowed_total=None,
)
SCHEDULING_FIELD = AllowedField(
    field="scheduleManually",
    name="Manual scheduling",
    writable=True,
    current=True,
    proposed=False,
    changed=True,
    allowed_values=[True, False],
    allowed_total=8741,
)
COST_FIELD = AllowedField(
    field="customField87",
    name="Unit cost",
    writable=True,
    current=8728.125,
    proposed=8728.125,
    changed=False,
    allowed_values=[],
    allowed_total=None,
)
NOTES_FIELD = AllowedField(
    field="customField88",
    name="Notes",
    writable=True,
    current="Short note 8729\nwith a second line",
    proposed="Bench log 8730:\n" + "the reading drifts by a micron. " * 10,
    changed=True,
    allowed_values=[],
    allowed_total=None,
)
EDIT_REPORT = AllowedValuesReport(
    work_package_id=8731,
    project_id=None,
    fields=[
        STATUS_FIELD,
        VERSIONS_FIELD,
        HIDDEN_VERSION_FIELD,
        ASSIGNEE_FIELD,
        DATE_FIELD,
        DURATION_FIELD,
        POSITION_FIELD,
        SCHEDULING_FIELD,
        COST_FIELD,
        NOTES_FIELD,
    ],
    validation_errors=[
        FieldError(
            field="status",
            attribute="status",
            message="Status is invalid because no valid transition exists.",
        ),
        FieldError(field="base", attribute=None, message=None),
    ],
    notices=[
        Notice(
            code="unknown_field",
            field="fields",
            message="Unknown field(s): bogus. Available: dueDate, status",
        )
    ],
    proposed_type_id=8732,
    proposed_status_id=8719,
    proposed_project_id=8733,
)
# A new work package's create form: the values it would be created with, and
# no validation error; and an edit form without proposed changes.
NEW_REPORT = AllowedValuesReport(
    work_package_id=None,
    project_id=8734,
    fields=[
        AllowedField(
            field="type",
            name="Type",
            writable=True,
            current=None,
            proposed=Ref(id=8701, name="Calibration"),
            changed=False,
            allowed_values=[Ref(id=8747, name="Inspection")],
            allowed_total=8740,
        )
    ],
    validation_errors=[],
    notices=[],
    proposed_type_id=8701,
    proposed_status_id=None,
    proposed_project_id=None,
)
PLAIN_REPORT = AllowedValuesReport(
    work_package_id=8735,
    project_id=None,
    fields=[VERSIONS_FIELD],
    validation_errors=[],
    notices=[],
    proposed_type_id=None,
    proposed_status_id=None,
    proposed_project_id=None,
)


# sprints (#277 area 6): a sprint in progress, one in planning without
# dates, one with a start only, one whose project the API key can't see, in
# a status OpenProject may add, with a name of several lines
SPRINT_ITEM = SprintItem(
    id=8801,
    name="Sprint 8801",
    status="active",
    project=Ref(id=8802, name="Optics lab"),
    start_date=date(2026, 9, 7),
    due_date=date(2026, 9, 18),
)
PLANNED_SPRINT_ITEM = SprintItem(
    id=8803,
    name="Planning\npoker",
    status="in_planning",
    project=Ref(id=8804, name="Laser bench"),
    start_date=None,
    due_date=None,
)
STARTED_SPRINT_ITEM = SprintItem(
    id=8805,
    name="Kick-off",
    status="completed",
    project=Ref(id=8806, name="Optics lab"),
    start_date=date(2026, 10, 5),
    due_date=None,
)
HIDDEN_PROJECT_SPRINT_ITEM = SprintItem(
    id=8807,
    name="Shared sprint",
    status="on_hold",
    project=Ref(id=None, name=None),
    start_date=None,
    due_date=date(2026, 11, 13),
)
SPRINT_ITEMS = [
    SPRINT_ITEM,
    PLANNED_SPRINT_ITEM,
    STARTED_SPRINT_ITEM,
    HIDDEN_PROJECT_SPRINT_ITEM,
]
SPRINT = Sprint(
    **SPRINT_ITEM.model_dump(),
    created_at=datetime(2026, 8, 3, 9, 30, 15, 123000, tzinfo=UTC),
    updated_at=datetime(2026, 8, 4, 10, 45, 30, 456000, tzinfo=UTC),
)


# Budgets (#63): one with every cost; one whose labor costs the API key may not
# see, and one whose unit costs it may not; and one on an OpenProject without cost types, its subject read as list
# syntax.
BUDGET_ITEMS = [
    BudgetItem(
        id=8531,
        subject="Prototype",
        work_package_count=8532,
        labor_costs="8,533.50 €",
        material_costs="1,034.25 €",
        overall_costs="9,567.75 €",
    ),
    BudgetItem(
        id=8534,
        subject="Tooling",
        work_package_count=8535,
        labor_costs=None,
        material_costs="8,540.00 €",
        overall_costs=None,
    ),
    BudgetItem(
        id=8536,
        subject="Travel (ID: old)",
        work_package_count=8537,
        labor_costs="8,538.00 EUR",
        material_costs=None,
        overall_costs="8,539.00 EUR",
    ),
    BudgetItem(
        id=8551,
        subject="Testing",
        work_package_count=8552,
        labor_costs="8,553.00 €",
        material_costs=None,
        overall_costs=None,
    ),
]


# A project's file storages (#540): a chosen folder; a folder ID as OneDrive
# writes them, in a storage whose name reads as list syntax; no folder; and a
# storage the API key can't see, in a mode OpenProject might add.
PROJECT_STORAGES = [
    ProjectStorage(
        id=8521,
        storage=Ref(id=8522, name="Drawings cloud"),
        folder_mode="manual",
        folder_id="8523",
    ),
    ProjectStorage(
        id=8524,
        storage=Ref(id=8525, name="Reports (ID: old)"),
        folder_mode="automatic",
        folder_id="01AZJL5PN6Y2GOVW8526",
    ),
    ProjectStorage(
        id=8527,
        storage=Ref(id=8528, name="Archive share"),
        folder_mode="inactive",
        folder_id=None,
    ),
    ProjectStorage(
        id=8529,
        storage=Ref(id=None, name=None),
        folder_mode="mirrored",
        folder_id=None,
    ),
]


# projects: a subproject with a description, a program in a portfolio, a
# top-level project, one whose parent the API key can't see, and (for the
# detail and the confirmations) one with a long, padded description. Their
# project statuses (#484): one at risk with a long explanation, which a list
# cuts; one on track without an explanation; none; and a long, padded
# explanation, which the detail prints whole
PROJECT = Project(
    id=8501,
    identifier="platform-web-8501",
    name="Platform web",
    kind="project",
    active=True,
    parent=Ref(id=8502, name="Platform `core`"),
    parent_kind="project",
    description="The **web** front end of the platform, from the login page "
    "to the account settings: 8503 words of goals.\n\nSecond paragraph.",
    status_code="at_risk",
    status_explanation="The **login** supplier is late: the single sign-on "
    "module ships in week 8521, two weeks after the release.\n\nPlan B.",
    public=True,
    created_at=datetime(2026, 7, 9, 10, 11, 12, 345000, tzinfo=UTC),
    updated_at=datetime(2026, 11, 20, 16, 17, 18, 901000, tzinfo=UTC),
)
PROGRAM = Project(
    id=8504,
    identifier="launch-8504",
    name="Launch effort",
    kind="program",
    active=False,
    parent=Ref(id=8505, name="Strategy group"),
    parent_kind="portfolio",
    description=None,
    status_code=None,
    status_explanation=None,
    public=False,
    created_at=datetime(2026, 6, 1, 8, 0, 0, 7000, tzinfo=UTC),
    updated_at=datetime(2026, 6, 2, 9, 30, 1, 8000, tzinfo=UTC),
)
TOP_LEVEL_PROJECT = Project(
    id=8506,
    identifier="operations-8506",
    name="Operations",
    kind="project",
    active=True,
    parent=None,
    parent_kind=None,
    description="Short note 8507.",
    status_code="on_track",
    status_explanation=None,
    public=False,
    created_at=datetime(2026, 5, 4, 3, 2, 1, 9000, tzinfo=UTC),
    updated_at=datetime(2026, 5, 5, 3, 2, 1, 10000, tzinfo=UTC),
)
HIDDEN_PARENT_PROJECT = Project(
    id=8508,
    identifier="visible-8508",
    name="Visible subproject",
    kind="project",
    active=True,
    parent=Ref(id=None, name=None),
    parent_kind=None,
    description=None,
    status_code=None,
    status_explanation=None,
    public=False,
    created_at=datetime(2026, 4, 3, 2, 1, 0, 11000, tzinfo=UTC),
    updated_at=datetime(2026, 4, 4, 2, 1, 0, 12000, tzinfo=UTC),
)

# A detail and both write confirmations print the description whole, as
# OpenProject sent it: this one is several KB long, with an indented first
# line, a CRLF, a tab and a trailing newline, so the exact comparison of a
# detail fails on a description cut or stripped. Only the detail and the
# confirmations use it: a list previews descriptions.
SPACED_PROJECT = Project(
    id=8512,
    identifier="handbook-8512",
    name="Handbook",
    kind="project",
    active=True,
    parent=Ref(id=8513, name="Documentation"),
    parent_kind="project",
    description="  Indented first line, 8514.\r\n\n"
    + "A long paragraph of goals and milestones for the writers. " * 100
    + "\n\tlast line\n",
    status_code="finished",
    status_explanation="  Indented explanation, 8516.\r\n\n"
    + "Every chapter is written and reviewed. " * 40
    + "\n\tlast line\n",
    public=True,
    created_at=datetime(2026, 3, 2, 1, 0, 59, 13000, tzinfo=UTC),
    updated_at=datetime(2026, 3, 3, 1, 0, 59, 14000, tzinfo=UTC),
)


# copy_project (#61): a part copied with its count, one left out whose
# count OpenProject words in another language (null), the members left out
# (with the notice that says what that takes with it), and what OpenProject
# 18 reports it couldn't copy. The copy was put under another parent than
# the one asked for. A copy that still runs has no project yet.
COPY_PARTS = [
    CopyPart(part="work_packages", name="Work packages", copied=True, in_template=8601),
    CopyPart(part="versions", name="Versions", copied=True, in_template=8602),
    CopyPart(part="wiki", name="Wiki-Seiten", copied=False, in_template=None),
    CopyPart(part="members", name="Project `members`", copied=False, in_template=8603),
]
MEMBERS_LEFT_OUT = Notice(
    code="members_not_copied",
    field="copy",
    message="Members are left out of the copy (sample 8604).",
)
PROJECT_COPY = ProjectCopy(
    template_id=8605,
    finished=True,
    project=PROJECT,
    job_id="5d1c8606-0000-4000-8000-000000008606",
    job_status="success",
    job_message="Created project Platform web 8607",
    parts=COPY_PARTS,
    errors=["Wiki page 8608 could not be copied:\nits title is taken."],
    notices=[
        MEMBERS_LEFT_OUT,
        Notice(
            code="parent_not_applied",
            field="parent_id",
            message="OpenProject put the copy under project #8502, not under "
            "project #8609 as asked.",
        ),
    ],
)
RUNNING_COPY = ProjectCopy(
    template_id=8610,
    finished=False,
    project=None,
    job_id="5d1c8611-0000-4000-8000-000000008611",
    job_status="in_process",
    job_message=None,
    parts=[*COPY_PARTS[:1], *COPY_PARTS[3:]],
    errors=[],
    notices=[
        MEMBERS_LEFT_OUT,
        Notice(
            code="copy_running",
            field=None,
            message="The copy was still running after 60 s (sample 8612).",
        ),
    ],
)


def _project_item(project: Project) -> ProjectItem:
    return ProjectItem(
        **project.model_dump(exclude={"public", "created_at", "updated_at"})
    )


# The list: the parent of PROJECT, PROJECT under it, the program (whose
# portfolio isn't listed), the top-level one, the one with a hidden parent
# and a top-level portfolio. No name holds a kind's word ("programme",
# "portfolio"): the sample check finds a value anywhere in the text, so such
# a name would hide a kind the text leaves out. The parent's name holds a
# backtick, which a list quotes (``list_value``, #463).
PROJECT_ITEMS = [
    ProjectItem(
        id=8502,
        identifier="platform-8502",
        name="Platform `core`",
        kind="project",
        active=True,
        parent=None,
        parent_kind=None,
        description=None,
        status_code="off_track",
        status_explanation="Two teams short 8517:\nhiring in progress.",
    ),
    *(
        _project_item(project)
        for project in (PROJECT, PROGRAM, TOP_LEVEL_PROJECT, HIDDEN_PARENT_PROJECT)
    ),
    ProjectItem(
        id=8511,
        identifier="growth-8511",
        name="Growth",
        kind="portfolio",
        active=True,
        parent=None,
        parent_kind=None,
        description=None,
        # An explanation without a status: OpenProject keeps both apart.
        status_code=None,
        status_explanation="Explained, but no status chosen yet 8518.",
    ),
]


# work-package writes (#277 area 8). The numbers a tool's sample carries are
# distinctive (3 digits or more, 81xx-84xx), so the parity check finds them
# by value: 130 or more work packages checked by the rescheduling check, and
# a delete's counts and hours, only in the samples.
WRITE_MOVED = RescheduledWorkPackage(
    work_package=Ref(id=8141, name="Align the mirrors"),
    changes=[
        ScheduleChange(
            field="start_date", before=date(2027, 4, 5), after=date(2027, 4, 12)
        ),
        ScheduleChange(field="due_date", before=None, after=date(2027, 4, 16)),
        ScheduleChange(field="schedule_manually", before=True, after=False),
    ],
)
WRITE_MOVED_MILESTONE = RescheduledWorkPackage(
    work_package=Ref(id=8142, name="Mirrors\naligned"),
    changes=[
        ScheduleChange(field="date", before=date(2027, 4, 23), after=date(2027, 4, 30)),
        ScheduleChange(field="schedule_manually", before=None, after=True),
    ],
)
WRITE_RESCHEDULED = Rescheduling(
    work_packages=[WRITE_MOVED, WRITE_MOVED_MILESTONE],
    checked=131,
    complete=True,
    error=None,
)
WRITE_RESCHEDULED_CUT = Rescheduling(
    work_packages=[WRITE_MOVED], checked=152, complete=False, error=None
)
WRITE_NONE_RESCHEDULED = Rescheduling(
    work_packages=[], checked=133, complete=True, error=None
)
WRITE_UNCHECKED = Rescheduling(
    work_packages=[], checked=None, complete=False, error="API Error 502: proxy"
)
WRITTEN_FIELDS = {
    **WORK_PACKAGE.model_dump(),
    "id": 8101,
    "display_id": "OPT-8101",
    "subject": "Grind the lenses",
    "type": Ref(id=8102, name="Task"),
    "status": Ref(id=8103, name="In progress"),
    "is_closed": False,
    "priority": Ref(id=8104, name="High"),
    "project": ProjectRef(id=8105, name="Optics lab", identifier="optics-lab"),
    "assignee": Ref(id=8106, name="Grace Hopper"),
    "parent": ParentRef(id=8107, name="Lens bench", display_id=None),
    "versions": [Ref(id=8108, name="Sprint 14"), Ref(id=8109, name=None)],
    "category": Ref(id=8190, name="Lens assembly"),
    "lock_version": 8110,
}
CREATED_WORK_PACKAGE = CreatedWorkPackage(
    **WRITTEN_FIELDS,
    custom_fields_set=[
        CustomFieldValue(key="customField8", name=None, value="Coated (ID: 8111)"),
        CustomFieldValue(key="customField9", name=None, value="Polished twice"),
    ],
    changes=[
        FieldChange(
            field="start_date",
            before=None,
            after=date(2026, 11, 9),
        ),
        FieldChange(
            field="responsible",
            before=None,
            after=Ref(id=8112, name="Ada"),
        ),
        FieldChange(
            field="category",
            before=None,
            after=Ref(id=8113, name=None),
        ),
        FieldChange(
            field="versions",
            before=None,
            after=[Ref(id=8114, name="Release 4"), Ref(id=8115, name="Patch 4.1")],
        ),
        FieldChange(
            field="description",
            before=None,
            after="## Template\n\nFill in: scope",
        ),
    ],
    rescheduled=WRITE_RESCHEDULED,
    notices=[
        Notice(
            code="dates_from_parent",
            field="parent_id",
            message="Notice 8116: a new child gets its parent's dates.",
        ),
        Notice(
            code="status_not_set",
            field="status_id",
            message="Notice 8117: created, but the status could not be set.",
        ),
    ],
)
# A description a type's template filled in, which the work package gives;
# a named custom field whose text has several lines; a parent set on its own
# whose subject has several lines, which the list of changes joins.
TEMPLATE = "## Checklist\n\n- [ ] Clean the bench\n- [ ] Log the run"
TEMPLATED_WORK_PACKAGE = CreatedWorkPackage(
    **{
        **WRITTEN_FIELDS,
        "id": 8143,
        "lock_version": 8144,
        "description": TEMPLATE,
    },
    custom_fields_set=[
        CustomFieldValue(
            key="customField8", name="Coating notes", value="First pass\nSecond pass"
        )
    ],
    changes=[
        FieldChange(
            field="parent",
            before=None,
            after=Ref(id=8145, name="Lens\nbench rebuild"),
        ),
        FieldChange(field="description", before=None, after=TEMPLATE),
    ],
    rescheduled=None,
    notices=[],
)
# A milestone given two dates, a description and a custom field cleared, and
# a field OpenProject didn't store; nothing set on its own, no parent.
CREATED_MILESTONE = CreatedWorkPackage(
    **{
        **MILESTONE.model_dump(),
        "id": 8121,
        "lock_version": 8122,
        "type": Ref(id=8123, name="Milestone"),
        "status": Ref(id=8124, name="New"),
        "priority": Ref(id=8125, name="Normal"),
        "project": ProjectRef(id=8126, name="Optics lab", identifier=None),
        "parent": None,
        "assignee": None,
    },
    custom_fields_set=[CustomFieldValue(key="customField8", name=None, value=None)],
    changes=[],
    rescheduled=None,
    notices=[
        Notice(
            code="milestone_date",
            field=None,
            message="Notice 8127: this is a milestone, it has a single date.",
        )
    ],
)
# A description longer than 200 characters, on several lines, so that the
# parity check itself fails on a description cut (1.x cut it at 200).
UPDATED_WORK_PACKAGE = UpdatedWorkPackage(
    **{
        **WRITTEN_FIELDS,
        "id": 8131,
        "lock_version": 8132,
        "description": "Grind both faces.\n\n"
        + " ".join(["Check the curvature after each pass and log it."] * 6)
        + "\n- Rinse\n- Dry",
    },
    custom_fields_set=[
        CustomFieldValue(
            key="customField8",
            name=None,
            value="Coated (ID: 8133), Anti-glare (ID: 8134)",
        ),
        CustomFieldValue(key="customField9", name=None, value="x" * 250),
    ],
    changes=[
        FieldChange(
            field="status",
            before=Ref(id=8135, name="New"),
            after=Ref(id=8136, name="Rejected"),
        ),
        FieldChange(
            field="versions",
            before=[Ref(id=8137, name="Sprint 13")],
            after=[],
        ),
        FieldChange(
            field="parent",
            before=Ref(id=8138, name="Old\nbench"),
            after=None,
        ),
        FieldChange(
            field="category",
            before=Ref(id=8191, name="Lens assembly"),
            after=Ref(id=8190, name="Lens assembly"),
        ),
        FieldChange(
            field="due_date",
            before=date(2026, 11, 6),
            after=date(2026, 11, 27),
        ),
        FieldChange(
            field="schedule_manually",
            before=True,
            after=False,
        ),
    ],
    # hidden by a move: one named (a name a list quotes, on two lines), one
    # whose name couldn't be read, its value on two lines (#568)
    custom_fields_hidden=[
        DroppedCustomField(
            key="customField10",
            name="Coating **grade**\nfinal",
            value="Grade A (ID: 8141)",
        ),
        DroppedCustomField(key="customField12", name=None, value="Polish\ntwice"),
    ],
    custom_fields_removed=[],
    rescheduled=WRITE_RESCHEDULED_CUT,
    notices=[
        Notice(
            code="schedule_mode_not_applied",
            field="schedule_manually",
            message="Notice 8139: schedule_manually=false was not applied.",
        ),
        Notice(
            code="percentage_done_read_only",
            field="percentage_done",
            message="Notice 8140: percentage_done was skipped.",
        ),
    ],
)
# Fields cleared and one OpenProject didn't store; nothing else changed or
# checked.
CLEARED_WORK_PACKAGE = UpdatedWorkPackage(
    **{
        **BARE_WORK_PACKAGE.model_dump(),
        "id": 8151,
        "lock_version": 8152,
        "type": Ref(id=8153, name="Task"),
        "status": Ref(id=8154, name="New"),
        "priority": Ref(id=8155, name="Normal"),
        "project": ProjectRef(id=8156, name="Optics lab", identifier=None),
    },
    custom_fields_set=[],
    changes=[],
    custom_fields_hidden=[],
    custom_fields_removed=[],
    rescheduled=WRITE_NONE_RESCHEDULED,
    notices=[],
)
# What the API key can't see: an assignee, a parent, and a value OpenProject
# changed on its own (the undisclosed link); and a percentage done
# OpenProject set on its own, which the work package doesn't give (its own
# 100 would hide the change's from the check).
HIDDEN_WRITTEN = UpdatedWorkPackage(
    **{
        **CLEARED_WORK_PACKAGE.model_dump(
            exclude={
                "custom_fields_set",
                "changes",
                "custom_fields_hidden",
                "custom_fields_removed",
                "rescheduled",
                "notices",
            }
        ),
        "id": 8157,
        "lock_version": 8158,
        "assignee": Ref(id=None, name=None),
        "parent": ParentRef(id=None, name=None, display_id=None),
    },
    custom_fields_set=[],
    custom_fields_hidden=[],
    custom_fields_removed=[],
    changes=[
        FieldChange(
            field="responsible",
            before=Ref(id=None, name=None),
            after=Ref(id=8159, name="Ada"),
        ),
        FieldChange(field="percentage_done", before=None, after=100),
    ],
    rescheduled=None,
    notices=[],
)
# A delete: descendants deleted, relations to work packages outside (a
# successor and a predecessor lost, a relates relation), relations between
# them and logged time counted, descendants kept (one detached), and some
# that couldn't be checked. The relations end at the deleted work package
# itself, so a descendant's ID is found only where the descendants are
# listed; subjects with line breaks at both ends of a relation and in the
# kept list. A descendant that couldn't be checked (kept_unchecked) is
# always among the descendants, so its ID and subject are found there and
# the parity check can't tell the unchecked list apart:
# tests/test_work_package_writes.py,
# test_a_delete_lists_the_descendants_it_couldnt_check, guards it.
DELETION = Deletion(
    descendants=[
        Ref(id=8162, name="Grind the lenses"),
        Ref(id=8163, name=None),
        Ref(id=8164, name="Coat\nthe lenses"),
    ],
    descendants_complete=True,
    relations=[
        RemovedRelation(
            id=8165,
            type="follows",
            from_work_package=Ref(id=8166, name="Mount the lenses"),
            to_work_package=Ref(id=8161, name="Lens\nbench"),
        ),
        RemovedRelation(
            id=8167,
            type="follows",
            from_work_package=Ref(id=8161, name="Lens\nbench"),
            to_work_package=Ref(id=8168, name="Order glass"),
        ),
        RemovedRelation(
            id=8169,
            type="relates",
            from_work_package=Ref(id=8161, name="Lens\nbench"),
            to_work_package=Ref(id=8170, name=None),
        ),
    ],
    relations_within=171,
    time_entries=172,
    logged_hours=173.25,
    kept=[
        KeptWorkPackage(
            work_package=Ref(id=8174, name="Inspect\nthe coating"),
            parent_removed=True,
        ),
        KeptWorkPackage(work_package=Ref(id=8175, name=None), parent_removed=False),
    ],
    kept_unchecked=[Ref(id=8163, name=None)],
    kept_error="API Error 503: maintenance",
    error=None,
)
# More descendants than the report lists, the listing cut at its limit.
DELETION_CUT = Deletion(
    descendants=[Ref(id=8200 + n, name=f"Part {8200 + n}") for n in range(30)],
    descendants_complete=False,
    relations=[],
    relations_within=231,
    time_entries=232,
    logged_hours=233.5,
    kept=[],
    kept_unchecked=[],
    kept_error=None,
    error=None,
)
# Nothing went with it, and op-mcp couldn't list what did: both stand alone,
# their counts of 0 not distinctive enough for a tool's sample.
NOTHING_DELETED = Deletion(
    descendants=[],
    descendants_complete=True,
    relations=[],
    relations_within=0,
    time_entries=0,
    logged_hours=0.0,
    kept=[],
    kept_unchecked=[],
    kept_error=None,
    error=None,
)
UNLISTED_DELETION = Deletion(
    descendants=[],
    descendants_complete=False,
    relations=[],
    relations_within=0,
    time_entries=0,
    logged_hours=0.0,
    kept=[],
    kept_unchecked=[],
    kept_error=None,
    error="API Error 500: boom",
)
COMMENT = WorkPackageComment(
    id=8181,
    kind="comment",
    user=Ref(id=8182, name="Ada Lovelace"),
    created_at=datetime(2026, 11, 30, 8, 0, 0, 125000, tzinfo=UTC),
    comment="Lenses **ground**.",
    internal=True,
    details=["Status changed from New to Ground", "Assignee set to Ada Lovelace"],
    work_package_id=8183,
    notices=[],
)
# Asked for as internal and posted publicly (OpenProject before 16.1); a long
# comment; a user whose name couldn't be looked up.
PUBLIC_COMMENT = WorkPackageComment(
    id=8184,
    kind="comment",
    user=Ref(id=8185, name=None),
    created_at=datetime(2026, 12, 1, 9, 30, 0, 250000, tzinfo=UTC),
    comment="Long note: " + "the coating needs a second pass. " * 8,
    internal=False,
    details=[],
    work_package_id=8186,
    notices=[
        Notice(
            code="internal_ignored",
            field="internal",
            message="Notice 8187: the comment was posted publicly.",
        )
    ],
)
# A user the API key can't see.
HIDDEN_USER_COMMENT = WorkPackageComment(
    **{**COMMENT.model_dump(), "id": 8194, "user": Ref(id=None, name=None)},
)
# No user named by OpenProject, and no comment text.
BARE_COMMENT = WorkPackageComment(
    id=8188,
    kind="comment",
    user=None,
    created_at=datetime(2026, 12, 2, 10, 45, 0, 500000, tzinfo=UTC),
    comment=None,
    internal=False,
    details=[],
    work_package_id=8189,
    notices=[],
)

# A comment edited (#59): both texts over several lines, with changes recorded
# in the same activity; and one of a user the API key can't see.
EDITED_COMMENT = UpdatedWorkPackageComment(
    id=8190,
    kind="comment",
    user=Ref(id=8191, name="Ada Lovelace"),
    created_at=datetime(2026, 12, 3, 11, 15, 0, 750000, tzinfo=UTC),
    comment="Coating **redone**.\n\n- twice",
    internal=True,
    details=["Status changed from Coated to Checked"],
    work_package_id=8192,
    previous_comment="Coating done.\n\n- once",
)
EDITED_HIDDEN_USER_COMMENT = UpdatedWorkPackageComment(
    **{
        **EDITED_COMMENT.model_dump(),
        "id": 8193,
        "user": Ref(id=None, name=None),
        "internal": False,
        "details": [],
    },
)


# relations (#277 area 9). The numbers a tool's sample carries are
# distinctive (3 digits or more), so the parity check finds them by value:
# a lag of 105 working days, and 120 work packages checked, past the
# rescheduling check's limit of 50, only in the samples.
MOVED = RescheduledWorkPackage(
    work_package=Ref(id=8921, name="Test the prototype"),
    changes=[
        ScheduleChange(
            field="start_date", before=date(2027, 3, 1), after=date(2027, 3, 8)
        ),
        ScheduleChange(field="due_date", before=None, after=date(2027, 3, 12)),
        ScheduleChange(field="schedule_manually", before=True, after=False),
    ],
)
MOVED_MILESTONE = RescheduledWorkPackage(
    work_package=Ref(id=8922, name="Prototype\naccepted"),
    changes=[
        ScheduleChange(field="date", before=date(2027, 3, 19), after=date(2027, 3, 26)),
        ScheduleChange(field="schedule_manually", before=None, after=True),
    ],
)
RESCHEDULED = Rescheduling(
    work_packages=[MOVED, MOVED_MILESTONE], checked=120, complete=True, error=None
)
RESCHEDULED_CUT = Rescheduling(
    work_packages=[MOVED], checked=150, complete=False, error=None
)
NONE_RESCHEDULED = Rescheduling(
    work_packages=[], checked=130, complete=True, error=None
)
NONE_RESCHEDULED_CUT = Rescheduling(
    work_packages=[], checked=140, complete=False, error=None
)
NONE_DEPEND = Rescheduling(work_packages=[], checked=0, complete=True, error=None)
UNCHECKED = Rescheduling(
    work_packages=[], checked=None, complete=False, error="API Error 503: maintenance"
)
RELATION = Relation(
    id=8901,
    type="follows",
    from_work_package=Ref(id=8911, name="Assemble the prototype"),
    to_work_package=Ref(id=8912, name="Order the parts"),
    lag=105,
    description="Wait for the parts to clear customs",
)
# A relates relation: no lag, no description, an end without a subject.
BARE_RELATION = Relation(
    id=8902,
    type="relates",
    from_work_package=Ref(id=8913, name="Write the manual"),
    to_work_package=Ref(id=8912, name=None),
    lag=None,
    description=None,
)
# A lag before the predecessor's finish (16.1+), and line breaks in a
# subject and the description (#423).
SPACED_RELATION = Relation(
    id=8903,
    type="follows",
    from_work_package=Ref(id=8912, name="Order\nthe parts"),
    to_work_package=Ref(id=8914, name="Book the\r\nlab"),
    lag=-110,
    description="Overlap\nby design",
)


def _created(relation: Relation, rescheduled: Rescheduling | None) -> CreatedRelation:
    return CreatedRelation(**relation.model_dump(), rescheduled=rescheduled)


def _updated(relation: Relation, rescheduled: Rescheduling | None) -> UpdatedRelation:
    return UpdatedRelation(**relation.model_dump(), rescheduled=rescheduled)


SAMPLES: list[ResultModel] = [
    Ref(id=42, name="Platform"),
    Ref(id=None, name=None),  # one the API key can't see
    Page(
        offset=20, count=20, total=45, total_exact=True, next_offset=40, truncated=False
    ),
    # A list read whole and cut at the safety limit, as page_of_fetch_all
    # builds it: count read of the total OpenProject reports.
    Page(
        offset=0, count=6, total=9, total_exact=True, next_offset=None, truncated=True
    ),
    Notice(code="scan_capped", field=None, message="Only the first 2000 were checked."),
    Notice(code="deprecated", field="status", message="Use status_ids instead."),
    SentLink(href="/api/v3/projects/3", title="Platform"),
    SentLink(href=None, title=None),  # a null href
    # news
    NEWS_ITEM,
    NEWS_ENTRY,
    BARE_NEWS,
    NewsList(
        items=[
            NEWS_ITEM,
            NewsItem(**BARE_NEWS.model_dump(exclude={"description"}), **NO_NEWS_SENT),
            LONG_NEWS_ITEM,
        ],
        page=Page(
            offset=20,
            count=3,
            total=45,
            total_exact=True,
            next_offset=23,
            truncated=False,
        ),
        notices=[
            Notice(
                code="parity_sample",
                field="project_id",
                message="Notice 7307: only the news of this project are listed.",
            )
        ],
    ),
    NewsList(
        items=[
            NewsItem(
                **SPACED_NEWS.model_dump(exclude={"description"}),
                project_link=SPACED_NEWS.project_link,
                author_link=SPACED_NEWS.author_link,
                created_at_text=SPACED_NEWS.created_at_text,
            ),
            LONG_SPACED_NEWS,
            BLANK_SUMMARY_NEWS,
        ],
        page=Page(
            offset=0,
            count=3,
            total=3,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    SPACED_NEWS,
    NewsList(
        items=[],
        page=Page(
            offset=0,
            count=0,
            total=0,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    CreatedNews(**NEWS_ENTRY.model_dump(), **NEWS_SENT),
    CreatedNews(**BARE_NEWS.model_dump(), **NO_NEWS_SENT),
    UpdatedNews(**NEWS_ENTRY.model_dump(), **NEWS_SENT),
    UpdatedNews(**BARE_NEWS.model_dump(), **NO_NEWS_SENT),
    CreatedNews(
        **SPACED_NEWS.model_dump(),
        project_link=SPACED_NEWS.project_link,
        author_link=SPACED_NEWS.author_link,
        created_at_text=SPACED_NEWS.created_at_text,
    ),
    UpdatedNews(
        **SPACED_NEWS.model_dump(),
        project_link=SPACED_NEWS.project_link,
        author_link=SPACED_NEWS.author_link,
        created_at_text=SPACED_NEWS.created_at_text,
    ),
    DeletedNews(id=7305),
    # versions
    VERSION,
    BARE_VERSION,
    VersionList(
        project_id=7400,
        items=[VERSION, BARE_VERSION, UNDISCLOSED_VERSION],
        page=Page(
            offset=0,
            count=3,
            total=3,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    VersionList(
        project_id=7405,
        items=[],
        page=Page(
            offset=0,
            count=0,
            total=0,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    CreatedVersion(**VERSION.model_dump()),
    CreatedVersion(**BARE_VERSION.model_dump()),
    # The sharing narrowed to none: OpenProject took the version from two
    # work packages of a subproject, one of whose subjects has a line break,
    # and one of a project the API key sees without its name.
    UpdatedVersion(
        **{**VERSION.model_dump(), "sharing": "none"},
        unlinked_work_packages=[
            UnlinkedWorkPackage(
                work_package=Ref(id=7407, name="Budget\nround 2"),
                project=Ref(id=7408, name="Platform budget"),
            ),
            UnlinkedWorkPackage(
                work_package=Ref(id=7409, name=None),
                project=Ref(id=None, name=None),
            ),
            # Names that could read as list syntax, which the list quotes
            # (list_value, #463).
            UnlinkedWorkPackage(
                work_package=Ref(id=7412, name="Plan **v2** (ID: 9)"),
                project=Ref(id=7413, name="`ops` budget"),
            ),
        ],
        unlinked_checked=True,
    ),
    UnlinkedWorkPackage(
        work_package=Ref(id=7410, name="Spend"),
        project=Ref(id=7411, name="Platform budget"),
    ),
    # Too many work packages to compare after a narrowing.
    UpdatedVersion(
        **BARE_VERSION.model_dump(),
        unlinked_work_packages=[],
        unlinked_checked=False,
    ),
    DeletedVersion(id=7406),
    # connection: a supported version; a newer one, with the System user's
    # key; one that can't be read; and a key OpenProject doesn't tell its
    # version
    Connection(
        instance_name="Example Works",
        openproject_version="18.0.501",
        supported=True,
        notices=[],
    ),
    Connection(
        instance_name="Example Works",
        openproject_version="19.7.501",
        supported=False,
        notices=[UNTESTED, SYSTEM_USER],
    ),
    Connection(
        instance_name="Example Works",
        openproject_version="nightly build 7501",
        supported=None,
        notices=[UNREADABLE],
    ),
    Connection(
        instance_name=None, openproject_version=None, supported=None, notices=[]
    ),
    CurrentUser(
        id=7501,
        name="Ada Lovelace",
        email="ada@example.test",
        login="ada",
        status="active",
        admin=True,
        notices=[],
    ),
    # The System user: an empty login, no email.
    CurrentUser(
        id=7502,
        name="System",
        email=None,
        login="",
        status="locked",
        admin=False,
        notices=[SYSTEM_USER],
    ),
    # attachments
    ATTACHMENT,
    BARE_ATTACHMENT,
    AttachmentList(
        work_package_id=7600,
        items=[ATTACHMENT, BARE_ATTACHMENT],
        page=Page(
            offset=0,
            count=2,
            total=2,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    AttachmentList(
        work_package_id=7606,
        items=[],
        page=Page(
            offset=0,
            count=0,
            total=0,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    UploadedAttachment(**ATTACHMENT.model_dump()),
    UploadedAttachment(**BARE_ATTACHMENT.model_dump()),
    UploadedAttachment(**WIKI_ATTACHMENT.model_dump()),
    WIKI_ATTACHMENT,
    WIKI_PAGE,
    # A page without attachments, in a project link without a title.
    WikiPage(
        id=7619, title="Kick-off", project=Ref(id=7620, name=None), attachments=[]
    ),
    # A download returned as text, whole and cut, one saved to a file, and
    # one returned as base64.
    DownloadedAttachment(
        id=7607,
        file_name="notes.txt",
        content_type="text/plain",
        size_bytes=7608,
        saved_to=None,
        text="Meeting notes of the steering group",
        truncated=False,
        content_base64=None,
    ),
    DownloadedAttachment(
        id=7609,
        file_name="checklist.md",
        content_type="text/markdown",
        size_bytes=7610,
        saved_to=None,
        text=CUT_TEXT,
        truncated=True,
        content_base64=None,
    ),
    DownloadedAttachment(
        id=7611,
        file_name="drawing.png",
        content_type="image/png",
        size_bytes=7612,
        saved_to="/srv/op-mcp/files/drawing.png",
        text=None,
        truncated=False,
        content_base64=None,
    ),
    DownloadedAttachment(
        id=7690,
        file_name="stamp.png",
        content_type="image/png",
        size_bytes=7691,
        saved_to=None,
        text=None,
        truncated=False,
        content_base64="iVBORw0KGgoAAAANSUhEUg==",
    ),
    DeletedAttachment(id=7613),
    # time entries: a list cut at the safety limit, with a notice, and a
    # whole list of one (an empty list totals 0 hours, which the parity check
    # can't find by value; tests/test_cov_time_entries.py has its text)
    TIME_ENTRY,
    BARE_TIME_ENTRY,
    HIDDEN_TIME_ENTRY,
    TimeEntryList(
        items=[TIME_ENTRY, BARE_TIME_ENTRY, HIDDEN_TIME_ENTRY],
        # As mapping.time_entry_list adds them: exactly, rounded once (a
        # running timer counts 0), so 221.58333333333334, not the float sum's
        # ...31. A text that adds the items' floats up itself then differs.
        total_hours=float(TIME_ENTRY_HOURS + Fraction(HIDDEN_TIME_ENTRY.hours)),
        page=Page(
            offset=0,
            count=3,
            total=7720,
            total_exact=True,
            next_offset=None,
            truncated=True,
        ),
        notices=[
            Notice(
                code="parity_sample",
                field="work_package_id",
                message="Notice 7714: only the entries of this work package are listed.",
            )
        ],
    ),
    TimeEntryList(
        items=[HIDDEN_TIME_ENTRY],
        total_hours=HIDDEN_TIME_ENTRY.hours,
        page=Page(
            offset=0,
            count=1,
            total=1,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    CreatedTimeEntry(**TIME_ENTRY.model_dump()),
    CreatedTimeEntry(**BARE_TIME_ENTRY.model_dump()),
    CreatedTimeEntry(**HIDDEN_TIME_ENTRY.model_dump()),
    UpdatedTimeEntry(**TIME_ENTRY.model_dump()),
    UpdatedTimeEntry(**BARE_TIME_ENTRY.model_dump()),
    UpdatedTimeEntry(**HIDDEN_TIME_ENTRY.model_dump()),
    DeletedTimeEntry(id=7715),
    TIME_ENTRY_ACTIVITY,
    # The activities of a work package's form, then of a project's, and none
    TimeEntryActivityList(
        work_package_id=7716,
        project_id=None,
        items=[TIME_ENTRY_ACTIVITY, OTHER_ACTIVITY],
        page=Page(
            offset=0,
            count=2,
            total=2,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    TimeEntryActivityList(
        work_package_id=None,
        project_id=7717,
        items=[OTHER_ACTIVITY],
        page=Page(
            offset=0,
            count=1,
            total=1,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    TimeEntryActivityList(
        work_package_id=None,
        project_id=7718,
        items=[],
        page=Page(
            offset=0,
            count=0,
            total=0,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    # users and roles
    USER,
    BARE_USER,
    LOCKED_USER,
    UserList(
        items=[_user_item(USER), _user_item(BARE_USER), LOCKED_USER],
        page=Page(
            offset=0,
            count=3,
            total=3,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    # A list cut at the safety limit.
    UserList(
        items=[LOCKED_USER],
        page=Page(
            offset=0,
            count=1,
            total=7804,
            total_exact=True,
            next_offset=None,
            truncated=True,
        ),
        notices=[],
    ),
    UserList(
        items=[],
        page=Page(
            offset=0,
            count=0,
            total=0,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    PROJECT_ROLE,
    *OTHER_ROLES,
    Role(id=7815, name="Reviewer", kind=None),
    RoleList(
        items=[PROJECT_ROLE, *OTHER_ROLES],
        page=Page(
            offset=0,
            count=4,
            total=4,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    # No project role the API key can see.
    RoleList(
        items=OTHER_ROLES,
        page=Page(
            offset=0,
            count=3,
            total=3,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    # The kinds couldn't be found out.
    RoleList(
        items=[
            Role(id=7816, name="Developer", kind=None),
            Role(id=7817, name="Anonymous", kind=None),
        ],
        page=Page(
            offset=0,
            count=2,
            total=2,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[KINDS_UNKNOWN],
    ),
    RoleList(
        items=[],
        page=Page(
            offset=0,
            count=0,
            total=0,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    # memberships
    MEMBERSHIP,
    GLOBAL_MEMBERSHIP,
    PLACEHOLDER_MEMBERSHIP,
    MembershipList(
        items=[
            _membership_item(MEMBERSHIP),
            _membership_item(GLOBAL_MEMBERSHIP),
            PLACEHOLDER_MEMBERSHIP,
        ],
        page=Page(
            offset=0,
            count=3,
            total=3,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    # A list cut at the safety limit.
    MembershipList(
        items=[PLACEHOLDER_MEMBERSHIP],
        page=Page(
            offset=0,
            count=1,
            total=7912,
            total_exact=True,
            next_offset=None,
            truncated=True,
        ),
        notices=[],
    ),
    MembershipList(
        items=[],
        page=Page(
            offset=0,
            count=0,
            total=0,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    CreatedMembership(**MEMBERSHIP.model_dump()),
    CreatedMembership(**GLOBAL_MEMBERSHIP.model_dump()),
    UpdatedMembership(**MEMBERSHIP.model_dump()),
    DeletedMembership(id=7913),
    # work packages: the items, a list in each of its modes (plain, overdue,
    # due soon), one whose scan stopped at the safety limit with its notices,
    # a page past the end and an empty list; a search (with a bare work
    # package among its hits), with and without a project, and one that found
    # nothing; a work package in full, bare, and a milestone; children, and a
    # work package without any
    WORK_PACKAGE_ITEM,
    OVERDUE_ITEM,
    WORK_PACKAGE.project,
    WORK_PACKAGE.parent,
    WorkPackageList(
        items=[
            WorkPackageListItem(**item.model_dump(), days_overdue=None, days_left=None)
            for item in (WORK_PACKAGE_ITEM, BARE_WORK_PACKAGE_ITEM, MILESTONE_ITEM)
        ],
        page=_work_package_page(3, 8640, next_offset=3),
        notices=[],
    ),
    WorkPackageList(
        items=[OVERDUE_ITEM, DUE_SOON_ITEM],
        page=_work_package_page(
            2, 8641, total_exact=False, next_offset=2, truncated=True
        ),
        notices=[
            UNSET_PROGRESS,
            scan_capped(
                scanned=2000,
                server_total=8642,
                total=8641,
                no_parent_only=True,
                percentage_range=True,
            ),
        ],
    ),
    WorkPackageList(
        items=[], page=_work_package_page(0, 8643, offset=8660), notices=[]
    ),
    WorkPackageList(items=[], page=_work_package_page(0, 0), notices=[]),
    WorkPackageSearchList(
        items=[WORK_PACKAGE_ITEM, BARE_WORK_PACKAGE_ITEM, MILESTONE_ITEM],
        page=_work_package_page(3, 3),
        notices=[],
        query="interferometer",
        project_id=8644,
        active_only=True,
    ),
    WorkPackageSearchList(
        items=[],
        page=_work_package_page(0, 0),
        notices=[],
        query="lenses",
        project_id=8645,
        active_only=False,
    ),
    WorkPackageSearchList(
        items=[],
        page=_work_package_page(0, 0),
        notices=[],
        query="mirror",
        project_id=None,
        active_only=True,
    ),
    WORK_PACKAGE,
    BARE_WORK_PACKAGE,
    MILESTONE,
    WorkPackageChildList(
        work_package_id=8646,
        items=[WORK_PACKAGE_ITEM, BARE_WORK_PACKAGE_ITEM],
        page=_work_package_page(2, 2),
        notices=[],
    ),
    WorkPackageChildList(
        work_package_id=8647, items=[], page=_work_package_page(0, 0), notices=[]
    ),
    # work-package reference lists, activities and allowed values (#277 area
    # 7): each list with its kinds of items, and empty; activities, and none;
    # an edit form with every kind of value, a create form, and an edit form
    # without proposed changes
    WORK_PACKAGE_TYPE,
    WorkPackageTypeList(
        items=[WORK_PACKAGE_TYPE, MILESTONE_TYPE],
        page=_work_package_page(2, 2),
        notices=[],
    ),
    WorkPackageTypeList(items=[], page=_work_package_page(0, 0), notices=[]),
    WORK_PACKAGE_CATEGORY,
    WorkPackageCategoryList(
        items=[WORK_PACKAGE_CATEGORY, BARE_CATEGORY, UNNAMED_ASSIGNEE_CATEGORY],
        page=_work_package_page(3, 3),
        notices=[],
    ),
    WorkPackageCategoryList(items=[], page=_work_package_page(0, 0), notices=[]),
    WORK_PACKAGE_STATUS,
    WorkPackageStatusList(
        items=[WORK_PACKAGE_STATUS, CLOSED_STATUS],
        page=_work_package_page(2, 2),
        notices=[],
    ),
    WorkPackageStatusList(items=[], page=_work_package_page(0, 0), notices=[]),
    WORK_PACKAGE_PRIORITY,
    WorkPackagePriorityList(
        items=[WORK_PACKAGE_PRIORITY, RETIRED_PRIORITY],
        page=_work_package_page(2, 2),
        notices=[],
    ),
    WorkPackagePriorityList(items=[], page=_work_package_page(0, 0), notices=[]),
    ACTIVITY,
    WorkPackageActivityList(
        work_package_id=8736,
        items=[
            ACTIVITY,
            INTERNAL_ACTIVITY,
            CHANGES_ACTIVITY,
            ANONYMOUS_ACTIVITY,
            HIDDEN_USER_ACTIVITY,
        ],
        page=_work_package_page(5, 5),
        notices=[],
    ),
    WorkPackageActivityList(
        work_package_id=8749,
        items=[ACTIVITY],
        page=_work_package_page(1, 1),
        notices=[],
    ),
    WorkPackageActivityList(
        work_package_id=8737, items=[], page=_work_package_page(0, 0), notices=[]
    ),
    STATUS_FIELD,
    EDIT_REPORT.validation_errors[0],
    EDIT_REPORT,
    NEW_REPORT,
    PLAIN_REPORT,
    # work-package writes (#277 area 8): a create with everything
    # OpenProject set on its own, and a milestone; an update with every kind
    # of change, and one that cleared fields; a delete with descendants,
    # relations, logged time and kept ones, and one cut at its listing limit,
    # each with a rescheduling report (moved, cut, none moved, the check
    # failed); comments; and the pieces
    CREATED_WORK_PACKAGE,
    CREATED_MILESTONE,
    UPDATED_WORK_PACKAGE,
    CLEARED_WORK_PACKAGE,
    HIDDEN_WRITTEN,
    TEMPLATED_WORK_PACKAGE,
    # a milestone's single date: set on its own on create (a child created
    # without dates), and changed on its own on update; dates found nowhere
    # else, so a dropped change line shows
    CreatedWorkPackage(
        **{
            **CREATED_MILESTONE.model_dump(),
            "id": 8201,
            "lock_version": 8202,
            "parent": ParentRef(id=8205, name="Coating run", display_id=None),
            "notices": [],
            "changes": [FieldChange(field="date", before=None, after=date(2027, 2, 3))],
        },
    ),
    UpdatedWorkPackage(
        **{
            **CREATED_MILESTONE.model_dump(),
            "id": 8203,
            "lock_version": 8204,
            "notices": [],
            "custom_fields_hidden": [],
            "custom_fields_removed": [],
            "changes": [
                FieldChange(
                    field="date", before=date(2027, 2, 4), after=date(2027, 2, 5)
                )
            ],
        },
    ),
    # removed by a type change: one named (a name a list quotes), one by its
    # key, a value on two lines (#568)
    UPDATED_WORK_PACKAGE.model_copy(
        update={
            "id": 8241,
            "lock_version": 8242,
            "custom_fields_hidden": [],
            "custom_fields_removed": [
                DroppedCustomField(
                    key="customField13",
                    name="Batch `id`",
                    value="B-8243",
                ),
                DroppedCustomField(
                    key="customField14", name=None, value="Second\nline 8244"
                ),
            ],
        }
    ),
    # the rescheduling report of each write: moved, none moved and failed
    UPDATED_WORK_PACKAGE.model_copy(
        update={"id": 8195, "lock_version": 8196, "rescheduled": WRITE_RESCHEDULED}
    ),
    CreatedWorkPackage(
        **{
            **CREATED_MILESTONE.model_dump(),
            "id": 8197,
            "lock_version": 8198,
            "rescheduled": WRITE_UNCHECKED,
        },
    ),
    CreatedWorkPackage(
        **{
            **CREATED_MILESTONE.model_dump(),
            "id": 8231,
            "lock_version": 8232,
            "rescheduled": WRITE_NONE_RESCHEDULED,
        },
    ),
    UpdatedWorkPackage(
        **{
            **CLEARED_WORK_PACKAGE.model_dump(),
            "id": 8199,
            "lock_version": 8176,
            "rescheduled": WRITE_UNCHECKED,
        },
    ),
    DeletedWorkPackage(id=8161, deleted=DELETION, rescheduled=WRITE_RESCHEDULED),
    DeletedWorkPackage(id=8192, deleted=DELETION_CUT, rescheduled=WRITE_UNCHECKED),
    DeletedWorkPackage(
        id=8193, deleted=DELETION_CUT, rescheduled=WRITE_NONE_RESCHEDULED
    ),
    DELETION,
    NOTHING_DELETED,
    UNLISTED_DELETION,
    DELETION.relations[0],
    DELETION.kept[0],
    CREATED_WORK_PACKAGE.changes[0],
    CREATED_WORK_PACKAGE.custom_fields_set[0],
    UPDATED_WORK_PACKAGE.custom_fields_hidden[0],
    COMMENT,
    PUBLIC_COMMENT,
    HIDDEN_USER_COMMENT,
    BARE_COMMENT,
    EDITED_COMMENT,
    EDITED_HIDDEN_USER_COMMENT,
    WRITE_MOVED,
    WRITE_RESCHEDULED,
    WRITE_RESCHEDULED_CUT,
    WRITE_NONE_RESCHEDULED,
    WRITE_UNCHECKED,
    Rescheduling(work_packages=[], checked=0, complete=True, error=None),
    WRITE_MOVED.changes[0],
    # budgets
    *BUDGET_ITEMS,
    BudgetList(
        items=BUDGET_ITEMS,
        page=Page(
            offset=0,
            count=3,
            total=8540,
            total_exact=True,
            next_offset=3,
            truncated=False,
        ),
        notices=[
            Notice(
                code="labor_costs_hidden",
                field="labor_costs",
                message="A note on the 8541 labor costs.",
            )
        ],
    ),
    BudgetList(
        items=[],
        page=Page(
            offset=0,
            count=0,
            total=0,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    # projects
    PROJECT,
    PROGRAM,
    TOP_LEVEL_PROJECT,
    HIDDEN_PARENT_PROJECT,
    SPACED_PROJECT,
    *PROJECT_ITEMS,
    *(
        ProjectList(
            items=PROJECT_ITEMS,
            page=Page(
                offset=0,
                count=6,
                total=6,
                total_exact=True,
                next_offset=None,
                truncated=False,
            ),
            notices=[],
            show_hierarchy=tree,
        )
        for tree in (False, True)
    ),
    # A list cut at the safety limit, flat and as a tree.
    *(
        ProjectList(
            items=PROJECT_ITEMS[1:3],
            page=Page(
                offset=0,
                count=2,
                total=8509,
                total_exact=True,
                next_offset=None,
                truncated=True,
            ),
            notices=[],
            show_hierarchy=tree,
        )
        for tree in (False, True)
    ),
    ProjectList(
        items=[],
        page=Page(
            offset=0,
            count=0,
            total=0,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
        show_hierarchy=False,
    ),
    *PROJECT_STORAGES,
    ProjectStorageList(
        items=PROJECT_STORAGES,
        page=Page(
            offset=0,
            count=4,
            total=4,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[
            Notice(
                code="storage_note", field=None, message="A note on the 8531 storages."
            )
        ],
    ),
    project_storage_list({"_embedded": {"elements": []}}),
    CreatedProject(**PROJECT.model_dump()),
    CreatedProject(**PROGRAM.model_dump()),
    CreatedProject(**TOP_LEVEL_PROJECT.model_dump()),
    CreatedProject(**SPACED_PROJECT.model_dump()),
    UpdatedProject(**PROJECT.model_dump()),
    UpdatedProject(**PROGRAM.model_dump()),
    UpdatedProject(**SPACED_PROJECT.model_dump()),
    # Archived with and without subprojects, one of whose names reads as list
    # syntax, and restored (#541).
    ArchivedProject(
        **(PROJECT.model_dump() | {"active": False}),
        archived_subprojects=[
            Ref(id=8541, name="Firmware board"),
            Ref(id=8542, name="Casing (ID: old)"),
        ],
        notices=[
            Notice(code="archive_note", field=None, message="A note on project 8543.")
        ],
    ),
    ArchivedProject(
        **(PROGRAM.model_dump() | {"active": False}),
        archived_subprojects=[],
        notices=[],
    ),
    UnarchivedProject(
        **PROJECT.model_dump(),
        still_archived_subprojects=[Ref(id=8544, name="Paint shop")],
        notices=[
            Notice(code="restore_note", field=None, message="A note on project 8545.")
        ],
    ),
    UnarchivedProject(
        **SPACED_PROJECT.model_dump(), still_archived_subprojects=[], notices=[]
    ),
    DeletedProject(id=8510),
    *COPY_PARTS,
    PROJECT_COPY,
    RUNNING_COPY,
    # A copy that kept the template's parent, none being asked for (#61).
    ProjectCopy(
        template_id=8618,
        finished=True,
        project=PROJECT,
        job_id="5d1c8619-0000-4000-8000-000000008619",
        job_status="success",
        job_message=None,
        parts=COPY_PARTS[:2],
        errors=[],
        notices=[
            Notice(
                code="parent_inherited",
                field="parent_id",
                message="OpenProject put the copy under project #8502, the "
                "template's parent (sample 8620).",
            )
        ],
    ),
    # Nothing copied, nothing left out: a form that offers no part.
    ProjectCopy(
        template_id=8613,
        finished=True,
        project=TOP_LEVEL_PROJECT,
        job_id="5d1c8614-0000-4000-8000-000000008614",
        job_status="success",
        job_message=None,
        parts=[],
        errors=[],
        notices=[],
    ),
    # sprints (#277 area 6)
    *SPRINT_ITEMS,
    SPRINT,
    Sprint(
        **PLANNED_SPRINT_ITEM.model_dump(),
        created_at=datetime(2026, 7, 1, 8, 0, 1, 2000, tzinfo=UTC),
        updated_at=datetime(2026, 7, 2, 8, 0, 3, 4000, tzinfo=UTC),
    ),
    Sprint(
        **HIDDEN_PROJECT_SPRINT_ITEM.model_dump(),
        created_at=datetime(2026, 6, 1, 7, 0, 5, 6000, tzinfo=UTC),
        updated_at=datetime(2026, 6, 2, 7, 0, 7, 8000, tzinfo=UTC),
    ),
    SprintList(
        items=SPRINT_ITEMS,
        page=_work_package_page(4, 8810, next_offset=4),
        notices=[],
        project_id=8811,
        status=None,
    ),
    # The status filter's scan, cut at the safety limit and by the server
    SprintList(
        items=[SPRINT_ITEM],
        page=_work_package_page(
            1, 8812, offset=2, total_exact=False, next_offset=3, truncated=True
        ),
        notices=[
            scan_notice(
                scanned=1000,
                reported=8813,
                wanted="active",
                total=8812,
                capped=True,
                narrow=True,
            )
        ],
        project_id=None,
        status="active",
    ),
    SprintList(
        items=[],
        page=_work_package_page(0, 8814, offset=8820, total_exact=False),
        notices=[
            scan_notice(
                scanned=8815,
                reported=8816,
                wanted="completed",
                total=8814,
                capped=False,
                narrow=False,
            )
        ],
        project_id=8817,
        status="completed",
    ),
    SprintList(
        items=[],
        page=_work_package_page(0, 0),
        notices=[],
        project_id=None,
        status=None,
    ),
    # The status filter where nothing else in the text names it, so the
    # check sees its echo (it finds a value anywhere in the text): an empty
    # list from a complete scan, which has no notice, and an item whose own
    # status differs from the filter. The second is no real answer (the scan
    # keeps only the sprints with the status asked for), but a listed sprint
    # always prints its own status, so only it shows the heading's echo.
    SprintList(
        items=[],
        page=_work_package_page(0, 0),
        notices=[],
        project_id=None,
        status="in_planning",
    ),
    SprintList(
        items=[STARTED_SPRINT_ITEM],
        page=_work_package_page(1, 1),
        notices=[],
        project_id=None,
        status="active",
    ),
    SprintWorkPackageList(
        sprint_id=8821,
        items=[WORK_PACKAGE_ITEM, BARE_WORK_PACKAGE_ITEM, MILESTONE_ITEM],
        page=_work_package_page(3, 8822, truncated=True),
        notices=[],
    ),
    SprintWorkPackageList(
        sprint_id=8823, items=[], page=_work_package_page(0, 0), notices=[]
    ),
    BacklogWorkPackageList(
        project_id=8824,
        items=[WORK_PACKAGE_ITEM, BARE_WORK_PACKAGE_ITEM, MILESTONE_ITEM],
        page=_work_package_page(3, 3),
        notices=[],
    ),
    BacklogWorkPackageList(
        project_id=8825, items=[], page=_work_package_page(0, 0), notices=[]
    ),
    # relations (#277 area 9): a relation in full, bare, and with a negative
    # lag and line breaks; a list of them, one cut at the safety limit, and
    # an empty one; each write with every rescheduling report: work packages
    # moved, with the check cut at its limit or not, nothing moved, the check
    # failed, and no check; "none depend on it" stands alone, its 0 not
    # distinctive enough for a tool's sample
    RELATION,
    BARE_RELATION,
    SPACED_RELATION,
    RelationList(
        work_package_id=8912,
        items=[RELATION, BARE_RELATION, SPACED_RELATION],
        page=page_of_list([RELATION, BARE_RELATION, SPACED_RELATION]),
        notices=[],
    ),
    RelationList(
        work_package_id=8912,
        items=[RELATION, BARE_RELATION],
        page=Page(
            offset=0,
            count=2,
            total=160,
            total_exact=True,
            next_offset=None,
            truncated=True,
        ),
        notices=[],
    ),
    RelationList(work_package_id=8915, items=[], page=page_of_list([]), notices=[]),
    MOVED,
    ScheduleChange(field="due_date", before=date(2027, 3, 5), after=None),
    RESCHEDULED,
    NONE_DEPEND,
    *(
        write
        for relation_id, rescheduled in (
            (8904, RESCHEDULED),
            (8905, RESCHEDULED_CUT),
            (8906, NONE_RESCHEDULED),
            (8907, NONE_RESCHEDULED_CUT),
            (8908, UNCHECKED),
            (8909, None),
        )
        for write in (
            _created(RELATION, rescheduled),
            _updated(SPACED_RELATION, rescheduled),
            DeletedRelation(id=relation_id, rescheduled=rescheduled),
        )
    ),
    _created(BARE_RELATION, None),
    _updated(BARE_RELATION, None),
    # relation candidates (#241): a candidate with a project-based ID, one
    # whose ID OpenProject shows as the number, one without displayId
    # (before 17.4) and with names that could read as list syntax; a page
    # with more after it and a query, the whole list without one, an empty
    # list, and an empty page past the end
    CANDIDATE,
    BARE_CANDIDATE,
    RelationCandidateList(
        work_package_id=8931,
        type="follows",
        query="Bench",
        items=[CANDIDATE, NUMBERED_CANDIDATE],
        page=Page(
            offset=20,
            count=2,
            total=8934,
            total_exact=True,
            next_offset=22,
            truncated=False,
        ),
        notices=[],
    ),
    RelationCandidateList(
        work_package_id=8935,
        type="relates",
        query=None,
        items=[CANDIDATE, NUMBERED_CANDIDATE, BARE_CANDIDATE],
        page=page_of_list([CANDIDATE, NUMBERED_CANDIDATE, BARE_CANDIDATE]),
        notices=[],
    ),
    RelationCandidateList(
        work_package_id=8936,
        type="blocked",
        query="Nothing like it",
        items=[],
        page=page_of_list([]),
        notices=[],
    ),
    RelationCandidateList(
        work_package_id=8937,
        type="partof",
        query=None,
        items=[],
        page=Page(
            offset=40,
            count=0,
            total=8938,
            total_exact=True,
            next_offset=None,
            truncated=False,
        ),
        notices=[],
    ),
    # a type's custom fields (#56), and none
    QUANTITY_FIELD,
    CUSTOM_FIELDS,
    CustomFieldList(
        project_id=8990,
        type=Ref(id=8991, name="Milestone"),
        field=None,
        value_contains=None,
        items=[],
        page=page_of_list([]),
        notices=[],
    ),
    # watchers (#53): the whole list with a notice, and an empty one; a page of
    # candidates with more after it, none, and a page past the end; the two
    # confirmations
    WATCHER,
    WatcherList(
        work_package_id=8963,
        items=[WATCHER, SPACED_WATCHER],
        page=page_of_list([WATCHER, SPACED_WATCHER]),
        notices=[
            Notice(code="sample", field="items", message="A sample watcher notice.")
        ],
    ),
    WatcherList(work_package_id=8964, items=[], page=page_of_list([]), notices=[]),
    AvailableWatcherList(
        work_package_id=8965,
        items=[WATCHER, SPACED_WATCHER],
        page=_work_package_page(2, 8966, offset=20, next_offset=22),
        notices=[],
    ),
    AvailableWatcherList(
        work_package_id=8967, items=[], page=page_of_list([]), notices=[]
    ),
    AvailableWatcherList(
        work_package_id=8968,
        items=[],
        page=_work_package_page(0, 8969, offset=40),
        notices=[],
    ),
    # linked files (#707): a page with more after it and a notice, none, and a
    # page past the end
    FILE_LINK,
    FileLinkList(
        work_package_id=9107,
        items=[FILE_LINK, BARE_FILE_LINK, FOLDER_LINK],
        page=_work_package_page(3, 9108, offset=20, next_offset=23),
        notices=[
            Notice(code="sample", field="access", message="A sample file notice.")
        ],
    ),
    FileLinkList(work_package_id=9109, items=[], page=page_of_list([]), notices=[]),
    FileLinkList(
        work_package_id=9110,
        items=[],
        page=_work_package_page(0, 9111, offset=40),
        notices=[],
    ),
    # saved queries (#54): a page of a list with a notice, and an empty list; a run with groups and sums, one cut in manual order, and one
    # that finds nothing
    *QUERY_FIELDS["filters"],
    SavedQuery(**QUERY_FIELDS),
    HIDDEN_QUERY,
    QUERY_SUMS,
    QueryGroup(value=Ref(id=8976, name="Mara Lindqvist"), count=8988, sums=QUERY_SUMS),
    SavedQueryList(
        project_id=None,
        items=[
            SavedQueryItem(**QUERY_FIELDS, kind="team_planner"),
            SavedQueryItem(**BARE_QUERY_FIELDS, kind="gantt"),
            HIDDEN_QUERY,
        ],
        page=_work_package_page(3, 8986, offset=20, next_offset=23),
        notices=[
            Notice(code="sample", field="items", message="A sample query notice.")
        ],
    ),
    SavedQueryList(project_id=8987, items=[], page=page_of_list([]), notices=[]),
    QueryRun(
        query=SavedQuery(**QUERY_FIELDS),
        groups=[
            QueryGroup(
                value=Ref(id=8976, name="Mara Lindqvist"), count=8988, sums=QUERY_SUMS
            ),
            QueryGroup(
                value=[Ref(id=8977, name="1.0"), Ref(id=8978, name="2.0\nbeta")],
                count=8979,
                sums=None,
            ),
            QueryGroup(value=True, count=8980, sums=None),
            QueryGroup(value=None, count=8989, sums=NO_QUERY_SUMS),
            QueryGroup(value="Ada\n**Lovelace**", count=8990, sums=None),
        ],
        sums=QUERY_SUMS,
        items=[WORK_PACKAGE_ITEM, BARE_WORK_PACKAGE_ITEM, MILESTONE_ITEM],
        page=_work_package_page(3, 8991, offset=20, next_offset=23, truncated=True),
        notices=[
            Notice(code="manual_order_cut", field="items", message="A sample cut.")
        ],
    ),
    QueryRun(
        query=SavedQuery(**BARE_QUERY_FIELDS),
        groups=[],
        sums=None,
        items=[],
        page=_work_package_page(0, 0),
        notices=[],
    ),
    AddedWatcher(work_package_id=8970, user=Ref(id=8971, name="Mara Lindqvist")),
    RemovedWatcher(work_package_id=8972, user_id=8973),
    # meetings (#661): a page of upcoming ones with a notice, none, a page past
    # the end; and the details above
    MEETING_SUMMARY,
    MEETING.agenda,
    MEETING.agenda.sections[0],
    MEETING.agenda.sections[0].items[0],
    MEETING.agenda.sections[0].items[0].outcomes[0],
    MeetingList(
        timing="upcoming",
        items=[MEETING_SUMMARY, BARE_MEETING_SUMMARY],
        page=_work_package_page(2, 9030, offset=20, next_offset=22),
        notices=[Notice(code="sample", field=None, message="A sample list notice.")],
    ),
    MeetingList(timing="past", items=[], page=page_of_list([]), notices=[]),
    MeetingList(
        timing="all",
        items=[],
        page=_work_package_page(0, 9031, offset=40),
        notices=[],
    ),
    MEETING,
    MEETING_WITHOUT_AGENDA,
    MEETING_WITHOUT_OUTCOMES,
    # what the tools that write meetings answer: with notifications on and
    # someone taken off, and off; a meeting with its agenda and files, and a
    # date of a series on a version without outcomes; sections, items, outcomes
    WrittenMeeting(**WRITTEN_MEETING),
    CreatedMeeting(**WRITTEN_MEETING),
    CreatedMeeting(
        **{**BARE_MEETING_SUMMARY.model_dump(), "state": "draft"},
        participants=[],
        notify=False,
        notices=[],
    ),
    UpdatedMeeting(
        **WRITTEN_MEETING,
        removed_participants=[
            Ref(id=9103, name="Pat\n**Poe**"),
            Ref(id=None, name=None),
        ],
    ),
    UpdatedMeeting(
        **{**WRITTEN_MEETING, "notify": False, "notices": []},
        removed_participants=[],
    ),
    DeletedMeeting(
        id=9110,
        title="Kick-off `B`",
        starts_at=datetime(2027, 3, 4, 13, 30, 0, tzinfo=UTC),
        project=Ref(id=9111, name="Pump redesign"),
        series=None,
        agenda_items=[
            Ref(id=9112, name="Budget\n(ID: 5)"),
            Ref(id=9113, name=None),
        ],
        outcomes=106,
        files=107,
        notified=True,
    ),
    DeletedMeeting(
        id=9114,
        title="Weekly",
        starts_at=None,
        project=Ref(id=9115, name="Pump redesign"),
        series=Ref(id=9116, name="Weekly\n(series)"),
        agenda_items=[],
        outcomes=None,
        files=108,
        notified=False,
    ),
    AddedMeetingSection(
        id=9120, title="Status `now`", meeting=Ref(id=9121, name="Kick-off")
    ),
    DeletedMeetingSection(
        id=9122,
        title="Status `now`",
        meeting=Ref(id=9123, name="Kick-off"),
        items=list(AGENDA_ITEMS),
    ),
    DeletedMeetingSection(
        id=9124, title=None, meeting=Ref(id=9125, name=None), items=[]
    ),
    PlacedAgendaItem(**PLACED_ITEM),
    AddedMeetingAgendaItem(**PLACED_ITEM),
    UpdatedMeetingAgendaItem(
        **PLACED_ITEM, previous_notes="Old:\n\n- one\n- two\n\n    code"
    ),
    UpdatedMeetingAgendaItem(**PLACED_BARE_ITEM, previous_notes=None),
    DeletedMeetingAgendaItem(**PLACED_ITEM),
    DeletedMeetingAgendaItem(**PLACED_BARE_ITEM),
    AddedMeetingOutcome(
        id=9130,
        kind="decision",
        notes="Buy two pumps:\none now, one in May",
        work_package=None,
        agenda_item=Ref(id=9131, name="Budget\n**2027**"),
    ),
    AddedMeetingOutcome(
        id=9132,
        kind="work_package",
        notes=None,
        work_package=Ref(id=9133, name="Order the pumps"),
        agenda_item=Ref(id=9134, name=None),
    ),
    # notifications (#55): a page with a notice and more after it, none, a page
    # past the end; some marked, one of them not; all of them
    MENTION,
    DATE_ALERT,
    NotificationList(
        show="all",
        items=[MENTION, ALERT, REMOVED_DATE_ALERT],
        page=_work_package_page(3, 8989, offset=20, next_offset=23),
        notices=[
            Notice(
                code="sample", field="items", message="A sample notification notice."
            )
        ],
    ),
    NotificationList(show="unread", items=[], page=page_of_list([]), notices=[]),
    NotificationList(
        show="read", items=[], page=_work_package_page(0, 8990, offset=40), notices=[]
    ),
    MarkedNotifications(
        read=True,
        notification_ids=[8991, 8992],
        unread_count=8993,
        notices=[
            Notice(
                code="not_marked",
                field="notification_ids",
                message="Not read now: #8994.",
            )
        ],
    ),
    MarkedNotifications(
        read=False, notification_ids=None, unread_count=8995, notices=[]
    ),
]


def result_models() -> list[type[ResultModel]]:
    """Every result model defined in openproject_mcp/results/."""
    folder = Path(results.__file__).parent
    for module in pkgutil.iter_modules([str(folder)]):
        importlib.import_module(f"{results.__name__}.{module.name}")
    found: set[type[ResultModel]] = set()
    pending = [ResultModel]
    while pending:
        for model in pending.pop().__subclasses__():
            pending.append(model)
            if model.__module__.startswith(results.__name__ + "."):
                found.add(model)
    return sorted(found, key=lambda m: (m.__module__, m.__name__))


def hidden_fields() -> dict[str, FieldInfo]:
    """Every hidden field (``Field(exclude=True)``) of the result models, by
    where it is declared: "news.NewsItem.project_link" (ADR 0004). A field a
    model inherits counts once, at the model that declares it."""
    found = {}
    for model in result_models():
        for name, field in model.model_fields.items():
            if not field.exclude:
                continue
            owner = next(
                cls for cls in model.__mro__ if name in inspect.get_annotations(cls)
            )
            area = owner.__module__.removeprefix(results.__name__ + ".")
            found[f"{area}.{owner.__qualname__}.{name}"] = owner.model_fields[name]
    return found
