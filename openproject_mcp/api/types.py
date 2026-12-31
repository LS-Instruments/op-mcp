"""Typed shapes of the main OpenProject API v3 resources (issue #44).

These are TypedDicts: annotations only, the client still returns the parsed
JSON as plain dicts. They let mypy check the keys the code reads. Every field
is optional (total=False), because OpenProject leaves out what an API key may
not see, what a module doesn't provide, or what isn't set; read with .get().

``_links`` stays an open mapping: its keys depend on the version, the enabled
modules and the API key's permissions (a work package has about 50), and some
values are lists of links. ``Link`` describes one link.
"""

from typing import Any, Literal, TypedDict

Links = dict[str, Any]

# The path prefix of the endpoints scoped to one project: "/workspaces" on
# OpenProject 17+, where it replaces the deprecated "/projects" one (#270);
# compat.project_scope picks it.
ProjectScope = Literal["projects", "workspaces"]


class Link(TypedDict, total=False):
    """A HAL link. ``href`` is null for an unset link (e.g. no assignee)."""

    href: str | None
    title: str
    method: str
    templated: bool


class Formattable(TypedDict, total=False):
    """Formatted text (descriptions, comments, activity details)."""

    format: str
    raw: str
    html: str


class Named(TypedDict, total=False):
    """An embedded resource seen by its name: status, type, priority, user, ..."""

    _type: str
    id: int
    name: str
    isClosed: bool
    isDefault: bool
    isMilestone: bool
    identifier: str
    _links: Links


class CollectionEmbedded[T](TypedDict, total=False):
    elements: list[T]


class Collection[T](TypedDict, total=False):
    """A paged collection. normalize_collection() guarantees _embedded.elements."""

    _type: str
    total: int
    count: int
    pageSize: int
    offset: int
    _embedded: CollectionEmbedded[T]
    _links: Links


class WorkPackageEmbedded(TypedDict, total=False):
    status: Named
    type: Named
    priority: Named
    project: Named
    author: Named
    assignee: Named
    responsible: Named
    version: Named
    parent: dict[str, Any]


class WorkPackage(TypedDict, total=False):
    _type: str
    id: int
    displayId: str
    lockVersion: int
    subject: str
    description: Formattable
    startDate: str | None
    dueDate: str | None
    date: str | None
    duration: str | None
    estimatedTime: str | None
    remainingTime: str | None
    percentageDone: int | None
    scheduleManually: bool
    createdAt: str
    updatedAt: str
    closedOn: str | None
    closedAt: str | None
    _embedded: WorkPackageEmbedded
    _links: Links


class WorkPackageType(TypedDict, total=False):
    """A work package type (GET /types, /projects/{id}/types)."""

    _type: str
    id: int
    name: str
    position: int
    isDefault: bool
    isMilestone: bool
    _links: Links


class Status(TypedDict, total=False):
    """A work package status (GET /statuses)."""

    _type: str
    id: int
    name: str
    position: int
    isDefault: bool
    isClosed: bool
    _links: Links


class Priority(TypedDict, total=False):
    """A work package priority (GET /priorities)."""

    _type: str
    id: int
    name: str
    position: int
    isDefault: bool
    isActive: bool
    _links: Links


class Category(TypedDict, total=False):
    """A project's work package category (GET /projects/{id}/categories,
    /categories/{id}). ``_links.defaultAssignee`` is there only when one is
    set (15-18)."""

    _type: str
    id: int
    name: str
    _links: Links


class ProjectStorage(TypedDict, total=False):
    """A file storage a project uses (GET /project_storages; 15-18).
    ``_links.projectFolder`` is there only when a folder is set; its href
    ends in the folder's ID in the storage (/api/v3/storages/3/files/4711)."""

    _type: str
    id: int
    projectFolderMode: str
    createdAt: str
    updatedAt: str
    _links: Links


class OriginData(TypedDict, total=False):
    """What OpenProject last knew of a linked file (``FileLink.originData``).
    Everything but ``id``, the file's ID in the storage, may be null."""

    id: str
    name: str | None
    mimeType: str | None
    createdAt: str | None
    lastModifiedAt: str | None
    createdByName: str | None
    lastModifiedByName: str | None


class FileLink(TypedDict, total=False):
    """A file of a file storage linked to a work package (GET
    /work_packages/{id}/file_links; 15-18). ``_links.status`` is a URN that
    says whether the API key's user may open it."""

    _type: str
    id: int
    originData: OriginData
    createdAt: str
    updatedAt: str
    _links: Links


class Storage(TypedDict, total=False):
    """A file storage (GET /storages/{id}; 15-18). ``_links.type`` is a URN
    for its kind, ``_links.authorizationState`` one for how the sign-in of the
    API key's user stands."""

    _type: str
    id: int
    name: str
    configured: bool
    createdAt: str
    updatedAt: str
    _links: Links


class Budget(TypedDict, total=False):
    """A project's budget (GET /projects/{id}/budgets, /budgets/{id}). The
    API gives its ID and subject only, not the planned amounts (15-18)."""

    _type: str
    id: int
    subject: str
    _links: Links


class CostSums(TypedDict, total=False):
    """What a list of work packages has cost (``totalSums`` of a list asked
    for with showSums=true): amounts as text, in the instance's currency and
    the API key's number format ("150.00 €")."""

    laborCosts: str | None
    materialCosts: str | None
    overallCosts: str | None


class SummedWorkPackages(Collection[dict[str, Any]], total=False):
    """A list of work packages with its sums (showSums=true)."""

    totalSums: CostSums


class WorkSums(TypedDict, total=False):
    """The sums of a saved query's results or of one of their groups, sent
    when the query shows sums. Also the costs, which count what the API key
    may not see as zero (``CostSums``), and the summed custom fields."""

    estimatedTime: str | None
    remainingTime: str | None
    storyPoints: int | None


class QueryGroup(TypedDict, total=False):
    """A group of a saved query's results. ``value`` is null for the work
    packages without one."""

    value: Any
    count: int
    sums: WorkSums
    _links: Links


class QueryResults(TypedDict, total=False):
    """The work packages a saved query finds: one page of them, but the
    groups and the sums of all."""

    total: int
    count: int
    pageSize: int
    offset: int
    _embedded: CollectionEmbedded[WorkPackage]
    groups: list[QueryGroup]
    totalSums: WorkSums


class QueryEmbedded(TypedDict, total=False):
    results: QueryResults


class QueryFilter(TypedDict, total=False):
    """A filter of a saved query. Plain values are in ``values``, linked ones
    (users, versions, ...) in ``_links.values``."""

    _type: str
    name: str
    values: list[Any]
    _links: Links


class Query(TypedDict, total=False):
    """A saved query (GET /queries, /queries/{id}). ``hidden`` is true for one
    without a view, such as a board's column. Only a single one embeds its
    results."""

    _type: str
    id: int
    name: str
    filters: list[QueryFilter]
    public: bool
    hidden: bool
    _embedded: QueryEmbedded
    _links: Links


class View(TypedDict, total=False):
    """How OpenProject shows a saved query (GET /views): the kind is in
    ``_type`` ("Views::Gantt"), the query in ``_links.query``."""

    _type: str
    id: int
    name: str
    _links: Links


class Activity(TypedDict, total=False):
    """An entry of a work package's activity history (GET
    /work_packages/{id}/activities). ``details`` are formattable on 15-18;
    ``internal`` is sent from 16 on."""

    _type: str
    id: int
    comment: Formattable
    details: list[Any]
    internal: bool
    createdAt: str
    updatedAt: str
    version: int
    _links: Links


class Project(TypedDict, total=False):
    _type: str
    id: int
    identifier: str
    name: str
    active: bool
    public: bool
    description: Formattable
    statusExplanation: Formattable
    createdAt: str
    updatedAt: str
    _links: Links


class JobStatus(TypedDict, total=False):
    """A background job's status (``/api/v3/job_statuses/<uuid>``), such as
    a project copy's (#571): ``status`` is in_queue, in_process, success,
    failure or cancelled; ``message`` is null while it runs. A finished copy
    links its new project in ``payload._links.project``, and on OpenProject
    18 may list what it couldn't copy in ``payload.errors``. A failed copy
    can end with "success" and no project link."""

    _type: str
    jobId: str
    status: str
    message: str | None
    payload: dict[str, Any]
    _links: Links


class User(TypedDict, total=False):
    _type: str
    id: int
    login: str
    name: str
    firstName: str
    lastName: str
    email: str
    admin: bool
    status: str
    language: str
    createdAt: str
    updatedAt: str
    _links: Links


class TimeEntryWorkPackage(TypedDict, total=False):
    """The work package a time entry write's answer embeds: 15 embeds it as
    the API represents a work package, 16-18 as the database row (snake_case
    columns, ``description`` a plain string or null). Only these two keys are
    common to both."""

    id: int
    subject: str


class TimeEntryEmbedded(TypedDict, total=False):
    activity: Named
    user: Named
    workPackage: TimeEntryWorkPackage
    project: Named


class TimeEntry(TypedDict, total=False):
    _type: str
    id: int
    hours: str | None
    """ISO-8601 duration, e.g. "PT1H30M" (see ``mapping.hours_of``); null while
    the entry's timer is running (``ongoing``)."""
    spentOn: str
    comment: Formattable
    ongoing: bool
    createdAt: str
    updatedAt: str
    _embedded: TimeEntryEmbedded
    _links: Links


class VersionEmbedded(TypedDict, total=False):
    definingProject: Named


class Version(TypedDict, total=False):
    _type: str
    id: int
    name: str
    description: Formattable
    startDate: str | None
    endDate: str | None
    status: str
    sharing: str
    createdAt: str
    updatedAt: str
    _embedded: VersionEmbedded
    _links: Links


# "from" is a keyword, so this one uses the functional syntax.
RelationEmbedded = TypedDict(
    "RelationEmbedded", {"from": WorkPackage, "to": WorkPackage}, total=False
)


class Relation(TypedDict, total=False):
    _type: str
    id: int
    name: str
    type: str
    reverseType: str
    description: str | None
    lag: int | None
    _embedded: RelationEmbedded
    _links: Links


class MembershipEmbedded(TypedDict, total=False):
    project: Named
    principal: Named
    roles: list[Named]


class Membership(TypedDict, total=False):
    _type: str
    id: int
    createdAt: str
    updatedAt: str
    _embedded: MembershipEmbedded
    _links: Links


class News(TypedDict, total=False):
    """A news entry. ``summary`` and ``description.raw`` are "" when not set."""

    _type: str
    id: int
    title: str
    summary: str
    description: Formattable
    createdAt: str
    updatedAt: str
    _links: Links


class Attachment(TypedDict, total=False):
    """An attachment's metadata. ``description.raw`` is "" when not set."""

    _type: str
    id: int
    fileName: str
    fileSize: int
    contentType: str
    description: Formattable
    status: str
    createdAt: str
    _links: Links


class WikiPageEmbedded(TypedDict, total=False):
    project: Project
    attachments: Collection[Attachment]


class WikiPage(TypedDict, total=False):
    """A wiki page (``GET /wiki_pages/{id}``, OpenProject 15-18): its title,
    its project and every attachment, embedded. The API sends no text and no
    slug, and can't list a wiki's pages."""

    _type: str
    id: int
    title: str
    _embedded: WikiPageEmbedded
    _links: Links


class MeetingEmbedded(TypedDict, total=False):
    attachments: Collection[Attachment]


class Meeting(TypedDict, total=False):
    """A meeting (``GET /meetings/{id}``). ``duration`` is a number of hours
    before OpenProject 17.4 and an ISO 8601 duration from then on. ``state``,
    ``template`` and the participants, recurringMeeting, agendaItems and
    sections links came with 17.4 too. A list embeds nothing."""

    _type: str
    id: int
    title: str
    location: str | None
    lockVersion: int
    startTime: str | None
    endTime: str | None
    duration: str | float | None
    state: str
    template: bool
    notify: bool
    createdAt: str
    updatedAt: str
    _embedded: MeetingEmbedded
    _links: Links


class MeetingSection(TypedDict, total=False):
    """A section of a meeting's agenda (17.4+). ``title`` is "" for an
    untitled one; ``backlog`` is sent from 17.6 on."""

    _type: str
    id: int
    title: str | None
    position: int
    backlog: bool
    _links: Links


class MeetingOutcome(TypedDict, total=False):
    """An outcome of an agenda item (17.6+). ``kind`` is information, decision
    or work_package; ``notes.raw`` is "" when it has none."""

    _type: str
    id: int
    kind: str
    notes: Formattable
    _links: Links


class MeetingAgendaItemEmbedded(TypedDict, total=False):
    section: MeetingSection
    outcomes: list[MeetingOutcome]


class MeetingAgendaItem(TypedDict, total=False):
    """An item of a meeting's agenda (17.4+). ``title`` is left out for an
    item that is a work package, ``durationInMinutes`` when it isn't set. The
    outcomes are linked and embedded from 17.6 on."""

    _type: str
    id: int
    title: str | None
    notes: Formattable
    position: int
    durationInMinutes: int | None
    itemType: str
    lockVersion: int
    _embedded: MeetingAgendaItemEmbedded
    _links: Links


class AttachmentContent(TypedDict):
    """A downloaded attachment (``AttachmentsGateway.download_attachment``):
    its bytes, and the file name and content type of its metadata."""

    content: bytes
    file_name: str
    content_type: str


class TimeEntryActivity(TypedDict, total=False):
    """An activity the time entry form allows (its schema's
    ``activity._embedded.allowedValues``)."""

    _type: str
    id: int
    name: str
    position: int
    default: bool
    _links: Links


class Sprint(TypedDict, total=False):
    """A sprint (OpenProject 17.3+, the Backlogs module). Its status is a link
    to a URN (``urn:openproject-org:api:v3:sprints:status:<value>``), its
    project the ``definingWorkspace`` link; both dates are sent, null when
    unset."""

    _type: str
    id: int
    name: str
    startDate: str | None
    finishDate: str | None
    createdAt: str
    updatedAt: str
    _links: Links


class NotificationDetail(TypedDict, total=False):
    """What a date alert is about (15-18): the work package's date by its API
    name (startDate, dueDate, or date for a milestone) and its value now."""

    _type: str
    property: str
    value: str | None
    _links: Links


class NotificationEmbedded(TypedDict, total=False):
    details: list[NotificationDetail]


class Notification(TypedDict, total=False):
    """An in-app notification of the API key's user (15-18). Its links are the
    work package (``resource``), the ``project``, who caused it (``actor``)
    and the ``activity``; a date alert and a reminder have neither of the last
    two."""

    _type: str
    id: int
    readIAN: bool
    reason: str
    createdAt: str
    updatedAt: str
    _embedded: NotificationEmbedded
    _links: Links
