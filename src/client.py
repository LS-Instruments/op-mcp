"""OpenProject API v3 client.

The implementation is split by area under src/api/ (issue #35): transport.py
is the HTTP core, every other module a gateway with that area's methods.
OpenProjectClient combines them, so ``client.get_projects(...)`` etc. work as
before; import from here.
"""

from src.api.attachments import AttachmentsGateway
from src.api.errors import (
    AuthError,
    Conflict,
    ErrorDetail,
    FeatureUnavailable,
    NotFound,
    OpenProjectAPIError,
    OpenProjectError,
    ServerError,
    TransportError,
    ValidationError,
)
from src.api.memberships import MembershipsGateway
from src.api.news import NewsGateway
from src.api.projects import ProjectsGateway
from src.api.reference import ReferenceDataGateway
from src.api.relations import RelationsGateway
from src.api.sprints import SprintsGateway
from src.api.time_entries import TimeEntriesGateway
from src.api.transport import (
    ATTACHMENT_TIMEOUT,
    DEFAULT_TIMEOUT,
    Transport,
    normalize_collection,
)
from src.api.users import UsersGateway
from src.api.versions import VersionsGateway
from src.api.work_packages import WorkPackagesGateway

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
    SprintsGateway,
    ReferenceDataGateway,
):
    """Client for the OpenProject API v3 with optional proxy support"""
