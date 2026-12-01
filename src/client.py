"""
OpenProject API Client

A comprehensive async client for OpenProject API v3 with proxy support.
"""

import json
import logging
from typing import Any, Awaitable, Callable, Dict, List, Optional, Union
import asyncio

import aiohttp
from urllib.parse import quote, urlparse
import base64
import ssl
from dataclasses import dataclass

from multidict import CIMultiDict

from src.version import __version__  # single source: pyproject.toml

# Configure logging
logger = logging.getLogger(__name__)


DEFAULT_TIMEOUT = 30  # seconds per API request
ATTACHMENT_TIMEOUT = 120  # seconds for attachment downloads/uploads


@dataclass
class _HTTPResponse:
    """A fully read HTTP response (status, headers, body)."""

    status: int
    headers: CIMultiDict
    body: bytes

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


class OpenProjectAPIError(Exception):
    """An error response from the OpenProject API. ``status`` is the HTTP status."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status



class OpenProjectClient:
    """Client for the OpenProject API v3 with optional proxy support"""

    def __init__(self, base_url: str, api_key: str, proxy: Optional[str] = None):
        """
        Initialize the OpenProject client.

        Args:
            base_url: The base URL of the OpenProject instance
            api_key: API key for authentication
            proxy: Optional HTTP proxy URL
        """
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.proxy = proxy

        # Setup headers with Basic Auth
        self.headers = {
            "Authorization": f"Basic {self._encode_api_key()}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": f"OpenProject-MCP/{__version__}",
        }

        # One pooled HTTP session per client (and event loop), created on first
        # use; see _get_session. It has no default headers on purpose: auth is
        # passed per request, so the attachment redirect to external storage
        # goes out without credentials.
        self._session: Optional[aiohttp.ClientSession] = None
        self._session_loop: Optional[asyncio.AbstractEventLoop] = None

        logger.info(f"OpenProject Client initialized for: {self.base_url}")
        if self.proxy:
            logger.info(f"Using proxy: {self.proxy}")

    def _encode_api_key(self) -> str:
        """Encode API key for Basic Auth"""
        credentials = f"apikey:{self.api_key}"
        return base64.b64encode(credentials.encode()).decode()

    async def _request(
        self, method: str, endpoint: str, data: Optional[Dict] = None
    ) -> Dict:
        """
        Execute an API request.

        Args:
            method: HTTP method (GET, POST, etc.)
            endpoint: API endpoint path
            data: Optional request body data

        Returns:
            Dict: Response data from the API

        Raises:
            Exception: If the request fails
        """
        url = f"{self.base_url}/api/v3{endpoint}"

        logger.debug(f"API Request: {method} {url}")
        if data:
            logger.debug(f"Request body: {json.dumps(data, indent=2)}")

        response = await self._send(method, url, headers=self.headers, json=data)
        logger.debug(f"Response status: {response.status}")
        return self._parse_json_response(response)

    def _parse_json_response(self, response: "_HTTPResponse") -> Dict:
        """JSON body of a response, or OpenProjectAPIError for status >= 400."""
        text = response.text
        try:
            response_json = json.loads(text) if text else {}
        except json.JSONDecodeError:
            logger.error(f"Invalid JSON response: {text[:200]}...")
            response_json = {}
        if response.status >= 400:
            raise OpenProjectAPIError(
                response.status, self._format_error_message(response.status, text)
            )
        return response_json

    async def _get_session(self) -> aiohttp.ClientSession:
        """The client's pooled HTTP session, created on first use.

        Requests reuse its connections (no new TCP/TLS handshake per call). A
        session belongs to the event loop it was created in, so a client used
        from a different loop (e.g. in separate test runs) gets a new one.
        """
        loop = asyncio.get_running_loop()
        if (
            self._session is None
            or self._session.closed
            or self._session_loop is not loop
        ):
            self._session = aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(ssl=ssl.create_default_context()),
                timeout=aiohttp.ClientTimeout(total=DEFAULT_TIMEOUT),
            )
            self._session_loop = loop
        return self._session

    async def aclose(self) -> None:
        """Close the pooled HTTP session (the client stays usable: a new one is
        created on the next request)."""
        session, self._session = self._session, None
        if session is not None and not session.closed:
            try:
                same_loop = self._session_loop is asyncio.get_running_loop()
            except RuntimeError:
                same_loop = False
            if same_loop:
                await session.close()
        self._session_loop = None

    async def __aenter__(self) -> "OpenProjectClient":
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self.aclose()

    async def _send(
        self,
        method: str,
        url: str,
        *,
        headers: Optional[Dict[str, str]] = None,
        allow_redirects: bool = True,
        timeout: Optional[float] = None,
        **body: Any,
    ) -> "_HTTPResponse":
        """The single HTTP path: every request of the client goes through here.

        Args:
            method: HTTP method
            url: Absolute URL
            headers: Request headers (None sends none, e.g. to external storage)
            allow_redirects: Whether aiohttp follows redirects
            timeout: Seconds for this request (default DEFAULT_TIMEOUT)
            **body: ``json=...`` or ``data=...`` passed to aiohttp

        Returns:
            The fully read response (status, headers, body)

        Raises:
            Exception: on network errors ("Network error accessing <url>: ...")
        """
        session = await self._get_session()
        params: Dict[str, Any] = {
            "method": method,
            "url": url,
            "allow_redirects": allow_redirects,
            **body,
        }
        if headers is not None:
            params["headers"] = headers
        if self.proxy:
            params["proxy"] = self.proxy
        if timeout is not None:
            params["timeout"] = aiohttp.ClientTimeout(total=timeout)
        try:
            async with session.request(**params) as response:
                return _HTTPResponse(
                    response.status, CIMultiDict(response.headers), await response.read()
                )
        except aiohttp.ClientError as e:
            logger.error(f"Network error: {str(e)}")
            raise Exception(f"Network error accessing {url}: {str(e)}")

    @staticmethod
    def _describe_api_error(error: Dict) -> str:
        """One line for an OpenProject error object: message, identifier, attribute."""
        message = error.get("message") or "Unknown error"
        identifier = str(error.get("errorIdentifier") or "").rsplit(":", 1)[-1]
        details = (error.get("_embedded") or {}).get("details") or {}
        extras = []
        if identifier:
            extras.append(identifier)
        if details.get("attribute"):
            extras.append(f"attribute: {details['attribute']}")
        return f"{message} [{', '.join(extras)}]" if extras else message

    def _format_error_message(self, status: int, response_text: str) -> str:
        """Format error message based on HTTP status code.

        OpenProject returns errors as JSON (``message``, ``errorIdentifier``,
        ``_embedded.details.attribute``; validation failures with several
        problems use ``MultipleErrors`` with ``_embedded.errors``). Those are
        turned into readable lines that keep the server's messages verbatim
        together with the error identifier and attribute, so callers can still
        match on them (e.g. ``PropertyIsReadOnly`` / ``percentageDone``).
        Non-JSON bodies are passed through as-is.
        """
        try:
            error = json.loads(response_text) if response_text else None
        except (json.JSONDecodeError, TypeError):
            error = None

        if isinstance(error, dict) and (
            error.get("_type") == "Error" or "errorIdentifier" in error
        ):
            sub_errors = (error.get("_embedded") or {}).get("errors") or []
            if sub_errors:
                base_msg = f"API Error {status}: {error.get('message', '')}".rstrip()
                for sub in sub_errors:
                    if isinstance(sub, dict):
                        base_msg += f"\n  - {self._describe_api_error(sub)}"
            else:
                base_msg = f"API Error {status}: {self._describe_api_error(error)}"
        else:
            base_msg = f"API Error {status}: {response_text}"

        error_hints = {
            401: "Authentication failed. Please check your API key.",
            403: "Access denied. The user lacks required permissions.",
            404: "Resource not found. Please verify the URL and resource exists.",
            407: "Proxy authentication required.",
            409: "Conflict: the resource was changed by someone else in the "
            "meantime (stale lockVersion). Re-read it and retry.",
            422: "Validation failed: OpenProject rejected one or more values "
            "(see the messages above).",
            500: "Internal server error. Please try again later.",
            502: "Bad gateway. The server or proxy is not responding correctly.",
            503: "Service unavailable. The server might be under maintenance.",
        }

        if status in error_hints:
            base_msg += f"\n\n{error_hints[status]}"

        return base_msg

    async def get_api_spec(self) -> Dict:
        """
        The server's OpenAPI description (``/api/v3/spec.json``).

        Lists every endpoint this OpenProject offers; used for capability
        detection (src/compat.py), since ``coreVersion`` is admin-only.
        """
        return await self._request("GET", "/spec.json")

    async def test_connection(self) -> Dict:
        """Test the API connection and authentication"""
        logger.info("Testing API connection...")
        return await self._request("GET", "")

    async def _patch_with_lock(
        self,
        endpoint: str,
        read_current: Callable[[], Awaitable[Dict]],
        payload: Dict,
        current: Optional[Dict] = None,
        retries: int = 1,
    ) -> Dict:
        """
        PATCH a resource with OpenProject's optimistic locking.

        Reads the current resource and sends its ``lockVersion`` along with the
        changes, but only if the resource has one (on OpenProject 17 only work
        packages do). A failed read raises; it is never papered over with a
        guessed lock version. On 409 Conflict (someone changed the resource
        since it was read) the resource is re-read and the PATCH retried, at
        most ``retries`` times. The retry only re-sends the fields being
        changed, so unrelated fields edited by the other party are kept.

        Args:
            endpoint: Resource path, e.g. ``/work_packages/42``
            read_current: Coroutine factory returning the current resource
            payload: Fields to change (without lockVersion)
            current: The resource as already read by the caller, if any
            retries: Retries after a 409 conflict

        Returns:
            Dict: The updated resource
        """
        attempt = 0
        while True:
            if current is None:
                current = await read_current()
            body = dict(payload)
            if "lockVersion" in current:
                body["lockVersion"] = current["lockVersion"]
            try:
                return await self._request("PATCH", endpoint, body)
            except OpenProjectAPIError as exc:
                if exc.status != 409 or attempt >= retries:
                    raise
                attempt += 1
                logger.info("409 conflict on %s; re-reading and retrying", endpoint)
                current = None

    async def get_projects(
        self,
        filters: Optional[str] = None,
        offset: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> Dict:
        """
        Retrieve one page of projects.

        Note that this returns a single page (OpenProject's default page size is
        20). Use get_all_projects() when the complete list is needed.

        Args:
            filters: Optional JSON-encoded filter string
            offset: Optional page number (OpenProject's ``offset`` is 1-based
                and counts pages, not items)
            page_size: Optional number of projects per page

        Returns:
            Dict: API response containing projects (``total`` is the size of
            the whole collection, not of this page)
        """
        endpoint = "/projects"
        query_params = []
        if filters:
            query_params.append(f"filters={quote(filters)}")
        if offset is not None:
            query_params.append(f"offset={offset}")
        if page_size is not None:
            query_params.append(f"pageSize={page_size}")
        if query_params:
            endpoint += "?" + "&".join(query_params)

        result = await self._request("GET", endpoint)

        # Ensure proper response structure
        if "_embedded" not in result:
            result["_embedded"] = {"elements": []}
        elif "elements" not in result.get("_embedded", {}):
            result["_embedded"]["elements"] = []

        return result

    async def _get_all_pages(
        self, endpoint: str, max_items: int = 1000, page_size: int = 100
    ) -> Dict:
        """
        GET every page of a collection endpoint and merge the elements.

        OpenProject collections are paginated (20 per page by default) and the
        ``offset`` query parameter is a 1-based page number.

        Args:
            endpoint: Collection path, optionally with a query string
            max_items: Safety cap on the number of elements fetched
            page_size: Elements requested per page

        Returns:
            Dict shaped like a collection response: ``_embedded.elements`` holds
            the fetched elements, ``total`` the size of the whole collection as
            reported by the API, and ``count`` the number fetched. ``count`` is
            lower than ``total`` only when ``max_items`` was reached.
        """
        separator = "&" if "?" in endpoint else "?"
        elements: List[Dict] = []
        seen_ids = set()
        total: Optional[int] = None
        page = 1

        while True:
            result = await self._request(
                "GET", f"{endpoint}{separator}offset={page}&pageSize={page_size}"
            )
            batch = (result.get("_embedded") or {}).get("elements") or []
            if total is None:
                total = result.get("total", len(batch))

            new = [e for e in batch if e.get("id") is None or e.get("id") not in seen_ids]
            seen_ids.update(e.get("id") for e in new if e.get("id") is not None)
            elements.extend(new)

            # Stop on an empty page, a page with nothing new (the server ignored
            # the offset), or once the collection or the safety cap is reached.
            if not new or len(elements) >= min(total, max_items):
                break
            page += 1

        elements = elements[:max_items]
        return {
            "_embedded": {"elements": elements},
            "total": max(total or 0, len(elements)),
            "count": len(elements),
        }

    async def get_all_projects(
        self,
        filters: Optional[str] = None,
        max_items: int = 1000,
        page_size: int = 100,
    ) -> Dict:
        """
        Retrieve every project matching the filters, following pagination.

        Args:
            filters: Optional JSON-encoded filter string
            max_items: Safety cap on the number of projects fetched
            page_size: Projects requested per page

        Returns:
            Collection dict with ``total`` and ``count`` (see _get_all_pages)
        """
        endpoint = "/projects"
        if filters:
            endpoint += f"?filters={quote(filters)}"
        return await self._get_all_pages(endpoint, max_items, page_size)

    async def get_work_packages(
        self,
        project_id: Optional[int] = None,
        filters: Optional[str] = None,
        offset: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> Dict:
        """
        Retrieve work packages.

        Args:
            project_id: Optional project ID to filter by
            filters: Optional JSON-encoded filter string
            offset: Optional starting index for pagination
            page_size: Optional number of results per page

        Returns:
            Dict: API response containing work packages
        """
        if project_id:
            endpoint = f"/projects/{project_id}/work_packages"
        else:
            endpoint = "/work_packages"

        # Build query parameters
        query_params = []
        if filters:
            encoded_filters = quote(filters)
            query_params.append(f"filters={encoded_filters}")
        if offset is not None:
            query_params.append(f"offset={offset}")
        if page_size is not None:
            query_params.append(f"pageSize={page_size}")

        if query_params:
            endpoint += "?" + "&".join(query_params)

        result = await self._request("GET", endpoint)

        # Ensure proper response structure
        if "_embedded" not in result:
            result["_embedded"] = {"elements": []}
        elif "elements" not in result.get("_embedded", {}):
            result["_embedded"]["elements"] = []

        return result

    async def create_work_package(self, data: Dict) -> Dict:
        """
        Create a new work package.

        Args:
            data: Work package data including project, subject, type, etc.

        Returns:
            Dict: Created work package data
        """
        # Prepare initial payload for form
        form_payload = {"_links": {}}

        # Set required links
        if "project" in data:
            form_payload["_links"]["project"] = {
                "href": f"/api/v3/projects/{data['project']}"
            }
        if "type" in data:
            form_payload["_links"]["type"] = {"href": f"/api/v3/types/{data['type']}"}

        # Set subject if provided
        if "subject" in data:
            form_payload["subject"] = data["subject"]

        # Get form with initial payload
        form = await self._request("POST", "/work_packages/form", form_payload)

        # Use form payload and add additional fields
        payload = form.get("payload", form_payload)
        payload["lockVersion"] = form.get("lockVersion", 0)

        # Add optional fields
        if "description" in data:
            payload["description"] = {"raw": data["description"]}
        if "priority_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["priority"] = {
                "href": f"/api/v3/priorities/{data['priority_id']}"
            }
        if "assignee_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["assignee"] = {
                "href": f"/api/v3/users/{data['assignee_id']}"
            }
        if "version_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["version"] = {
                "href": f"/api/v3/versions/{data['version_id']}"
            }

        # Add date fields (ISO 8601 format: YYYY-MM-DD)
        if "startDate" in data:
            payload["startDate"] = data["startDate"]
        if "dueDate" in data:
            payload["dueDate"] = data["dueDate"]
        if "date" in data:
            payload["date"] = data["date"]

        # Custom fields (customField1, customField2, ...): list/user/version-type
        # values arrive as {"href": ...} and go under _links; text/number/date
        # values are set directly on the payload.
        for key, value in data.items():
            if key.startswith("customField"):
                if isinstance(value, dict) and "href" in value:
                    if "_links" not in payload:
                        payload["_links"] = {}
                    payload["_links"][key] = value
                else:
                    payload[key] = value

        # Create work package
        return await self._request("POST", "/work_packages", payload)

    async def get_types(self, project_id: Optional[int] = None) -> Dict:
        """
        Retrieve available work package types.

        Args:
            project_id: Optional project ID to filter types by

        Returns:
            Dict: API response containing types
        """
        if project_id:
            endpoint = f"/projects/{project_id}/types"
        else:
            endpoint = "/types"

        result = await self._request("GET", endpoint)

        # Ensure proper response structure
        if "_embedded" not in result:
            result["_embedded"] = {"elements": []}
        elif "elements" not in result.get("_embedded", {}):
            result["_embedded"]["elements"] = []

        return result

    async def get_users(
        self, filters: Optional[str] = None, max_items: int = 1000
    ) -> Dict:
        """
        Retrieve users.

        Args:
            filters: Optional JSON-encoded filter string

        Returns:
            Dict: API response containing users
        """
        endpoint = "/users"
        if filters:
            encoded_filters = quote(filters)
            endpoint += f"?filters={encoded_filters}"

        return await self._get_all_pages(endpoint, max_items)

    async def get_user(self, user_id: int) -> Dict:
        """
        Retrieve a specific user by ID.

        Args:
            user_id: The user ID

        Returns:
            Dict: User data
        """
        return await self._request("GET", f"/users/{user_id}")

    async def get_memberships(
        self,
        project_id: Optional[int] = None,
        user_id: Optional[int] = None,
        max_items: int = 1000,
    ) -> Dict:
        """
        Retrieve memberships.

        Args:
            project_id: Optional project ID to filter memberships by project
            user_id: Optional user ID to filter memberships by user

        Returns:
            Dict: API response containing memberships
        """
        endpoint = "/memberships"

        # Use filters instead of path-based filtering for better compatibility
        filters = []
        if project_id:
            filters.append({"project": {"operator": "=", "values": [str(project_id)]}})
        if user_id:
            # OpenProject calls the member a "principal" (user or group); there
            # is no "user" filter on memberships (400 InvalidQuery).
            filters.append({"principal": {"operator": "=", "values": [str(user_id)]}})

        if filters:
            filter_string = quote(json.dumps(filters))
            endpoint += f"?filters={filter_string}"

        return await self._get_all_pages(endpoint, max_items)

    async def get_statuses(self) -> Dict:
        """
        Retrieve available work package statuses.

        Returns:
            Dict: API response containing statuses
        """
        result = await self._request("GET", "/statuses")

        # Ensure proper response structure
        if "_embedded" not in result:
            result["_embedded"] = {"elements": []}
        elif "elements" not in result.get("_embedded", {}):
            result["_embedded"]["elements"] = []

        return result

    async def get_priorities(self) -> Dict:
        """
        Retrieve available work package priorities.

        Returns:
            Dict: API response containing priorities
        """
        result = await self._request("GET", "/priorities")

        # Ensure proper response structure
        if "_embedded" not in result:
            result["_embedded"] = {"elements": []}
        elif "elements" not in result.get("_embedded", {}):
            result["_embedded"]["elements"] = []

        return result

    async def get_work_package(self, work_package_id: int) -> Dict:
        """
        Retrieve a specific work package by ID.

        Args:
            work_package_id: The work package ID

        Returns:
            Dict: Work package data
        """
        return await self._request("GET", f"/work_packages/{work_package_id}")

    @staticmethod
    def _build_wp_payload(data: Dict) -> Dict:
        """
        Translate tool-level work package fields into an API v3 request body.

        Shared by update_work_package and the form endpoints, so a form preview
        sends exactly what an update would. The caller adds ``lockVersion``.

        Args:
            data: Fields keyed as the tools use them (subject, type_id,
                status_id, project_id, startDate, customFieldN, ...)

        Returns:
            Dict: Request body (plain attributes plus ``_links``)
        """
        payload: Dict[str, Any] = {}
        links: Dict[str, Any] = {}

        link_fields = {
            "type_id": ("type", "types"),
            "status_id": ("status", "statuses"),
            "priority_id": ("priority", "priorities"),
            "assignee_id": ("assignee", "users"),
            "version_id": ("version", "versions"),
            # Setting the project moves the work package to another project.
            "project_id": ("project", "projects"),
        }
        for key, (link, collection) in link_fields.items():
            if key in data:
                links[link] = {"href": f"/api/v3/{collection}/{data[key]}"}

        if "subject" in data:
            payload["subject"] = data["subject"]
        if "description" in data:
            payload["description"] = {"raw": data["description"]}
        if "percentage_done" in data:
            payload["percentageDone"] = data["percentage_done"]
        if "schedule_manually" in data:
            payload["scheduleManually"] = data["schedule_manually"]
        if "parent_id" in data:
            if data["parent_id"] is None:
                links["parent"] = {"href": None}  # remove parent
            else:
                links["parent"] = {
                    "href": f"/api/v3/work_packages/{data['parent_id']}"
                }

        # Date fields (ISO 8601 format: YYYY-MM-DD)
        for key in ("startDate", "dueDate", "date"):
            if key in data:
                payload[key] = data[key]

        # Custom fields (customField1, customField2, ...): list/user/version-type
        # values arrive as {"href": ...} and go under _links; text/number/date
        # values are set directly on the payload.
        for key, value in data.items():
            if key.startswith("customField"):
                if isinstance(value, dict) and "href" in value:
                    links[key] = value
                else:
                    payload[key] = value

        if links:
            payload["_links"] = links
        return payload

    async def update_work_package(
        self,
        work_package_id: int,
        data: Dict,
        current: Optional[Dict] = None,
    ) -> Dict:
        """
        Update an existing work package.

        Args:
            work_package_id: The work package ID
            data: Update data including fields to modify
            current: The work package as just fetched, if the caller already
                has it; used for the first attempt instead of reading again
                (a 409 conflict still re-reads)

        Returns:
            Dict: Updated work package data
        """
        return await self._patch_with_lock(
            f"/work_packages/{work_package_id}",
            lambda: self.get_work_package(work_package_id),
            self._build_wp_payload(data),
            current=current,
        )

    async def get_work_package_form(
        self,
        work_package_id: int,
        changes: Optional[Dict] = None,
        current: Optional[Dict] = None,
    ) -> Dict:
        """
        Fetch the edit form of a work package, optionally with proposed changes.

        The form is a dry run: nothing is saved. Its ``_embedded.payload`` shows
        the values OpenProject would end up with, ``_embedded.schema`` the
        allowed values for each field in that state, and
        ``_embedded.validationErrors`` what an update would be rejected for.

        Args:
            work_package_id: The work package ID
            changes: Proposed changes, keyed as for update_work_package
            current: The work package as just fetched, if the caller has it

        Returns:
            Dict: Form resource
        """
        if current is None:
            current = await self.get_work_package(work_package_id)
        payload = self._build_wp_payload(changes or {})
        if "lockVersion" in current:
            payload["lockVersion"] = current["lockVersion"]
        return await self._request(
            "POST", f"/work_packages/{work_package_id}/form", payload
        )

    async def get_create_form(
        self, project_id: Union[int, str], changes: Optional[Dict] = None
    ) -> Dict:
        """
        Fetch the create form for a new work package in a project.

        Args:
            project_id: Project ID or identifier
            changes: Proposed initial values, keyed as for update_work_package

        Returns:
            Dict: Form resource (see get_work_package_form)
        """
        return await self._request(
            "POST",
            f"/projects/{quote(str(project_id), safe='')}/work_packages/form",
            self._build_wp_payload(changes or {}),
        )

    async def get_by_href(self, href: str) -> Dict:
        """
        GET a resource by the href found in an API response's ``_links``.

        Args:
            href: Link such as ``/api/v3/projects/5/available_assignees``

        Returns:
            Dict: API response
        """
        parsed = urlparse(href)
        path, query = parsed.path, parsed.query
        marker = "/api/v3"
        if marker in path:
            path = path.split(marker, 1)[1]
        if not path.startswith("/"):
            raise ValueError(f"Unexpected API link: {href}")
        return await self._request("GET", path + (f"?{query}" if query else ""))

    async def delete_work_package(self, work_package_id: int) -> bool:
        """
        Delete a work package.

        Args:
            work_package_id: The work package ID

        Returns:
            bool: True if successful
        """
        await self._request("DELETE", f"/work_packages/{work_package_id}")
        return True

    async def add_work_package_comment(
        self, work_package_id: int, comment: str, internal: bool = False
    ) -> Dict:
        """
        Add a comment/activity to a work package.

        Args:
            work_package_id: The work package ID
            comment: Comment text (supports markdown)
            internal: Whether the comment is internal (visible only to team members)

        Returns:
            Dict: API response containing the created activity
        """
        payload = {
            "comment": {
                "format": "markdown",
                "raw": comment
            }
        }

        if internal:
            payload["internal"] = internal

        return await self._request(
            "POST", f"/work_packages/{work_package_id}/activities", payload
        )

    async def get_work_package_activities(self, work_package_id: int) -> Dict:
        """
        Retrieve activities (comments, changes) for a work package.

        Args:
            work_package_id: The work package ID

        Returns:
            Dict: API response containing activities
        """
        result = await self._request(
            "GET", f"/work_packages/{work_package_id}/activities"
        )

        # Ensure proper response structure
        if "_embedded" not in result:
            result["_embedded"] = {"elements": []}
        elif "elements" not in result.get("_embedded", {}):
            result["_embedded"]["elements"] = []

        return result

    async def get_time_entries(
        self, filters: Optional[str] = None, max_items: int = 1000
    ) -> Dict:
        """
        Retrieve time entries.

        Args:
            filters: Optional JSON-encoded filter string

        Returns:
            Dict: API response containing time entries
        """
        endpoint = "/time_entries"
        if filters:
            encoded_filters = quote(filters)
            endpoint += f"?filters={encoded_filters}"

        return await self._get_all_pages(endpoint, max_items)

    async def create_time_entry(self, data: Dict) -> Dict:
        """
        Create a new time entry.

        Args:
            data: Time entry data including work package, hours, etc.

        Returns:
            Dict: Created time entry data
        """
        # Prepare payload
        payload = {}

        # Set required fields
        if "work_package_id" in data:
            payload["_links"] = {
                "workPackage": {
                    "href": f"/api/v3/work_packages/{data['work_package_id']}"
                }
            }
        if "hours" in data:
            payload["hours"] = f"PT{data['hours']}H"
        if "spent_on" in data:
            payload["spentOn"] = data["spent_on"]
        if "comment" in data:
            payload["comment"] = {"raw": data["comment"]}
        if "activity_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["activity"] = {
                "href": f"/api/v3/time_entries/activities/{data['activity_id']}"
            }
        if "user_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["user"] = {
                "href": f"/api/v3/users/{data['user_id']}"
            }

        return await self._request("POST", "/time_entries", payload)

    async def update_time_entry(self, time_entry_id: int, data: Dict) -> Dict:
        """
        Update an existing time entry.

        Args:
            time_entry_id: The time entry ID
            data: Update data including fields to modify

        Returns:
            Dict: Updated time entry data
        """
        payload: Dict[str, Any] = {}

        # Add fields to update
        if "hours" in data:
            payload["hours"] = f"PT{data['hours']}H"
        if "spent_on" in data:
            payload["spentOn"] = data["spent_on"]
        if "comment" in data:
            payload["comment"] = {"raw": data["comment"]}
        if "activity_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["activity"] = {
                "href": f"/api/v3/time_entries/activities/{data['activity_id']}"
            }

        return await self._patch_with_lock(
            f"/time_entries/{time_entry_id}",
            lambda: self._request("GET", f"/time_entries/{time_entry_id}"),
            payload,
        )

    async def delete_time_entry(self, time_entry_id: int) -> bool:
        """
        Delete a time entry.

        Args:
            time_entry_id: The time entry ID

        Returns:
            bool: True if successful
        """
        await self._request("DELETE", f"/time_entries/{time_entry_id}")
        return True

    async def get_time_entry_activities(
        self,
        work_package_id: Optional[int] = None,
        project_id: Optional[int] = None,
    ) -> List[Dict]:
        """
        Time entry activities allowed in a context, from the time entry form.

        OpenProject has no activities collection endpoint (``GET
        /time_entries/activities`` is 404 on 14-17); activities are
        project-scoped and listed as the form's allowed values. The form is a
        dry run: nothing is created.

        Args:
            work_package_id: Work package the time would be logged on
            project_id: Project the time would be logged in (if no work package)

        Returns:
            List of activity dicts (``id``, ``name``, ``default`` ...); empty if
            the server lists none for this context
        """
        links: Dict[str, Any] = {}
        if work_package_id:
            links["workPackage"] = {"href": f"/api/v3/work_packages/{work_package_id}"}
        elif project_id:
            links["project"] = {"href": f"/api/v3/projects/{project_id}"}
        form = await self._request(
            "POST", "/time_entries/form", {"_links": links} if links else {}
        )
        activity = (form.get("_embedded") or {}).get("schema", {}).get("activity", {})
        return list((activity.get("_embedded") or {}).get("allowedValues") or [])

    async def get_versions(self, project_id: Optional[int] = None) -> Dict:
        """
        Retrieve project versions.

        Args:
            project_id: Optional project ID to filter versions by project

        Returns:
            Dict: API response containing versions
        """
        if project_id:
            endpoint = f"/projects/{project_id}/versions"
        else:
            endpoint = "/versions"

        result = await self._request("GET", endpoint)

        # Ensure proper response structure
        if "_embedded" not in result:
            result["_embedded"] = {"elements": []}
        elif "elements" not in result.get("_embedded", {}):
            result["_embedded"]["elements"] = []

        return result

    async def create_version(self, project_id: int, data: Dict) -> Dict:
        """
        Create a new project version.

        Args:
            project_id: The project ID
            data: Version data including name, description, etc.

        Returns:
            Dict: Created version data
        """
        # Prepare payload
        payload = {
            "_links": {"definingProject": {"href": f"/api/v3/projects/{project_id}"}}
        }

        # Set required fields
        if "name" in data:
            payload["name"] = data["name"]
        if "description" in data:
            payload["description"] = {"raw": data["description"]}
        if "start_date" in data:
            payload["startDate"] = data["start_date"]
        if "end_date" in data:
            payload["endDate"] = data["end_date"]
        if "status" in data:
            payload["status"] = data["status"]

        return await self._request("POST", "/versions", payload)

    async def check_permissions(self) -> Dict:
        """
        Check user permissions and capabilities.

        Returns:
            Dict: User information including permissions
        """
        try:
            # Get current user info which includes permissions
            return await self._request("GET", "/users/me")
        except Exception as e:
            logger.error(f"Failed to check permissions: {e}")
            return {}

    async def create_project(self, data: Dict) -> Dict:
        """
        Create a new project.

        Args:
            data: Project data including name, identifier, description, etc.

        Returns:
            Dict: Created project data
        """
        # Prepare payload
        payload = {}

        # Set required fields
        if "name" in data:
            payload["name"] = data["name"]
        if "identifier" in data:
            payload["identifier"] = data["identifier"]
        if "description" in data:
            payload["description"] = {"raw": data["description"]}
        if "public" in data:
            payload["public"] = data["public"]
        if "status" in data:
            payload["status"] = data["status"]
        if "parent_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["parent"] = {
                "href": f"/api/v3/projects/{data['parent_id']}"
            }

        return await self._request("POST", "/projects", payload)

    async def update_project(self, project_id: int, data: Dict) -> Dict:
        """
        Update an existing project.

        Args:
            project_id: The project ID
            data: Update data including fields to modify

        Returns:
            Dict: Updated project data
        """
        payload: Dict[str, Any] = {}

        # Add fields to update
        if "name" in data:
            payload["name"] = data["name"]
        if "identifier" in data:
            payload["identifier"] = data["identifier"]
        if "description" in data:
            payload["description"] = {"raw": data["description"]}
        if "public" in data:
            payload["public"] = data["public"]
        if "status" in data:
            payload["status"] = data["status"]
        if "parent_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["parent"] = {
                "href": f"/api/v3/projects/{data['parent_id']}"
            }

        return await self._patch_with_lock(
            f"/projects/{project_id}", lambda: self.get_project(project_id), payload
        )

    async def delete_project(self, project_id: int) -> bool:
        """
        Delete a project.

        Args:
            project_id: The project ID

        Returns:
            bool: True if successful
        """
        await self._request("DELETE", f"/projects/{project_id}")
        return True

    async def get_project(self, project_id: Union[int, str]) -> Dict:
        """
        Retrieve a specific project by numeric ID or identifier.

        Args:
            project_id: The project ID, or the project identifier string

        Returns:
            Dict: Project data
        """
        return await self._request(
            "GET", f"/projects/{quote(str(project_id), safe='')}"
        )

    async def get_subprojects(self, parent_id: int) -> Dict:
        """
        Retrieve direct subprojects of a parent project.

        Args:
            parent_id: The parent project ID

        Returns:
            Dict: API response containing direct child projects
        """
        # Use parent_id filter for direct children only
        filters = json.dumps([{
            "parent_id": {"operator": "=", "values": [str(parent_id)]}
        }])
        return await self.get_all_projects(filters)

    async def validate_parent_project(self, parent_id: int, child_id: Optional[int] = None) -> bool:
        """
        Validate if a project can be a parent.
        Uses the available_parent_projects endpoint.

        Args:
            parent_id: The parent project ID to validate
            child_id: Optional child project ID (for existing projects)

        Returns:
            bool: True if valid parent
        """
        endpoint = "/projects/available_parent_projects"
        if child_id:
            endpoint += f"?of={child_id}"

        result = await self._request("GET", endpoint)
        candidates = result.get("_embedded", {}).get("elements", [])

        return any(p.get("id") == parent_id for p in candidates)

    async def get_roles(self) -> Dict:
        """
        Retrieve available roles.

        Returns:
            Dict: API response containing roles
        """
        result = await self._request("GET", "/roles")

        # Ensure proper response structure
        if "_embedded" not in result:
            result["_embedded"] = {"elements": []}
        elif "elements" not in result.get("_embedded", {}):
            result["_embedded"]["elements"] = []

        return result

    async def get_role(self, role_id: int) -> Dict:
        """
        Retrieve a specific role by ID.

        Args:
            role_id: The role ID

        Returns:
            Dict: Role data
        """
        return await self._request("GET", f"/roles/{role_id}")

    async def create_membership(self, data: Dict) -> Dict:
        """
        Create a new membership.

        Args:
            data: Membership data including project, user/group, and roles

        Returns:
            Dict: Created membership data
        """
        # Prepare payload
        payload = {"_links": {}}

        # Set required fields
        if "project_id" in data:
            payload["_links"]["project"] = {
                "href": f"/api/v3/projects/{data['project_id']}"
            }
        if "user_id" in data:
            payload["_links"]["principal"] = {
                "href": f"/api/v3/users/{data['user_id']}"
            }
        elif "group_id" in data:
            payload["_links"]["principal"] = {
                "href": f"/api/v3/groups/{data['group_id']}"
            }
        if "role_ids" in data:
            payload["_links"]["roles"] = [
                {"href": f"/api/v3/roles/{role_id}"} for role_id in data["role_ids"]
            ]
        elif "role_id" in data:
            payload["_links"]["roles"] = [{"href": f"/api/v3/roles/{data['role_id']}"}]
        if "notification_message" in data:
            payload["notificationMessage"] = {"raw": data["notification_message"]}

        return await self._request("POST", "/memberships", payload)

    async def update_membership(self, membership_id: int, data: Dict) -> Dict:
        """
        Update an existing membership.

        Args:
            membership_id: The membership ID
            data: Update data including fields to modify

        Returns:
            Dict: Updated membership data
        """
        payload: Dict[str, Any] = {}

        # Add fields to update
        if "role_ids" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["roles"] = [
                {"href": f"/api/v3/roles/{role_id}"} for role_id in data["role_ids"]
            ]
        elif "role_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["roles"] = [{"href": f"/api/v3/roles/{data['role_id']}"}]
        if "notification_message" in data:
            payload["notificationMessage"] = {"raw": data["notification_message"]}

        return await self._patch_with_lock(
            f"/memberships/{membership_id}",
            lambda: self.get_membership(membership_id),
            payload,
        )

    async def delete_membership(self, membership_id: int) -> bool:
        """
        Delete a membership.

        Args:
            membership_id: The membership ID

        Returns:
            bool: True if successful
        """
        await self._request("DELETE", f"/memberships/{membership_id}")
        return True

    async def get_membership(self, membership_id: int) -> Dict:
        """
        Retrieve a specific membership by ID.

        Args:
            membership_id: The membership ID

        Returns:
            Dict: Membership data
        """
        return await self._request("GET", f"/memberships/{membership_id}")

    async def set_work_package_parent(
        self, work_package_id: int, parent_id: int
    ) -> Dict:
        """
        Set a parent for a work package (create parent-child relationship).

        Args:
            work_package_id: The work package ID to become a child
            parent_id: The work package ID to become the parent

        Returns:
            Dict: Updated work package data
        """
        payload = {
            "_links": {"parent": {"href": f"/api/v3/work_packages/{parent_id}"}},
        }
        return await self._patch_with_lock(
            f"/work_packages/{work_package_id}",
            lambda: self.get_work_package(work_package_id),
            payload,
        )

    async def remove_work_package_parent(self, work_package_id: int) -> Dict:
        """
        Remove parent relationship from a work package (make it top-level).

        Args:
            work_package_id: The work package ID to remove parent from

        Returns:
            Dict: Updated work package data
        """
        payload = {"_links": {"parent": None}}
        return await self._patch_with_lock(
            f"/work_packages/{work_package_id}",
            lambda: self.get_work_package(work_package_id),
            payload,
        )

    async def list_work_package_children(
        self,
        parent_id: int,
        include_descendants: bool = False,
        offset: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> Dict:
        """
        List all child work packages of a parent.

        Args:
            parent_id: The parent work package ID
            include_descendants: If True, includes grandchildren and below
            offset: Optional starting index for pagination
            page_size: Optional number of results per page

        Returns:
            Dict: API response containing child work packages
        """
        if include_descendants:
            # Use descendants filter to get all levels
            filters = json.dumps(
                [{"descendantsOf": {"operator": "=", "values": [str(parent_id)]}}]
            )
        else:
            # Use parent filter to get direct children only
            filters = json.dumps(
                [{"parent": {"operator": "=", "values": [str(parent_id)]}}]
            )

        # Build query parameters
        query_params = [f"filters={quote(filters)}"]
        if offset is not None:
            query_params.append(f"offset={offset}")
        if page_size is not None:
            query_params.append(f"pageSize={page_size}")

        endpoint = "/work_packages?" + "&".join(query_params)
        result = await self._request("GET", endpoint)

        # Ensure proper response structure
        if "_embedded" not in result:
            result["_embedded"] = {"elements": []}
        elif "elements" not in result.get("_embedded", {}):
            result["_embedded"]["elements"] = []

        return result

    # Alias for backward compatibility and consistency with tool naming
    async def create_work_package_relation(self, data: Dict) -> Dict:
        """
        Create a relationship between work packages.

        Args:
            data: Relation data including from_id, to_id, type, lag, description

        Returns:
            Dict: Created relation data
        """
        from_id = data.get("from_id")
        if not from_id:
            raise ValueError("from_id is required")

        # Prepare payload according to OpenProject API v3 spec
        payload = {"_links": {}}

        # Set required fields
        if "to_id" in data:
            payload["_links"]["to"] = {
                "href": f"/api/v3/work_packages/{data['to_id']}"
            }
        if "type" in data:
            payload["type"] = data["type"]
        if "lag" in data:
            payload["lag"] = data["lag"]
        if "description" in data:
            payload["description"] = data["description"]

        # POST to /api/v3/work_packages/{id}/relations
        return await self._request(
            "POST", f"/work_packages/{from_id}/relations", payload
        )

    async def list_work_package_relations(
        self, filters: Optional[str] = None, max_items: int = 1000
    ) -> Dict:
        """
        List work package relations.

        Args:
            filters: Optional JSON-encoded filter string

        Returns:
            Dict: API response containing relations
        """
        endpoint = "/relations"
        if filters:
            encoded_filters = quote(filters)
            endpoint += f"?filters={encoded_filters}"

        return await self._get_all_pages(endpoint, max_items)

    async def update_work_package_relation(self, relation_id: int, data: Dict) -> Dict:
        """
        Update an existing work package relation.

        Args:
            relation_id: The relation ID
            data: Update data including fields to modify

        Returns:
            Dict: Updated relation data
        """
        payload: Dict[str, Any] = {}

        # Add fields to update
        if "relation_type" in data:
            payload["type"] = data["relation_type"]
        if "lag" in data:
            payload["lag"] = data["lag"]
        if "description" in data:
            payload["description"] = data["description"]

        return await self._patch_with_lock(
            f"/relations/{relation_id}",
            lambda: self.get_work_package_relation(relation_id),
            payload,
        )

    async def delete_work_package_relation(self, relation_id: int) -> bool:
        """
        Delete a work package relation.

        Args:
            relation_id: The relation ID

        Returns:
            bool: True if successful
        """
        await self._request("DELETE", f"/relations/{relation_id}")
        return True

    async def get_work_package_relation(self, relation_id: int) -> Dict:
        """
        Retrieve a specific work package relation by ID.

        Args:
            relation_id: The relation ID

        Returns:
            Dict: Relation data
        """
        return await self._request("GET", f"/relations/{relation_id}")

    # ============================================================
    # News API Methods
    # ============================================================

    async def get_news(
        self,
        filters: Optional[str] = None,
        sort_by: Optional[str] = None,
        offset: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> Dict:
        """
        Retrieve news entries with filtering and pagination.

        Args:
            filters: Optional JSON-encoded filter string (e.g., project_id filter)
            sort_by: Optional JSON-encoded sort criteria (e.g., [["created_at", "asc"]])
            offset: Optional starting index for pagination
            page_size: Optional number of results per page

        Returns:
            Dict: API response containing news entries
        """
        endpoint = "/news"

        # Build query parameters
        query_params = []
        if filters:
            encoded_filters = quote(filters)
            query_params.append(f"filters={encoded_filters}")
        if sort_by:
            encoded_sort = quote(sort_by)
            query_params.append(f"sortBy={encoded_sort}")
        if offset is not None:
            query_params.append(f"offset={offset}")
        if page_size is not None:
            query_params.append(f"pageSize={page_size}")

        if query_params:
            endpoint += "?" + "&".join(query_params)

        result = await self._request("GET", endpoint)

        # Ensure proper response structure
        if "_embedded" not in result:
            result["_embedded"] = {"elements": []}
        elif "elements" not in result.get("_embedded", {}):
            result["_embedded"]["elements"] = []

        return result

    async def get_news_item(self, news_id: int) -> Dict:
        """
        Retrieve a specific news entry by ID.

        Args:
            news_id: The news ID

        Returns:
            Dict: News entry data
        """
        return await self._request("GET", f"/news/{news_id}")

    async def create_news(self, data: Dict) -> Dict:
        """
        Create a new news entry.

        Args:
            data: News data including:
                - project (int): Project ID (required)
                - title (str): News headline (required)
                - summary (str): Short summary (required)
                - description (str): Main body content, supports markdown (required)

        Returns:
            Dict: Created news entry data
        """
        # Prepare payload
        payload = {}

        # Set required fields
        if "title" in data:
            payload["title"] = data["title"]
        if "summary" in data:
            payload["summary"] = data["summary"]
        if "description" in data:
            payload["description"] = {"raw": data["description"]}

        # Set project link (required)
        if "project" in data:
            payload["_links"] = {
                "project": {"href": f"/api/v3/projects/{data['project']}"}
            }

        return await self._request("POST", "/news", payload)

    async def update_news(self, news_id: int, data: Dict) -> Dict:
        """
        Update an existing news entry.

        Args:
            news_id: The news ID
            data: Update data including fields to modify:
                - title (str): New headline (optional)
                - summary (str): New summary (optional)
                - description (str): New content, supports markdown (optional)

        Returns:
            Dict: Updated news entry data
        """
        payload: Dict[str, Any] = {}

        # Add fields to update
        if "title" in data:
            payload["title"] = data["title"]
        if "summary" in data:
            payload["summary"] = data["summary"]
        if "description" in data:
            payload["description"] = {"raw": data["description"]}

        return await self._patch_with_lock(
            f"/news/{news_id}", lambda: self.get_news_item(news_id), payload
        )

    async def delete_news(self, news_id: int) -> bool:
        """
        Delete a news entry.

        Args:
            news_id: The news ID

        Returns:
            bool: True if successful
        """
        await self._request("DELETE", f"/news/{news_id}")
        return True

    # ------------------------------------------------------------------
    # Attachments
    # ------------------------------------------------------------------

    async def list_work_package_attachments(self, work_package_id: int) -> Dict:
        """
        List attachments of a work package.

        Args:
            work_package_id: The work package ID

        Returns:
            Dict: Collection of attachment resources
        """
        return await self._request(
            "GET", f"/work_packages/{work_package_id}/attachments"
        )

    async def get_attachment(self, attachment_id: int) -> Dict:
        """
        Retrieve a single attachment's metadata.

        Args:
            attachment_id: The attachment ID

        Returns:
            Dict: Attachment metadata
        """
        return await self._request("GET", f"/attachments/{attachment_id}")

    async def delete_attachment(self, attachment_id: int) -> bool:
        """
        Delete an attachment.

        Args:
            attachment_id: The attachment ID

        Returns:
            bool: True if successful
        """
        await self._request("DELETE", f"/attachments/{attachment_id}")
        return True

    async def download_attachment(self, attachment_id: int) -> Dict:
        """
        Download an attachment's binary content.

        The ``/attachments/{id}/content`` endpoint usually answers with a redirect
        to the real storage location (local disk or external object storage). The
        redirect is followed manually so that the ``Authorization`` header is not
        forwarded to third-party storage, which would otherwise reject the request.

        Args:
            attachment_id: The attachment ID

        Returns:
            Dict with keys ``content`` (bytes), ``file_name`` (str) and
            ``content_type`` (str).
        """
        # Fetch metadata first to learn the file name and content type.
        meta = await self.get_attachment(attachment_id)
        file_name = meta.get("fileName", f"attachment-{attachment_id}")
        content_type = meta.get("contentType", "application/octet-stream")

        url = f"{self.base_url}/api/v3/attachments/{attachment_id}/content"
        response = await self._send(
            "GET", url, headers=self.headers, allow_redirects=False,
            timeout=ATTACHMENT_TIMEOUT,
        )
        if response.status in (301, 302, 303, 307, 308):
            location = response.headers.get("Location")
            if not location:
                raise OpenProjectAPIError(
                    response.status,
                    "Attachment content redirect is missing a Location header",
                )
            # Follow the redirect WITHOUT auth headers (external storage).
            response = await self._send(
                "GET", location, allow_redirects=True, timeout=ATTACHMENT_TIMEOUT
            )
        if response.status >= 400:
            raise OpenProjectAPIError(
                response.status,
                self._format_error_message(response.status, response.text),
            )
        content = response.body

        return {
            "content": content,
            "file_name": file_name,
            "content_type": content_type,
        }

    async def upload_attachment(
        self,
        work_package_id: int,
        file_content: bytes,
        file_name: str,
        description: Optional[str] = None,
        content_type: Optional[str] = None,
    ) -> Dict:
        """
        Upload a file as an attachment to a work package (multipart/form-data).

        Args:
            work_package_id: The work package ID
            file_content: Raw bytes of the file
            file_name: File name to store in OpenProject
            description: Optional attachment description
            content_type: Optional MIME type of the file

        Returns:
            Dict: The created attachment resource
        """
        url = f"{self.base_url}/api/v3/work_packages/{work_package_id}/attachments"

        metadata: Dict[str, Any] = {"fileName": file_name}
        if description:
            metadata["description"] = {"raw": description}

        form = aiohttp.FormData()
        form.add_field(
            "metadata", json.dumps(metadata), content_type="application/json"
        )
        form.add_field(
            "file",
            file_content,
            filename=file_name,
            content_type=content_type or "application/octet-stream",
        )

        # For multipart we must NOT send the JSON Content-Type header; aiohttp sets
        # the multipart boundary itself. Keep auth/accept/user-agent only.
        headers = {
            "Authorization": self.headers["Authorization"],
            "Accept": "application/json",
            "User-Agent": self.headers["User-Agent"],
        }

        response = await self._send(
            "POST", url, headers=headers, data=form, timeout=ATTACHMENT_TIMEOUT
        )
        return self._parse_json_response(response)

    # ------------------------------------------------------------------
    # Sprints (OpenProject 17.3+; requires the Backlogs module)
    # ------------------------------------------------------------------

    async def get_sprints(
        self,
        project_id: Optional[int] = None,
        filters: Optional[str] = None,
        offset: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> Dict:
        """
        Retrieve sprints, optionally scoped to a project.

        Args:
            project_id: Optional project ID to scope the listing
            filters: Optional JSON-encoded filter string
            offset: Optional starting index for pagination
            page_size: Optional number of results per page

        Returns:
            Dict: API response containing sprints
        """
        if project_id:
            endpoint = f"/projects/{project_id}/sprints"
        else:
            endpoint = "/sprints"

        query_params = []
        if filters:
            query_params.append(f"filters={quote(filters)}")
        if offset is not None:
            query_params.append(f"offset={offset}")
        if page_size is not None:
            query_params.append(f"pageSize={page_size}")

        if query_params:
            endpoint += "?" + "&".join(query_params)

        result = await self._request("GET", endpoint)

        # Ensure proper response structure
        if "_embedded" not in result:
            result["_embedded"] = {"elements": []}
        elif "elements" not in result.get("_embedded", {}):
            result["_embedded"]["elements"] = []

        return result

    async def get_sprint(self, sprint_id: int) -> Dict:
        """
        Retrieve a single sprint by ID.

        Args:
            sprint_id: The sprint ID

        Returns:
            Dict: Sprint data
        """
        return await self._request("GET", f"/sprints/{sprint_id}")

