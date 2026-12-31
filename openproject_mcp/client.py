"""OpenProject API v3 client.

The implementation is split by area under openproject_mcp/api/ (issue #35): transport.py
is the HTTP core, every other module a gateway with that area's methods.
OpenProjectClient combines them, so ``client.get_projects(...)`` etc. work as
before; import from here.
"""

from openproject_mcp.api.attachments import AttachmentsGateway
from openproject_mcp.api.budgets import BudgetsGateway
from openproject_mcp.api.errors import (
    AuthError,
    Conflict,
    ErrorDetail,
    FeatureUnavailable,
    NotFound,
    OpenProjectAPIError,
    OpenProjectError,
    ServerError,
    TransportError,
    UnreadableAnswer,
    ValidationError,
)
from openproject_mcp.api.file_links import FileLinksGateway
from openproject_mcp.api.meetings import MeetingsGateway
from openproject_mcp.api.memberships import MembershipsGateway
from openproject_mcp.api.news import NewsGateway
from openproject_mcp.api.notifications import NotificationsGateway
from openproject_mcp.api.projects import ProjectsGateway
from openproject_mcp.api.queries import QueriesGateway
from openproject_mcp.api.reference import ReferenceDataGateway
from openproject_mcp.api.relations import RelationsGateway
from openproject_mcp.api.sprints import SprintsGateway
from openproject_mcp.api.time_entries import TimeEntriesGateway
from openproject_mcp.api.transport import (
    ATTACHMENT_TIMEOUT,
    DEFAULT_TIMEOUT,
    Transport,
    normalize_collection,
)
from openproject_mcp.api.users import UsersGateway
from openproject_mcp.api.versions import VersionsGateway
from openproject_mcp.api.watchers import WatchersGateway
from openproject_mcp.api.work_packages import WorkPackagesGateway

__all__ = [
    "ATTACHMENT_TIMEOUT",
    "AuthError",
    "Conflict",
    "DEFAULT_TIMEOUT",
    "ErrorDetail",
    "FeatureUnavailable",
    "NotFound",
    "OpenProjectAPIError",
    "OpenProjectError",
    "ServerError",
    "TransportError",
    "UnreadableAnswer",
    "ValidationError",
    "OpenProjectClient",
    "Transport",
    "normalize_collection",
]


class OpenProjectClient(
    ProjectsGateway,
    WorkPackagesGateway,
    RelationsGateway,
    TimeEntriesGateway,
    UsersGateway,
    MembershipsGateway,
    VersionsGateway,
    NewsGateway,
    AttachmentsGateway,
    BudgetsGateway,
    SprintsGateway,
    WatchersGateway,
    FileLinksGateway,
    MeetingsGateway,
    QueriesGateway,
    NotificationsGateway,
    ReferenceDataGateway,
):
    """Client for the OpenProject API v3 with optional proxy support"""
