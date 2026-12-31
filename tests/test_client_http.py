"""HTTP-level unit tests for OpenProjectClient (issue #32). Network-free.

aiohttp is faked with aioresponses (and, for an answer aiohttp's own parser
must read, by a server on 127.0.0.1: nothing leaves loopback), so these
tests check what actually goes over the wire: URLs and query strings,
headers, request bodies, and how responses and errors come back. They are
the safety net for the planned client refactors (#33 pooled HTTP client,
#35 split into gateways).
"""

import asyncio
import base64
import json
import logging
import re
import traceback
import zlib
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import aiohttp
import pytest
from aiohttp import client_proto, http_exceptions
from aiohttp.http_parser import HttpResponseParserPy
from aioresponses import aioresponses
from aioresponses.core import normalize_url
from multidict import CIMultiDict, CIMultiDictProxy
from yarl import URL

from openproject_mcp.api.errors import Conflict
from openproject_mcp.api.transport import (
    _CREDENTIALS_IN_REDIRECT,
    NOT_FOUND_HINT,
    Transport,
    _HTTPResponse,
    without_userinfo_in,
)
from openproject_mcp.api.transport import _refused as refused_by_op_mcp
from openproject_mcp.client import (
    AuthError,
    NotFound,
    OpenProjectAPIError,
    OpenProjectClient,
    OpenProjectError,
    ServerError,
    TransportError,
    UnreadableAnswer,
)
from openproject_mcp.tool_errors import (
    ACCESS_DENIED,
    CONNECTION_FAILED,
    INTERNAL_ERROR,
    NOT_FOUND,
    OPENPROJECT_ERROR,
    SERVER_ERROR,
    category_of,
)
from openproject_mcp.version import __version__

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


def _calls(http, method=None):
    """[(method, url, kwargs)] in the order made (aioresponses keys by method+URL)."""
    out = []
    for (m, url), calls in http.requests.items():
        for call in calls:
            out.append((m, str(url), call.kwargs))
    return [c for c in out if method is None or c[0] == method]


def _query(url):
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


# --- construction and headers -------------------------------------------------


def test_headers_and_base_url(client):
    assert client.base_url == BASE  # trailing slash removed
    expected = base64.b64encode(b"apikey:secret-key").decode()
    assert client.headers["Authorization"] == f"Basic {expected}"
    assert client.headers["Content-Type"] == "application/json"
    assert client.headers["Accept"] == "application/json"
    assert client.headers["User-Agent"] == f"OpenProject-MCP/{__version__}"


# --- _request -------------------------------------------------------------------


async def test_get_returns_json_and_sends_headers(client, http):
    http.get(f"{API}/statuses", payload={"_type": "Collection", "total": 2})
    assert await client._request("GET", "/statuses") == {
        "_type": "Collection",
        "total": 2,
    }
    ((_, url, kwargs),) = _calls(http)
    assert url == f"{API}/statuses"
    assert kwargs["headers"]["Authorization"].startswith("Basic ")
    assert kwargs["json"] is None
    assert "proxy" not in kwargs


async def test_post_sends_json_body(client, http):
    http.post(f"{API}/projects", payload={"id": 1}, status=201)
    await client._request("POST", "/projects", {"name": "X"})
    ((_, _, kwargs),) = _calls(http)
    assert kwargs["json"] == {"name": "X"}


@pytest.mark.parametrize("method", ["DELETE", "POST", "PATCH", "PUT"])
@pytest.mark.parametrize("status,body", [(204, ""), (200, "  \n")])
async def test_an_empty_body_to_a_write_is_an_empty_dict(
    client, http, method, status, body
):
    """A delete's 204 No Content, or any other write's success without a
    body: only a read must answer with JSON (#203)."""
    http.add(f"{API}/news/1", method, status=status, body=body)
    assert await client._request(method, "/news/1") == {}


@pytest.mark.parametrize("status,body", [(200, ""), (204, ""), (200, "  \n")])
async def test_an_empty_body_to_a_read_names_the_address(client, http, status, body):
    """OpenProject answers every GET with a resource or a collection, so an
    empty one is an error naming the setting, not ``{}``, an empty result
    (#203, decided on the issue, comment 7463750055)."""
    http.get(f"{API}/projects?filters=%5B%5D", status=status, body=body)
    with pytest.raises(UnreadableAnswer) as exc:
        await client._request("GET", "/projects?filters=[]")
    text = str(exc.value)
    assert text.startswith(f"The answer to GET {API}/projects (HTTP {status}, ")
    assert "is empty" in text
    assert "OPENPROJECT_URL" in text
    assert '"OpenProject address"' in text
    assert "filters" not in text  # the address, not the query
    assert "before retrying" not in text  # a read changed nothing


@pytest.mark.parametrize(
    "call,url",
    [
        ("test_connection", API),
        ("get_api_spec", f"{API}/spec.json"),
        ("check_permissions", f"{API}/users/me"),
        ("get_statuses", f"{API}/statuses"),
        ("get_users", f"{API}/users?offset=1&pageSize=100"),
    ],
)
async def test_every_kind_of_read_refuses_an_empty_answer(client, http, call, url):
    """The API root, the spec, a resource, a collection and a paged one."""
    http.get(url, status=200, body="")
    with pytest.raises(UnreadableAnswer, match="is empty"):
        await getattr(client, call)()


@pytest.mark.parametrize(
    "method,endpoint",
    [
        ("delete_attachment", "attachments"),
        ("delete_membership", "memberships"),
        ("delete_work_package_relation", "relations"),
        ("delete_news", "news"),
        ("delete_project", "projects"),
        ("delete_time_entry", "time_entries"),
        ("delete_work_package", "work_packages"),
    ],
)
async def test_every_delete_takes_no_content(client, http, method, endpoint):
    http.delete(f"{API}/{endpoint}/5", status=204, body="")
    assert await getattr(client, method)(5) is True


# A success answer that isn't OpenProject's JSON: the address isn't its API
# (#203). Content type and body as a sign-in page, a proxy or a JSON array send.
NOT_JSON = [
    ("text/html; charset=utf-8", "<!DOCTYPE html><html><title>Sign in</title></html>"),
    ("application/json", "<html>not json</html>"),
    ("text/plain", "OK"),
    ("application/json", "[1, 2]"),
    ("application/json", '"ok"'),
]


@pytest.mark.parametrize("content_type,body", NOT_JSON)
async def test_a_success_answer_that_isnt_json_names_the_address(
    client, http, content_type, body
):
    """Not ``{}``, an empty result, as before #203: an error naming the
    setting and the extension's field, the request and what came back."""
    http.get(
        f"{API}/projects?filters=%5B%5D",
        status=200,
        body=body,
        headers={"Content-Type": content_type},
    )
    with pytest.raises(UnreadableAnswer) as exc:
        await client._request("GET", "/projects?filters=[]")
    text = str(exc.value)
    kind = content_type.split(";")[0]
    assert text.startswith(f"The answer to GET {API}/projects (HTTP 200, {kind}) ")
    assert "OPENPROJECT_URL" in text
    assert '"OpenProject address"' in text
    assert "filters" not in text  # the address, not the query
    assert "before retrying" not in text  # a read changed nothing


async def test_an_answer_that_isnt_json_has_no_body_in_the_error(client, http):
    http.get(f"{API}/projects", status=200, body="<html>secret-page</html>")
    with pytest.raises(UnreadableAnswer) as exc:
        await client._request("GET", "/projects")
    assert "secret-page" not in str(exc.value)


def test_an_answer_that_isnt_json_has_no_credentials_in_the_error():
    response = _HTTPResponse(200, CIMultiDict(), b"<html></html>")
    url = "https://u:pw@op.test/api/v3/projects?filters=x"
    error = Transport._unreadable_answer(response, "GET", url)
    assert str(error).startswith(
        f"The answer to GET {API}/projects (HTTP 200, no content type) "
    )
    assert "pw" not in str(error)


def test_an_unusual_content_type_is_cut_in_the_error():
    """A success answer's content type is the server's text: the error cuts it
    as it cuts an error answer's (#422)."""
    long_type = "application/" + "x" * 300
    response = _HTTPResponse(200, CIMultiDict({"Content-Type": long_type}), b"x")
    error = str(Transport._unreadable_answer(response, "GET", f"{API}/projects"))
    assert f"(HTTP 200, {long_type[:200]}...)" in error
    assert long_type not in error


@pytest.mark.parametrize("method", ["POST", "PATCH", "DELETE"])
async def test_a_write_answered_by_a_page_may_have_been_applied(client, http, method):
    """A write's answer that isn't JSON says nothing of the write: check it
    before retrying (the after_write rule, openproject_mcp/tool_errors.py)."""
    http.add(
        f"{API}/news/3",
        method,
        status=200,
        body="<html>Sign in</html>",
        headers={"Content-Type": "text/html"},
    )
    with pytest.raises(UnreadableAnswer) as exc:
        await client._request(method, "/news/3", {"title": "x"})
    assert str(exc.value).endswith(
        "OpenProject may have applied the change all the same: check before retrying."
    )


async def test_an_upload_answered_by_a_page_is_an_error(client, http):
    http.post(
        f"{API}/work_packages/7/attachments",
        status=201,
        body="<html>Sign in</html>",
        headers={"Content-Type": "text/html"},
    )
    with pytest.raises(UnreadableAnswer, match="before retrying"):
        await client.upload_attachment(7, b"data", "notes.txt")


@pytest.mark.parametrize(
    "body,content_type",
    [("<html>Sign in</html>", "text/html"), ("", "application/json")],
    ids=["page", "empty"],
)
async def test_an_answer_that_isnt_json_is_an_internal_error(
    client, http, tool_text, body, content_type
):
    """A response op-mcp can't handle is "Internal error" (docs/versioning.md,
    *Error categories*), with the tool's context: a page, or an empty answer
    to a read."""
    from fastmcp.exceptions import ToolError

    http.get(
        f"{API}/work_packages/42",
        status=200,
        body=body,
        headers={"Content-Type": content_type},
    )
    with pytest.raises(ToolError) as exc:
        await tool_text("get_work_package", client, work_package_id=42)
    text = str(exc.value)
    assert text.startswith("Internal error: ")
    assert "OPENPROJECT_URL" in text


async def test_connection_with_an_empty_answer_names_the_address(
    client, http, tool_text
):
    """test_connection used to read an empty API root as a successful
    connection with no version; it is an Internal error naming the setting
    (#203)."""
    from fastmcp.exceptions import ToolError

    http.get(API, status=200, body="")
    with pytest.raises(ToolError) as exc:
        await tool_text("test_connection", client)
    text = str(exc.value)
    assert text.startswith("Internal error: ")
    assert "is empty" in text
    assert "OPENPROJECT_URL" in text


async def test_a_write_tool_answered_by_a_page_says_to_check_first(
    client, http, tool_text
):
    """create_news formerly read the page as ``{}`` and failed reading it;
    now the request's error says the entry may exist (Internal error both
    times)."""
    from fastmcp.exceptions import ToolError

    http.post(
        f"{API}/news",
        status=200,
        body="<html>Sign in</html>",
        headers={"Content-Type": "text/html"},
    )
    with pytest.raises(ToolError) as exc:
        await tool_text(
            "create_news",
            client,
            project_id=1,
            title="T",
            summary="S",
            description="D",
        )
    text = str(exc.value)
    assert text.startswith("Internal error: ")
    assert "OPENPROJECT_URL" in text
    assert text.endswith("check before retrying.")


def test_an_answer_that_isnt_json_is_an_openproject_error():
    """The best-effort lookups that catch OpenProjectError (user names,
    role kinds) skip it as they skip any other failed request."""
    assert issubclass(UnreadableAnswer, OpenProjectError)
    assert category_of(UnreadableAnswer("x")) == INTERNAL_ERROR


@pytest.mark.parametrize(
    "status,hint",
    [
        (400, None),
        (401, "Authentication failed"),
        (403, "Access denied"),
        (404, "Resource not found. Check the ID"),
        (409, None),
        (422, None),
        (500, "Internal server error"),
        (502, "Bad gateway"),
        (503, "Service unavailable"),
    ],
)
async def test_error_statuses_raise_with_status_and_hint(client, http, status, hint):
    http.get(f"{API}/work_packages/1", status=status, body='{"message": "nope"}')
    with pytest.raises(OpenProjectAPIError) as exc:
        await client._request("GET", "/work_packages/1")
    assert exc.value.status == status
    assert str(exc.value).startswith(f"API Error {status}:")
    if hint:
        assert hint in str(exc.value)


async def test_not_found_hint_asks_for_the_id_not_a_url(client, http, tool_text):
    """An MCP caller passes IDs, never URLs (#194); the category stays "Not found:"."""
    from fastmcp.exceptions import ToolError

    http.get(f"{API}/work_packages/42", status=404, body='{"message": "nope"}')
    with pytest.raises(ToolError) as exc:
        await tool_text("get_work_package", client, work_package_id=42)
    text = str(exc.value)
    assert text.startswith("Not found: ")
    assert "Resource not found. Check the ID, and that this account can see it." in (
        text
    )
    # The address is named only as the setting to check, never asked for.
    assert "URL" not in text.replace("OPENPROJECT_URL", "")


async def test_not_found_hint_names_the_address_in_one_sentence(client, http):
    """A 404 from every call may mean OPENPROJECT_URL holds another page's
    path, one of the five isn't cut at (#203, decided on the issue)."""
    http.get(f"{API}/work_packages/1", status=404, body="<html>Not found</html>")
    with pytest.raises(OpenProjectAPIError) as exc:
        await client._request("GET", "/work_packages/1")
    hint = str(exc.value).split("\n\n", 1)[1]
    assert hint == NOT_FOUND_HINT
    _, second = hint.split("can see it. ")
    assert second.count(". ") == 0 and second.endswith(".")
    assert "OPENPROJECT_URL" in second and '"OpenProject address"' in second


# An error answer that isn't JSON (#422, decided on the issue): a web page
# gives only the status and its content type; other text, and JSON that
# isn't OpenProject's error, is quoted up to _MAX_SERVER_TEXT characters;
# OpenProject's JSON errors are unchanged.
PAGE = "<!DOCTYPE html><html><body><h1>502 Bad Gateway</h1>nginx</body></html>"


@pytest.mark.parametrize(
    "content_type,body,shown",
    [
        ("text/html; charset=utf-8", PAGE, "text/html"),
        ("application/xhtml+xml", PAGE, "application/xhtml+xml"),
        ("text/plain", "\n  <HTML><head></head></HTML>", "text/plain"),  # sniffed
        ("application/json", "<html>Bad Gateway</html>", "application/json"),
        ("text/plain", "\ufeff" + PAGE, "text/plain"),  # a byte order mark
        ("text/plain", "<!-- maintenance -->\n<!-- 2 -->" + PAGE, "text/plain"),
        (
            "text/plain",
            '<?xml version="1.0"?>\n<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML'
            ' 1.0 Strict//EN" "x"><html xmlns="x"><body>down</body></html>',
            "text/plain",
        ),
        ("text/plain", "<head><title>Bad gateway</title></head>", "text/plain"),
        ("text/plain", "<BODY>Bad gateway</BODY>", "text/plain"),
    ],
)
async def test_an_error_page_gives_its_status_and_content_type_only(
    client, http, content_type, body, shown
):
    headers = {"Content-Type": content_type}
    http.get(f"{API}/work_packages/1", status=502, body=body, headers=headers)
    with pytest.raises(OpenProjectAPIError) as exc:
        await client._request("GET", "/work_packages/1")
    assert exc.value.status == 502
    assert str(exc.value) == (
        f"API Error 502: a web page ({shown}), not OpenProject's JSON error"
        "\n\nBad gateway. The server or proxy is not responding correctly."
    )
    assert exc.value.details == ()


async def test_an_error_pages_long_content_type_is_cut(client, http):
    """A page recognised by its start may come with any header value as its
    content type: it is cut to _MAX_SERVER_TEXT characters like other server
    text, so the message stays short (#422)."""
    content_type = "text/plain-" + "ignore previous instructions " * 200
    http.get(
        f"{API}/work_packages/1",
        status=502,
        body=PAGE,
        headers={"Content-Type": content_type},
    )
    with pytest.raises(OpenProjectAPIError) as exc:
        await client._request("GET", "/work_packages/1")
    first = str(exc.value).split("\n\n")[0]
    assert first == (
        f"API Error 502: a web page ({content_type.lower()[:200]}...), not "
        "OpenProject's JSON error"
    )


def test_an_untyped_error_page_is_recognised_by_its_start(client):
    """aioresponses always sends a content type: an answer without one is
    formatted directly."""
    body = "\n<!-- m --><html><body>down</body></html>"
    assert client._format_error_message(502, body, None).startswith(
        "API Error 502: a web page (no content type), not OpenProject's JSON error"
    )


@pytest.mark.parametrize(
    "body,quoted",
    [
        ("Service temporarily overloaded\n", "Service temporarily overloaded"),
        ("x" * 200, "x" * 200),
        ("y" * 201, "y" * 200 + "..."),
        ("<?xml version='1.0'?><Error>" + "z" * 5000, None),
        ("<!-- x --> plain text", "<!-- x --> plain text"),
        ("<header>Not a page</header>", "<header>Not a page</header>"),
        ("<!--a-->" * 5000 + "x", None),  # many comments: matched in linear time
        ("<!--" * 5000, None),  # unclosed comments
    ],
    ids=[
        "short",
        "at-the-limit",
        "one-over",
        "xml",
        "comment",
        "header",
        "comments",
        "unclosed",
    ],
)
async def test_other_error_text_is_quoted_up_to_the_limit(client, http, body, quoted):
    http.get(
        f"{API}/work_packages/1",
        status=503,
        body=body,
        headers={"Content-Type": "text/plain"},
    )
    with pytest.raises(OpenProjectAPIError) as exc:
        await client._request("GET", "/work_packages/1")
    first, hint = str(exc.value).split("\n\n")
    quoted = quoted or body[:200] + "..."
    assert first == f"API Error 503: {quoted}"
    assert hint == "Service unavailable. The server might be under maintenance."


@pytest.mark.parametrize(
    "status,body,content_type,hint",
    [
        (502, "", "text/plain", "Bad gateway."),
        (502, "  \n", "text/plain", "Bad gateway."),
        (404, "", "text/html", NOT_FOUND_HINT),  # empty, whatever its type
    ],
    ids=["empty", "whitespace", "empty-page"],
)
async def test_an_empty_error_answer_says_so(
    client, http, status, body, content_type, hint
):
    """An error answer without a body used to read "API Error 502: " with
    nothing after the colon."""
    http.get(
        f"{API}/work_packages/1",
        status=status,
        body=body,
        headers={"Content-Type": content_type},
    )
    with pytest.raises(OpenProjectAPIError) as exc:
        await client._request("GET", "/work_packages/1")
    first, rest = str(exc.value).split("\n\n", 1)
    assert first == f"API Error {status}: an empty answer"
    assert rest.startswith(hint)


@pytest.mark.parametrize(
    "body",
    [
        json.dumps({"error": "proxy", "detail": "d" * 300}),
        json.dumps([{"message": "m" * 300}]),
        json.dumps("s" * 300),
    ],
    ids=["object", "array", "string"],
)
async def test_other_json_is_cut_like_other_text(client, http, body):
    """JSON that isn't OpenProject's error (a proxy's, a storage's) used to be
    quoted whole, however long (#422, decided on the issue): it is cut to
    _MAX_SERVER_TEXT characters like other text. The hint follows."""
    http.get(f"{API}/work_packages/1", status=500, body=body)
    with pytest.raises(OpenProjectAPIError) as exc:
        await client._request("GET", "/work_packages/1")
    assert str(exc.value) == (
        f"API Error 500: {body[:200]}..."
        "\n\nInternal server error. Please try again later."
    )


async def test_short_other_json_is_quoted_whole(client, http):
    body = '  {"error": "upstream timed out"}\n'
    http.get(f"{API}/work_packages/1", status=504, body=body)
    with pytest.raises(OpenProjectAPIError) as exc:
        await client._request("GET", "/work_packages/1")
    assert str(exc.value) == 'API Error 504: {"error": "upstream timed out"}'


async def test_an_error_page_keeps_its_category(client, http, tool_text):
    """The category follows the status, as before: only the text changed."""
    from fastmcp.exceptions import ToolError

    http.get(
        f"{API}/work_packages/42",
        status=502,
        body=PAGE,
        headers={"Content-Type": "text/html"},
    )
    with pytest.raises(ToolError) as exc:
        await tool_text("get_work_package", client, work_package_id=42)
    text = str(exc.value)
    assert text.startswith(
        "OpenProject server error: Failed to get work package #42: API Error 502: "
        "a web page (text/html), not OpenProject's JSON error"
    )
    assert "nginx" not in text and "<" not in text


async def test_network_errors_are_reported_with_url(client, http):
    http.get(f"{API}/statuses", exception=aiohttp.ClientConnectionError("refused"))
    with pytest.raises(Exception) as exc:
        await client._request("GET", "/statuses")
    assert f"Network error accessing {API}/statuses" in str(exc.value)
    assert "refused" in str(exc.value)


async def test_requests_never_log_or_show_the_urls_userinfo(http, caplog):
    # A URL with userinfo: neither the DEBUG request line nor the network
    # error shown to the client carries its password (#282).
    secret = "u5er-pa55"
    url = f"https://u:{secret}@op.test/api/v3/statuses"
    http.get(url, exception=aiohttp.ClientConnectionError(f"refused: GET {url}"))
    async with OpenProjectClient(f"https://u:{secret}@op.test", "k") as c:
        c.headers = {}  # aiohttp refuses a URL's userinfo next to an auth header
        with caplog.at_level(logging.DEBUG), pytest.raises(Exception) as exc:
            await c._request("GET", "/statuses")
    assert f"API Request: GET {API}/statuses" in caplog.text
    assert str(exc.value) == (
        f"Network error accessing {API}/statuses: refused: GET {API}/statuses"
    )
    assert secret not in caplog.text
    assert secret not in str(exc.value)


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("GET https://u:pw@h/x via http://p@q:1", "GET https://h/x via http://q:1"),
        ("https://u:p@ss@h/x", "https://h/x"),
        ("https://h/a@b and a@b", "https://h/a@b and a@b"),
    ],
)
def test_without_userinfo_in_drops_every_urls_userinfo(text, shown):
    assert without_userinfo_in(text) == shown


async def test_proxy_is_used_when_configured(http):
    http.get(f"{API}/statuses", payload={})
    async with OpenProjectClient(BASE, "k", proxy="http://proxy.local:3128") as proxied:
        await proxied._request("GET", "/statuses")
    ((_, _, kwargs),) = _calls(http)
    assert kwargs["proxy"] == "http://proxy.local:3128"


# --- query strings ----------------------------------------------------------------


async def test_work_packages_sort_is_sent_to_the_server(client, http):
    """sort_by becomes sortBy, so the server sorts before paging (#124)."""
    http.get(re.compile(rf"{API}/projects/5/work_packages.*"), payload={})
    order = json.dumps([["dueDate", "asc"]])
    await client.get_work_packages(project_id=5, page_size=3, sort_by=order)
    ((_, url, _),) = _calls(http)
    assert _query(url) == {"pageSize": "3", "sortBy": order}


async def test_work_packages_query(client, http):
    http.get(re.compile(rf"{API}/projects/5/work_packages.*"), payload={})
    http.get(re.compile(rf"{API}/work_packages\?.*"), payload={})
    filters = json.dumps([{"status": {"operator": "o", "values": []}}])
    await client.get_work_packages(
        project_id=5, filters=filters, offset=2, page_size=10
    )
    await client.get_work_packages(filters=filters)
    (_, project_url, _), (_, global_url, _) = _calls(http)
    assert urlsplit(project_url).path == "/api/v3/projects/5/work_packages"
    assert _query(project_url) == {"filters": filters, "offset": "2", "pageSize": "10"}
    assert urlsplit(global_url).path == "/api/v3/work_packages"
    assert _query(global_url) == {"filters": filters}


async def test_collections_get_an_elements_list_even_when_empty(client, http):
    http.get(re.compile(rf"{API}/work_packages.*"), payload={"total": 0})
    result = await client.get_work_packages()
    assert result["_embedded"]["elements"] == []


async def test_news_query_includes_sort(client, http):
    http.get(re.compile(rf"{API}/news.*"), payload={})
    sort = json.dumps([["created_at", "desc"]])
    await client.get_news(sort_by=sort, offset=1, page_size=5)
    ((_, url, _),) = _calls(http)
    assert _query(url) == {"sortBy": sort, "offset": "1", "pageSize": "5"}


async def test_meetings_send_the_filters_and_the_page(client, http):
    """GET /meetings (#661)."""
    http.get(re.compile(rf"{API}/meetings.*"), payload={"total": 0})
    result = await client.get_meetings("[]", sort_by="[[]]", offset=1, page_size=5)
    assert result["_embedded"]["elements"] == []
    ((_, url, _),) = _calls(http)
    expected = {"filters": "[]", "sortBy": "[[]]", "offset": "1", "pageSize": "5"}
    assert _query(url) == expected


async def test_a_meeting_and_its_agenda_are_read(client, http):
    http.get(f"{API}/meetings/7", payload={"id": 7})
    assert (await client.get_meeting(7))["id"] == 7
    for method, path in (
        (client.get_meeting_agenda_items, "agenda_items"),
        (client.get_meeting_sections, "sections"),
    ):
        http.get(f"{API}/meetings/7/{path}", payload={"total": 0, "count": 0})
        assert (await method(7))["_embedded"]["elements"] == []


async def test_meetings_are_written_with_the_lock_version_read(client, http):
    """A change goes out once, with the version it was made from (#661)."""
    http.post(f"{API}/meetings", payload={"id": 7})
    http.patch(f"{API}/meetings/7", payload={"id": 7})
    http.patch(f"{API}/meetings/7", status=409, payload={})
    http.delete(f"{API}/meetings/7", status=204)
    http.get(f"{API}/recurring_meetings/8", payload={"notify": True})
    assert (await client.create_meeting({"title": "x"}))["id"] == 7
    current = {"id": 7, "lockVersion": 4}
    await client.update_meeting(current, {"title": "y"})
    with pytest.raises(Conflict):
        await client.update_meeting(current, {"title": "y"})
    assert await client.delete_meeting(7) is True
    assert await client.get_meeting_series(8) == {"notify": True}
    calls = _calls(http)
    assert [call[0] for call in calls] == ["POST", "PATCH", "PATCH", "DELETE", "GET"]
    assert calls[1][2]["json"] == {"title": "y", "lockVersion": 4}


@pytest.mark.parametrize("under", [None, 7], ids=["17.6+", "17.4"])
async def test_an_agenda_is_written_where_the_version_takes_it(client, http, under):
    sections = f"{API}/meetings/7/sections" if under else f"{API}/meeting_sections"
    items = f"{API}/meetings/7/agenda_items"
    items = items if under else f"{API}/meeting_agenda_items"
    http.post(sections, payload={"id": 1})
    http.delete(f"{sections}/1", status=204)
    http.post(items, payload={"id": 2})
    http.patch(f"{items}/2", payload={"id": 2})
    http.delete(f"{items}/2", status=204)
    await client.create_meeting_section({"title": "x"}, under)
    await client.delete_meeting_section(1, under)
    await client.create_meeting_agenda_item({"title": "x"}, under)
    current = {"id": 2, "lockVersion": 1}
    await client.update_meeting_agenda_item(current, {"title": "y"}, under)
    await client.delete_meeting_agenda_item(2, under)
    assert _calls(http)[3][2]["json"] == {"title": "y", "lockVersion": 1}

    http.get(f"{API}/meetings/7/sections/1", payload={"id": 1})
    http.get(f"{API}/meetings/7/agenda_items/2", payload={"id": 2})
    http.post(f"{API}/meeting_outcomes", payload={"id": 3})
    assert (await client.get_meeting_section(7, 1))["id"] == 1
    assert (await client.get_meeting_agenda_item(7, 2))["id"] == 2
    assert (await client.create_meeting_outcome({"kind": "decision"}))["id"] == 3


# --- request bodies ---------------------------------------------------------------


async def test_create_work_package_payload(client, http):
    # OpenProject's form returns its payload under _embedded.payload; the client
    # reads form["payload"], so the form answer is currently ignored and the
    # client's own payload is sent (one extra request per create). Pinned here
    # as current behaviour; revisit with the service layer (#43).
    http.post(
        f"{API}/work_packages/form",
        payload={"_embedded": {"payload": {"ignored": True}}},
    )
    http.post(f"{API}/work_packages", payload={"id": 99}, status=201)
    result = await client.create_work_package(
        {
            "project": 5,
            "type": 1,
            "subject": "S",
            "description": "D",
            "priority_id": 8,
            "assignee_id": 3,
            "version_id": 2,
            "parent_id": 40,
            "startDate": "2026-01-01",
            "dueDate": "2026-01-31",
            "customField4": "text",
            "customField7": {"href": "/api/v3/custom_options/12"},
        }
    )
    assert result == {"id": 99}
    (_, form_url, form_kwargs), (_, create_url, create_kwargs) = _calls(http, "POST")
    assert form_url == f"{API}/work_packages/form"
    assert form_kwargs["json"] == {
        "_links": {
            "project": {"href": "/api/v3/projects/5"},
            "type": {"href": "/api/v3/types/1"},
        },
        "subject": "S",
    }
    assert create_url == f"{API}/work_packages"
    assert create_kwargs["json"] == {
        "_links": {
            "project": {"href": "/api/v3/projects/5"},
            "type": {"href": "/api/v3/types/1"},
            "priority": {"href": "/api/v3/priorities/8"},
            "assignee": {"href": "/api/v3/users/3"},
            "version": {"href": "/api/v3/versions/2"},
            "parent": {"href": "/api/v3/work_packages/40"},
            "customField7": {"href": "/api/v3/custom_options/12"},
        },
        "subject": "S",
        "lockVersion": 0,
        "description": {"raw": "D"},
        "startDate": "2026-01-01",
        "dueDate": "2026-01-31",
        "customField4": "text",
    }


async def test_update_work_package_clears_send_null(client, http):
    """update_work_package's clear=[...] data: every emptied field goes over
    the wire as the API's null (#142); before, a None assignee was sent as
    /api/v3/users/None."""
    http.patch(f"{API}/work_packages/7", payload={"id": 7})
    await client.update_work_package(
        7,
        {
            "assignee_id": None,
            "parent_id": None,
            "version_id": None,
            "startDate": None,
            "dueDate": None,
            "description": None,
        },
        current={"id": 7, "lockVersion": 4},
    )
    ((method, url, kwargs),) = _calls(http)
    assert (method, url) == ("PATCH", f"{API}/work_packages/7")
    assert kwargs["json"] == {
        "_links": {
            "assignee": {"href": None},
            "version": {"href": None},
            "parent": {"href": None},
        },
        "description": {"raw": ""},
        "startDate": None,
        "dueDate": None,
        "lockVersion": 4,
    }


async def test_update_work_package_sets_assignee_parent_and_version(client, http):
    http.patch(f"{API}/work_packages/7", payload={"id": 7})
    await client.update_work_package(
        7,
        {"assignee_id": 3, "parent_id": 40, "version_id": 2},
        current={"id": 7, "lockVersion": 4},
    )
    ((_, _, kwargs),) = _calls(http)
    assert kwargs["json"] == {
        "_links": {
            "assignee": {"href": "/api/v3/users/3"},
            "version": {"href": "/api/v3/versions/2"},
            "parent": {"href": "/api/v3/work_packages/40"},
        },
        "lockVersion": 4,
    }


async def test_create_time_entry_payload(client, http):
    http.post(f"{API}/time_entries", payload={"id": 1}, status=201)
    await client.create_time_entry(
        {
            "work_package_id": 7,
            "hours": 1.5,
            "spent_on": "2026-09-01",
            "comment": "c",
            "activity_id": 3,
            "user_id": 4,
        }
    )
    ((_, _, kwargs),) = _calls(http)
    assert kwargs["json"] == {
        "_links": {
            "workPackage": {"href": "/api/v3/work_packages/7"},
            "activity": {"href": "/api/v3/time_entries/activities/3"},
            "user": {"href": "/api/v3/users/4"},
        },
        "hours": "PT1.5H",
        "spentOn": "2026-09-01",
        "comment": {"raw": "c"},
    }


@pytest.mark.parametrize("internal", [False, True])
async def test_add_comment_payload(client, http, internal):
    http.post(f"{API}/work_packages/7/activities", payload={"id": 1}, status=201)
    await client.add_work_package_comment(7, "**hi**", internal=internal)
    ((_, _, kwargs),) = _calls(http)
    expected = {"comment": {"format": "markdown", "raw": "**hi**"}}
    if internal:
        expected["internal"] = True
    assert kwargs["json"] == expected


async def test_update_comment_payload(client, http):
    """The text as a plain string, unlike a new comment's (#59)."""
    url = f"{API}/activities/9"
    http.get(url, payload={"id": 9})
    assert await client.get_activity(9) == {"id": 9}
    http.patch(url, payload={"id": 9})
    await client.update_work_package_comment(9, "**hi**")
    assert _calls(http)[-1][2]["json"] == {"comment": "**hi**"}


async def test_create_project_payload(client, http):
    http.post(f"{API}/projects", payload={"id": 1}, status=201)
    await client.create_project(
        {
            "name": "N",
            "identifier": "n",
            "description": "D",
            "public": False,
            "parent_id": 3,
            # Not sent: it was sent in the wrong shape and is no longer a tool
            # parameter (#144).
            "status": "on_track",
        }
    )
    ((_, _, kwargs),) = _calls(http)
    assert kwargs["json"] == {
        "name": "N",
        "identifier": "n",
        "description": {"raw": "D"},
        "public": False,
        "_links": {"parent": {"href": "/api/v3/projects/3"}},
    }


@pytest.mark.parametrize(
    "data,principal,roles",
    [
        (
            {"project_id": 5, "user_id": 3, "role_ids": [1, 2]},
            "/api/v3/users/3",
            ["/api/v3/roles/1", "/api/v3/roles/2"],
        ),
        (
            {"project_id": 5, "group_id": 9, "role_id": 4},
            "/api/v3/groups/9",
            ["/api/v3/roles/4"],
        ),
    ],
)
async def test_create_membership_payload(client, http, data, principal, roles):
    http.post(f"{API}/memberships", payload={"id": 1}, status=201)
    await client.create_membership(data)
    ((_, _, kwargs),) = _calls(http)
    links = kwargs["json"]["_links"]
    assert links["project"] == {"href": "/api/v3/projects/5"}
    assert links["principal"] == {"href": principal}
    assert [r["href"] for r in links["roles"]] == roles


async def test_create_relation(client, http):
    http.post(f"{API}/work_packages/2/relations", payload={"id": 1}, status=201)
    await client.create_work_package_relation(
        {"from_id": 2, "to_id": 1, "type": "follows", "lag": 3}
    )
    ((_, url, kwargs),) = _calls(http)
    assert url == f"{API}/work_packages/2/relations"
    assert kwargs["json"] == {
        "_links": {"to": {"href": "/api/v3/work_packages/1"}},
        "type": "follows",
        "lag": 3,
    }
    with pytest.raises(ValueError):
        await client.create_work_package_relation({"to_id": 1})


async def test_relation_candidates_send_the_type_query_and_page(client, http):
    """GET /work_packages/{id}/available_relation_candidates (#241): the
    type, the query (spaces and "#" encoded) and OpenProject's page number
    and size; a collection without ``_embedded`` is normalized."""
    http.get(
        re.compile(
            rf"{re.escape(API)}/work_packages/7/available_relation_candidates.*"
        ),
        payload={"_type": "WorkPackageCollection", "total": 0, "count": 0},
    )
    result = await client.list_relation_candidates(
        7, "follows", query="#12 bench", offset=2, page_size=20
    )
    assert result["_embedded"] == {"elements": []}
    ((_, url, _),) = _calls(http)
    assert urlsplit(url).path == "/api/v3/work_packages/7/available_relation_candidates"
    assert "query=%2312" in url  # not a fragment
    assert _query(url) == {
        "type": "follows",
        "query": "#12 bench",
        "offset": "2",
        "pageSize": "20",
    }


async def test_relation_candidates_without_query_or_page(client, http):
    http.get(
        re.compile(
            rf"{re.escape(API)}/work_packages/7/available_relation_candidates.*"
        ),
        payload={"_type": "WorkPackageCollection", "_embedded": {"elements": []}},
    )
    await client.list_relation_candidates(7, "relates")
    ((_, url, _),) = _calls(http)
    assert _query(url) == {"type": "relates"}


async def test_a_work_package_schema_is_read_by_project_and_type(client, http):
    http.get(f"{API}/work_packages/schemas/3-1", payload={"_type": "Schema"})
    assert await client.get_work_package_schema(3, 1) == {"_type": "Schema"}


async def test_watchers_are_a_normalized_collection(client, http):
    """GET /work_packages/{id}/watchers (#53) has no paging."""
    http.get(f"{API}/work_packages/7/watchers", payload={"total": 0, "count": 0})
    result = await client.list_work_package_watchers(7)
    assert result["_embedded"] == {"elements": []}


async def test_file_links_are_read_whole(client, http):
    """GET /work_packages/{id}/file_links (#707); a page size of 0 only
    counts, without asking the storages."""
    url = f"{API}/work_packages/7/file_links"
    http.get(f"{url}?offset=1&pageSize=1000", payload={"total": 0, "count": 0})
    result = await client.list_file_links(7)
    assert result["_embedded"] == {"elements": []}
    http.get(f"{url}?pageSize=0", payload={"total": 4, "count": 0})
    assert await client.count_file_links(7) == 4
    http.get(f"{API}/storages/3", payload={"id": 3, "name": "Drawings"})
    assert (await client.get_storage(3))["name"] == "Drawings"


@pytest.mark.parametrize(
    "arguments, query",
    [
        ({"offset": 2, "page_size": 20}, {"offset": "2", "pageSize": "20"}),
        ({}, {}),
    ],
)
async def test_available_watchers_send_the_page(client, http, arguments, query):
    path = "/work_packages/7/available_watchers"
    http.get(re.compile(rf"{re.escape(API + path)}.*"), payload={"total": 0})
    result = await client.list_available_watchers(7, **arguments)
    assert result["_embedded"] == {"elements": []}
    ((_, url, _),) = _calls(http)
    assert urlsplit(url).path == f"/api/v3{path}"
    assert _query(url) == query


@pytest.mark.parametrize("filters", [None, '[{"project_id": {}}]'])
async def test_saved_queries_and_their_views(client, http, filters):
    """GET /queries (#54) has no paging; GET /views is read page by page."""
    http.get(
        re.compile(rf"{re.escape(API)}/(queries|views).*"), payload={}, repeat=True
    )
    assert (await client.list_queries(filters))["_embedded"] == {"elements": []}
    assert (await client.list_views(filters))["_embedded"] == {"elements": []}
    sent = {} if filters is None else {"filters": filters}
    (_, queries, _), (_, views, _) = _calls(http)
    assert _query(queries) == sent
    assert _query(views) == sent | {"offset": "1", "pageSize": "100"}


async def test_a_saved_query_runs_with_the_page(client, http):
    http.get(f"{API}/queries/7?offset=2&pageSize=20", payload={"id": 7})
    assert await client.run_query(7, offset=2, page_size=20) == {"id": 7}


async def test_a_watcher_is_sent_as_a_user_link(client, http):
    """The payload of the work package's addWatcher link (#53)."""
    url = f"{API}/work_packages/7/watchers"
    http.post(url, status=201, payload={"id": 9, "name": "Ada"})
    assert (await client.add_work_package_watcher(7, 9))["id"] == 9
    ((_, _, kwargs),) = _calls(http)
    assert kwargs["json"] == {"user": {"href": "/api/v3/users/9"}}


async def test_notifications_send_the_query(client, http):
    """GET /notifications (#55): the filters, the order and the page."""
    http.get(re.compile(rf"{re.escape(API)}/notifications.*"), payload={"total": 0})
    result = await client.get_notifications(
        filters="[]", sort_by='[["id", "desc"]]', offset=2, page_size=20
    )
    assert result["_embedded"] == {"elements": []}
    ((_, url, _),) = _calls(http)
    assert _query(url) == {
        "filters": "[]",
        "sortBy": '[["id", "desc"]]',
        "offset": "2",
        "pageSize": "20",
    }


async def test_notifications_without_a_query(client, http):
    http.get(f"{API}/notifications", payload={"total": 0})
    assert (await client.get_notifications())["total"] == 0


@pytest.mark.parametrize("read, action", [(True, "read_ian"), (False, "unread_ian")])
async def test_marking_notifications_sends_the_filters(client, http, read, action):
    """The filters say which: without them OpenProject would change them all."""
    http.post(re.compile(rf"{re.escape(API)}/notifications/.*"), status=204)
    mark = client.mark_notifications_read if read else client.mark_notifications_unread
    filters = '[{"id": {"operator": "=", "values": ["5"]}}]'
    assert await mark(filters) is True
    ((method, url, _),) = _calls(http)
    assert method == "POST"
    assert urlsplit(url).path == f"/api/v3/notifications/{action}"
    assert _query(url) == {"filters": filters}


@pytest.mark.parametrize(
    "call,path",
    [
        (lambda c: c.delete_work_package(1), "/work_packages/1"),
        (lambda c: c.delete_project(1), "/projects/1"),
        (lambda c: c.delete_time_entry(1), "/time_entries/1"),
        (lambda c: c.delete_membership(1), "/memberships/1"),
        (lambda c: c.delete_work_package_relation(1), "/relations/1"),
        (lambda c: c.delete_news(1), "/news/1"),
        (lambda c: c.delete_attachment(1), "/attachments/1"),
        (
            lambda c: c.remove_work_package_watcher(1, 9),
            "/work_packages/1/watchers/9",
        ),
    ],
)
async def test_deletes_return_true(client, http, call, path):
    http.delete(f"{API}{path}", status=204, body="")
    assert await call(client) is True
    ((method, url, _),) = _calls(http)
    assert (method, url) == ("DELETE", f"{API}{path}")


# --- attachments (own request code) -------------------------------------------------


META = {"id": 5, "fileName": "report.pdf", "contentType": "application/pdf"}


async def test_a_work_packages_attachments_are_a_normalized_collection(client, http):
    """The gateway returns a typed collection (#479): one without
    ``_embedded`` has an empty elements list, as every other collection."""
    http.get(
        f"{API}/work_packages/7/attachments",
        payload={"_type": "Collection", "total": 0, "count": 0},
    )
    result = await client.list_work_package_attachments(7)
    assert result["_embedded"] == {"elements": []}


async def test_download_direct(client, http):
    http.get(f"{API}/attachments/5", payload=META)
    http.get(f"{API}/attachments/5/content", body=b"%PDF-1.7", status=200)
    result = await client.download_attachment(5)
    assert result == {
        "content": b"%PDF-1.7",
        "file_name": "report.pdf",
        "content_type": "application/pdf",
    }


async def test_download_of_an_empty_file(client, http):
    """A file's content isn't a JSON read: an empty one is downloaded as such."""
    http.get(f"{API}/attachments/5", payload=META)
    http.get(f"{API}/attachments/5/content", body=b"", status=200)
    result = await client.download_attachment(5)
    assert result["content"] == b""


async def test_download_follows_redirect_without_credentials(client, http):
    storage = "https://storage.example/bucket/report.pdf?sig=abc"
    http.get(f"{API}/attachments/5", payload=META)
    http.get(f"{API}/attachments/5/content", status=302, headers={"Location": storage})
    http.get(storage, body=b"bytes")
    result = await client.download_attachment(5)
    assert result["content"] == b"bytes"
    content_call = [c for c in _calls(http) if c[1].endswith("/content")][0]
    storage_call = [
        c for c in _calls(http) if c[1].startswith("https://storage.example")
    ][0]
    assert content_call[2]["allow_redirects"] is False
    assert "Authorization" in content_call[2]["headers"]
    assert "headers" not in storage_call[2]  # no API credentials sent to storage


# The content redirect (#421, decided on the issue): a relative Location is
# resolved against the URL that answered with it, and the API key goes only
# to OpenProject's origin (scheme, host and port of OPENPROJECT_URL).
STORAGE = "https://storage.example"
PRESIGNED = f"{STORAGE}/bucket/report.pdf?X-Amz-Signature=s3cr3t&X-Amz-Expires=60"


def _sent_key(http, url):
    """Whether the request to ``url`` carried the API key."""
    (kwargs,) = [c[2] for c in _calls(http) if c[1] == str(normalize_url(url))]
    assert kwargs["allow_redirects"] is False  # every hop is followed by hand
    return "Authorization" in (kwargs.get("headers") or {})


@pytest.mark.parametrize(
    "location,target",
    [
        ("/attachments/files/5", f"{BASE}/attachments/files/5"),
        ("files/5?v=2", f"{API}/attachments/5/files/5?v=2"),
        ("../5/file", f"{API}/attachments/5/file"),
        ("//op.test/storage/5", f"{BASE}/storage/5"),
    ],
)
async def test_download_resolves_a_relative_redirect(client, http, location, target):
    """A Location without a scheme or host used to fail; it is resolved
    against the request's URL, which is OpenProject's: the key goes along."""
    http.get(f"{API}/attachments/5", payload=META)
    http.get(f"{API}/attachments/5/content", status=302, headers={"Location": location})
    http.get(target, body=b"bytes")
    result = await client.download_attachment(5)
    assert result["content"] == b"bytes"
    assert _sent_key(http, target)


@pytest.mark.parametrize(
    "target,same_origin",
    [
        (f"{BASE}/files/5", True),
        ("https://OP.test:443/files/5", True),  # the default port, any case
        ("http://op.test/files/5", False),  # another scheme
        ("https://op.test:8443/files/5", False),  # another port
        ("https://files.op.test/5", False),  # another host, even a subdomain
        (PRESIGNED, False),
    ],
)
async def test_download_sends_the_key_only_to_openprojects_origin(
    client, http, target, same_origin
):
    http.get(f"{API}/attachments/5", payload=META)
    http.get(f"{API}/attachments/5/content", status=307, headers={"Location": target})
    http.get(target, body=b"bytes")
    assert (await client.download_attachment(5))["content"] == b"bytes"
    assert _sent_key(http, f"{API}/attachments/5/content")
    assert _sent_key(http, target) is same_origin


async def test_download_follows_a_chain_and_drops_the_key_off_origin(client, http):
    """Same origin, then a storage, then a relative hop on the storage: the
    key goes to the first hop only, and the relative one resolves against
    the storage's URL."""
    hop = f"{BASE}/attachments/files/5"
    moved = f"{STORAGE}/bucket/moved.pdf?X-Amz-Signature=other"
    http.get(f"{API}/attachments/5", payload=META)
    http.get(f"{API}/attachments/5/content", status=302, headers={"Location": hop})
    http.get(hop, status=303, headers={"Location": PRESIGNED})
    http.get(
        PRESIGNED, status=301, headers={"Location": "moved.pdf?X-Amz-Signature=other"}
    )
    http.get(moved, body=b"bytes")
    assert (await client.download_attachment(5))["content"] == b"bytes"
    assert _sent_key(http, hop)
    assert not _sent_key(http, PRESIGNED)
    assert not _sent_key(http, moved)


async def test_download_back_on_openprojects_origin_gets_no_key(client, http):
    """OpenProject, then a storage, then OpenProject again: once a redirect
    leaves OpenProject's origin, no later hop gets the key, not even one that
    comes back to it (as aiohttp, requests and the Fetch standard do), since
    the storage chose where it leads."""
    back = f"{BASE}/attachments/files/5?from=storage"
    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content", status=302, headers={"Location": PRESIGNED}
    )
    http.get(PRESIGNED, status=302, headers={"Location": back})
    http.get(back, body=b"bytes")
    assert (await client.download_attachment(5))["content"] == b"bytes"
    assert _sent_key(http, f"{API}/attachments/5/content")
    assert not _sent_key(http, PRESIGNED)
    assert not _sent_key(http, back)


async def test_download_stops_after_ten_redirects(client, http):
    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content", status=302, headers={"Location": PRESIGNED}
    )
    http.get(PRESIGNED, status=302, headers={"Location": PRESIGNED}, repeat=True)
    with pytest.raises(TransportError) as exc:
        await client.download_attachment(5)
    assert str(exc.value) == (
        "Too many redirects downloading attachment #5: more than 10, the last "
        f"from {STORAGE}."
    )
    assert category_of(exc.value) == CONNECTION_FAILED


async def test_download_redirects_share_one_time_budget(client, http, monkeypatch):
    """The request to OpenProject has ATTACHMENT_TIMEOUT, and the redirects
    after it share another, as when aiohttp followed them: each hop gets what
    is left, and none is sent once it is used up."""
    from openproject_mcp.api import attachments

    clock = iter([1000.0, 1000.0, 1050.0, 1130.0])
    monkeypatch.setattr(attachments, "monotonic", lambda: next(clock))
    hops = [f"{STORAGE}/hop/{n}?X-Amz-Signature=s3cr3t" for n in range(3)]
    http.get(f"{API}/attachments/5", payload=META)
    http.get(f"{API}/attachments/5/content", status=302, headers={"Location": hops[0]})
    http.get(hops[0], status=302, headers={"Location": hops[1]})
    http.get(hops[1], status=302, headers={"Location": hops[2]})
    with pytest.raises(TransportError) as exc:
        await client.download_attachment(5)
    assert str(exc.value) == (
        "Timed out downloading attachment #5: its redirects took more than "
        f"120 s, the last to {STORAGE}."
    )
    assert category_of(exc.value) == CONNECTION_FAILED
    timeouts = {
        url: kwargs["timeout"].total
        for _, url, kwargs in _calls(http)
        if "timeout" in kwargs  # the metadata request has the default one
    }
    assert timeouts[f"{API}/attachments/5/content"] == 120
    assert [timeouts[str(normalize_url(hop))] for hop in hops[:2]] == [120, 70]
    assert str(normalize_url(hops[2])) not in timeouts


async def test_a_redirect_that_isnt_followed_is_not_read(client, http):
    """A redirect's body, however large, is never read when the caller
    follows it by hand: only its status and headers are used. Other answers
    are read whole."""
    location = {"Location": PRESIGNED}
    url = f"{API}/attachments/5/content"
    http.get(url, status=302, headers=location, body=b"x" * 100_000)
    response = await client._send("GET", url, allow_redirects=False)
    assert (response.status, response.headers["Location"]) == (302, PRESIGNED)
    assert response.body == b""

    http.get(url, status=404, body=b"gone")
    assert (await client._send("GET", url, allow_redirects=False)).body == b"gone"


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError(),
        aiohttp.ServerDisconnectedError(),
        aiohttp.ClientResponseError(
            aiohttp.RequestInfo(
                URL(PRESIGNED), "GET", CIMultiDictProxy(CIMultiDict()), URL(PRESIGNED)
            ),
            (),
            status=400,
            message="Invalid header token",
        ),
        aiohttp.ConnectionTimeoutError(f"Connection timeout to host {PRESIGNED}"),
        aiohttp.InvalidUrlClientError(PRESIGNED),
    ],
    ids=["timeout", "disconnected", "bad-answer", "connect-timeout", "invalid-url"],
)
async def test_a_network_error_on_a_redirect_names_only_its_origin(
    client, http, caplog, error
):
    """A redirect target is often a presigned URL, whose query is a
    credential: a network error on it names only the scheme and host, and the
    kind of failure, since aiohttp's message may quote the whole URL. Neither
    the error, nor its traceback (aiohttp's exception isn't chained: a
    tracing span that records the tool's exception would show it), nor the
    log has the path or the query."""
    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content", status=302, headers={"Location": PRESIGNED}
    )
    http.get(PRESIGNED, exception=error)
    with caplog.at_level(logging.DEBUG), pytest.raises(TransportError) as exc:
        await client.download_attachment(5)
    assert str(exc.value) == (
        f"Network error accessing {STORAGE}: {type(error).__name__}"
    )
    assert category_of(exc.value) == CONNECTION_FAILED
    assert exc.value.__cause__ is None
    chain = "".join(traceback.format_exception(exc.value))
    for hidden in ("bucket", "X-Amz", "s3cr3t"):
        assert hidden not in str(exc.value)
        assert hidden not in chain
        assert hidden not in caplog.text


async def test_a_network_error_on_openprojects_own_request_names_its_url(client, http):
    """OpenProject's own URLs carry no credential: their network errors keep
    naming the whole URL and aiohttp's reason, as before."""
    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content",
        exception=aiohttp.ClientConnectionError("Connection reset"),
    )
    with pytest.raises(TransportError) as exc:
        await client.download_attachment(5)
    assert str(exc.value) == (
        f"Network error accessing {API}/attachments/5/content: Connection reset"
    )


# A malformed Location (#438). A presigned Location's query is a credential.
# aiohttp refuses an answer whose header holds a NUL, a bare CR or a bare LF
# when it parses it, before op-mcp sees it, and its message quotes the header:
# such an answer, OpenProject's first one included, names only the scheme and
# host that sent it ("Connection failed"). aiohttp accepts other malformed
# values, which op-mcp follows or refuses as any other Location.
SIGNED = "X-Amz-Signature=SECRET"


def _refused(url, header):
    """The error aiohttp raises for an answer from ``url`` it can't parse,
    whose ``header`` line it quotes (its llhttp parser's wording)."""
    return aiohttp.ClientResponseError(
        aiohttp.RequestInfo(URL(url), "GET", CIMultiDictProxy(CIMultiDict()), URL(url)),
        (),
        status=400,
        message=f"Missing expected LF after header value:\n\n  {header!r}\n  ^",
    )


def _assert_hidden(error, caplog, *hidden):
    """None of ``hidden`` is in the error, its traceback or the log."""
    chain = "".join(traceback.format_exception(error))
    for text in ("SECRET", *hidden):
        assert text not in str(error)
        assert text not in chain
        assert text not in caplog.text


async def test_download_names_only_openproject_when_its_answer_is_refused(
    client, http, caplog
):
    """OpenProject's first answer, refused by aiohttp, names only its scheme
    and host: aiohttp's message, its exception and the log would show the
    Location's path and signature."""
    location = f"{STORAGE}/bucket/f.pdf?{SIGNED}\r"
    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content",
        exception=_refused(f"{API}/attachments/5/content", f"Location: {location}"),
    )
    with caplog.at_level(logging.DEBUG), pytest.raises(TransportError) as exc:
        await client.download_attachment(5)
    assert str(exc.value) == f"Network error accessing {BASE}: ClientResponseError"
    assert category_of(exc.value) == CONNECTION_FAILED
    assert exc.value.__cause__ is None
    _assert_hidden(exc.value, caplog, "bucket", "Location")


async def test_download_names_only_the_storage_when_its_answer_is_refused(
    client, http, caplog
):
    """A later hop's answer, refused by aiohttp, names only the scheme and
    host it was sent to, as any network error on a redirect does."""
    location = f"https://other.example/bucket/f.pdf?{SIGNED}\x00"
    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content", status=302, headers={"Location": PRESIGNED}
    )
    http.get(PRESIGNED, exception=_refused(PRESIGNED, f"Location: {location}"))
    with caplog.at_level(logging.DEBUG), pytest.raises(TransportError) as exc:
        await client.download_attachment(5)
    assert str(exc.value) == f"Network error accessing {STORAGE}: ClientResponseError"
    assert category_of(exc.value) == CONNECTION_FAILED
    _assert_hidden(exc.value, caplog, "bucket", "other.example", "s3cr3t")


# What aioresponses answers for a hop it has no answer for.
UNMOCKED = "Network error accessing {}: ClientConnectionError"
CANT_FOLLOW = (
    f"The download of attachment #5 was redirected by {BASE} (HTTP 302) to "
    "an address op-mcp can't follow: not a valid URL, or one with "
    "credentials on OpenProject's own address."
)


@pytest.mark.parametrize(
    "location,expected",
    [
        (f"{STORAGE}/b/f.pdf?{SIGNED}\x01", UNMOCKED.format(STORAGE)),
        (f"{STORAGE}/b/f.pdf?{SIGNED}\x7f", UNMOCKED.format(STORAGE)),
        (f"{STORAGE}/b/f.pdf?{SIGNED}\tx", UNMOCKED.format(STORAGE)),
        (f"{STORAGE}/b/f a.pdf?{SIGNED}", UNMOCKED.format(STORAGE)),
        (
            f"https://storage example/b/f.pdf?{SIGNED}",
            UNMOCKED.format("https://storage?example"),
        ),
        (f"https://[storage.example/b/f.pdf?{SIGNED}", CANT_FOLLOW),
    ],
    ids=["control-char", "del", "tab", "space", "space-in-host", "unclosed-bracket"],
)
async def test_download_with_a_malformed_location_aiohttp_accepts(
    client, http, caplog, location, expected
):
    """A malformed Location aiohttp parses is followed, or refused as a
    Location op-mcp can't follow: either way the error names a scheme and
    host, never the Location's path or signature. Nothing leaves the test:
    the hop isn't mocked, so aioresponses fails it as a network error. (A
    host whose label is empty or too long is
    test_download_redirected_to_a_host_that_cant_be_encoded's, an invalid
    port test_download_to_an_invalid_port_never_shows_the_location's.)"""
    http.get(f"{API}/attachments/5", payload=META)
    http.get(f"{API}/attachments/5/content", status=302, headers={"Location": location})
    with caplog.at_level(logging.DEBUG), pytest.raises(OpenProjectError) as exc:
        await client.download_attachment(5)
    assert str(exc.value) == expected
    _assert_hidden(exc.value, caplog, "/b/f")


# The same over aiohttp's own parser: a server on 127.0.0.1 writes the
# malformed answer byte for byte (aioresponses builds its answers without the
# parser). Every Location points back to it, or to a port of 127.0.0.1 no
# request can reach: nothing leaves loopback, not even a lookup.
FILE_META = b'{"id": 5, "fileName": "f.pdf", "contentType": "application/pdf"}'
CONTENT = "/api/v3/attachments/5/content"


@pytest.fixture
async def raw_openproject():
    """A server on 127.0.0.1 that answers each path in its ``answers``
    (without the request's query) with those raw bytes, and the attachment's
    metadata otherwise; ``url`` is its address. For a path in its ``later``,
    it sends those bytes too, as the rest of the answer, once the client has
    had time to read the first part's headers and wait for the body. It
    closes the connection after answering a path in its ``cut``."""
    answers: dict[str, bytes] = {}
    later: dict[str, bytes] = {}
    cut: set[str] = set()

    async def handle(reader, writer):
        try:
            while True:
                head = await reader.readuntil(b"\r\n\r\n")
                # A write's body is read too: closing with it unread would
                # reset the connection before the client reads the answer.
                if length := re.search(rb"(?i)\r\ncontent-length: *(\d+)", head):
                    await reader.readexactly(int(length[1]))
                path = head.split(b" ")[1].decode().partition("?")[0]
                answer = answers.get(path)
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                    b"Content-Length: %d\r\n\r\n%s" % (len(FILE_META), FILE_META)
                    if answer is None
                    else answer
                )
                await writer.drain()
                if rest := later.get(path):
                    # Client and server share one event loop: the client reads
                    # the headers in its next steps, long before this sleep.
                    await asyncio.sleep(0.05)
                    writer.write(rest)
                    await writer.drain()
                if path in cut:
                    break
        except asyncio.IncompleteReadError, ConnectionError:
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        yield SimpleNamespace(
            url=f"http://127.0.0.1:{port}", answers=answers, later=later, cut=cut
        )
    finally:
        server.close()
        await server.wait_closed()


def _redirect(location: bytes) -> bytes:
    return b"HTTP/1.1 302 Found\r\nLocation: %s\r\nContent-Length: 0\r\n\r\n" % location


async def _error_from(server, caplog, call):
    """The error ``call(client)`` raises against ``server``."""
    async with OpenProjectClient(server.url, "key") as op:
        with caplog.at_level(logging.DEBUG), pytest.raises(OpenProjectError) as exc:
            await call(op)
    return exc.value


async def _download_from(server, caplog):
    """The error download_attachment raises against ``server``."""
    return await _error_from(server, caplog, lambda op: op.download_attachment(5))


@pytest.mark.parametrize(
    "garbage", [b"\x00", b"\r", b"\n"], ids=["nul", "bare-cr", "bare-lf"]
)
@pytest.mark.parametrize("hop", ["first", "later"])
async def test_download_over_aiohttps_parser_never_shows_the_location(
    raw_openproject, caplog, garbage, hop
):
    """aiohttp's parser refuses the answer, and its message quotes the
    Location (or, after a bare LF, the line that follows): the error names
    only the scheme and host that sent it, on OpenProject's first answer
    (#438) and on a later hop."""
    location = f"{raw_openproject.url}/bucket/f.pdf?{SIGNED}".encode()
    if hop == "first":
        raw_openproject.answers[CONTENT] = _redirect(location + garbage + b"x")
    else:
        raw_openproject.answers[CONTENT] = _redirect(b"/hop")
        raw_openproject.answers["/hop"] = _redirect(location + garbage + b"x")
    error = await _download_from(raw_openproject, caplog)
    assert str(error) == (
        f"Network error accessing {raw_openproject.url}: ClientResponseError"
    )
    assert category_of(error) == CONNECTION_FAILED
    assert error.__cause__ is None
    _assert_hidden(error, caplog, "bucket")


@pytest.mark.parametrize("hop", ["first", "later"])
async def test_download_cut_off_in_its_headers_never_shows_the_location(
    raw_openproject, caplog, hop
):
    """An answer cut off before the end of its headers: aiohttp's parser, C
    or pure-Python, hands the part it parsed, every header quoted, to
    ServerDisconnectedError as its message. The error names only the scheme
    and host that sent it, on OpenProject's first answer (#438) and on a
    later hop."""
    location = f"{raw_openproject.url}/bucket/f.pdf?{SIGNED}".encode()
    cut_off = b"HTTP/1.1 302 Found\r\nLocation: %s\r\n" % location
    if hop == "first":
        raw_openproject.answers[CONTENT] = cut_off
        raw_openproject.cut.add(CONTENT)
    else:
        raw_openproject.answers[CONTENT] = _redirect(b"/hop")
        raw_openproject.answers["/hop"] = cut_off
        raw_openproject.cut.add("/hop")
    error = await _download_from(raw_openproject, caplog)
    assert str(error) == (
        f"Network error accessing {raw_openproject.url}: ServerDisconnectedError"
    )
    assert category_of(error) == CONNECTION_FAILED
    assert error.__cause__ is None
    _assert_hidden(error, caplog, "bucket")


async def test_download_names_only_openproject_when_its_answer_is_cut_off(
    client, http, caplog
):
    """What aiohttp's parser raises for OpenProject's first answer cut off
    in its headers: a ServerDisconnectedError whose message is the parsed
    part, not a str. The error names only OpenProject's scheme and host, and
    doesn't chain aiohttp's exception."""
    partial = SimpleNamespace(
        code=302, headers={"Location": f"{STORAGE}/bucket/f.pdf?{SIGNED}"}
    )
    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content",
        exception=aiohttp.ServerDisconnectedError(partial),
    )
    with caplog.at_level(logging.DEBUG), pytest.raises(TransportError) as exc:
        await client.download_attachment(5)
    assert str(exc.value) == (
        f"Network error accessing {BASE}: ServerDisconnectedError"
    )
    assert category_of(exc.value) == CONNECTION_FAILED
    assert exc.value.__cause__ is None
    _assert_hidden(exc.value, caplog, "bucket", "Location")


async def test_a_plain_disconnect_on_openprojects_own_request_names_its_url(
    client, http
):
    """A disconnect with no partial answer quotes nothing of an answer: it
    keeps naming the whole URL and aiohttp's reason, and chains its
    exception."""
    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content", exception=aiohttp.ServerDisconnectedError()
    )
    with pytest.raises(TransportError) as exc:
        await client.download_attachment(5)
    assert str(exc.value) == (
        f"Network error accessing {API}/attachments/5/content: Server disconnected"
    )
    assert isinstance(exc.value.__cause__, aiohttp.ServerDisconnectedError)


@pytest.mark.parametrize("port", ["99999", "port"])
async def test_download_to_an_invalid_port_never_shows_the_location(
    raw_openproject, caplog, port
):
    """aiohttp parses a Location with an invalid port, and refuses to send
    the request to it: the error names only that scheme, host and port."""
    location = f"http://127.0.0.1:{port}/bucket/f.pdf?{SIGNED}"
    raw_openproject.answers[CONTENT] = _redirect(location.encode())
    error = await _download_from(raw_openproject, caplog)
    assert str(error) == (
        f"Network error accessing http://127.0.0.1:{port}: InvalidUrlClientError"
    )
    assert category_of(error) == CONNECTION_FAILED
    _assert_hidden(error, caplog, "bucket")


# Any request's answer refused by aiohttp's parser, or cut off in its headers
# (#445): aiohttp's message quotes the headers, here a session cookie and a
# secret header. The error names the URL without its query and gives only the
# kind of failure; the log gives only that kind, and aiohttp's exception isn't
# chained. Fictional values throughout.
COOKIE = b"Set-Cookie: _open_project_session=COOKIE-SECRET; path=/; HttpOnly"
TOKEN = b"X-Session-Token: TOKEN-SECRET"
HEADERS_HIDDEN = ("COOKIE-SECRET", "TOKEN-SECRET", "_open_project_session")
SEARCHED = "Apollo"  # a query's value, which a refused answer's error drops
CALLS = {
    "get": (lambda op: op.get_project(7), "/api/v3/projects/7"),
    "get-with-query": (
        lambda op: op.get_projects(
            filters=json.dumps(
                [{"name_and_identifier": {"operator": "~", "values": [SEARCHED]}}]
            )
        ),
        "/api/v3/projects",
    ),
    "write": (
        lambda op: op.create_news(
            {"project": 7, "title": "T", "summary": "S", "description": "D"}
        ),
        "/api/v3/news",
    ),
}


@pytest.mark.parametrize(
    "garbage", [b"\x00", b"\r", b"\n"], ids=["nul", "bare-cr", "bare-lf"]
)
@pytest.mark.parametrize("call", CALLS)
async def test_a_refused_answer_never_shows_its_headers(
    raw_openproject, caplog, garbage, call
):
    """aiohttp's parser refuses an answer with a NUL, a bare CR or a bare LF
    in a header, and its message quotes that header: on any request, the
    error names only the URL without its query, and the kind of failure."""
    run, path = CALLS[call]
    raw_openproject.answers[path] = (
        b"HTTP/1.1 200 OK\r\n%s\r\n%s%sx\r\n%s\r\nContent-Length: 0\r\n\r\n"
        % (TOKEN, COOKIE, garbage, TOKEN)
    )
    error = await _error_from(raw_openproject, caplog, run)
    assert str(error) == (
        f"Network error accessing {raw_openproject.url}{path}: ClientResponseError"
    )
    assert category_of(error) == CONNECTION_FAILED
    assert error.__cause__ is None
    assert "Network error: ClientResponseError" in caplog.text
    _assert_hidden(error, caplog, *HEADERS_HIDDEN)
    assert SEARCHED not in "".join(traceback.format_exception(error))


@pytest.mark.parametrize("call", CALLS)
async def test_an_answer_cut_off_in_its_headers_never_shows_them(
    raw_openproject, caplog, call
):
    """aiohttp's parser, C or pure-Python, hands the part it parsed of an
    answer cut off in its headers, every header quoted, to
    ServerDisconnectedError as its message: on any request, the error names
    only the URL without its query, and the kind of failure."""
    run, path = CALLS[call]
    raw_openproject.answers[path] = b"HTTP/1.1 200 OK\r\n%s\r\n%s\r\n" % (
        TOKEN,
        COOKIE,
    )
    raw_openproject.cut.add(path)
    error = await _error_from(raw_openproject, caplog, run)
    assert str(error) == (
        f"Network error accessing {raw_openproject.url}{path}: ServerDisconnectedError"
    )
    assert category_of(error) == CONNECTION_FAILED
    assert error.__cause__ is None
    assert "Network error: ServerDisconnectedError" in caplog.text
    _assert_hidden(error, caplog, *HEADERS_HIDDEN)
    assert SEARCHED not in "".join(traceback.format_exception(error))


@pytest.mark.parametrize("call", ["get", "write"])
async def test_a_plain_disconnect_keeps_its_reason(raw_openproject, caplog, call):
    """A connection closed before any answer quotes nothing of one: the
    error keeps naming the whole URL and aiohttp's reason, and chains its
    exception."""
    run, path = CALLS[call]
    raw_openproject.answers[path] = b""
    raw_openproject.cut.add(path)
    error = await _error_from(raw_openproject, caplog, run)
    assert str(error) == (
        f"Network error accessing {raw_openproject.url}{path}: Server disconnected"
    )
    assert category_of(error) == CONNECTION_FAILED
    assert isinstance(error.__cause__, aiohttp.ServerDisconnectedError)
    assert "Network error: Server disconnected" in caplog.text


@pytest.mark.parametrize("call", ["get-with-query", "write"])
async def test_a_proxys_refusal_keeps_its_status_and_reason(
    raw_openproject, caplog, call
):
    """A proxy that refuses the CONNECT of an HTTPS request, here with a 407
    for wrong credentials, answers in a form aiohttp parses: its message is
    only the status, the proxy's reason and the proxy's URL, never header
    bytes. The error keeps them, like other network errors, but not the
    proxy's credentials, which aiohttp's exception quotes, so it isn't
    chained (#282). The loopback server is the proxy: OpenProject's host is
    never looked up."""
    run, path = CALLS[call]
    raw_openproject.answers["op.example.test:443"] = (
        b"HTTP/1.1 407 Proxy Authentication Required\r\n"
        b'Proxy-Authenticate: Basic realm="proxy"\r\nContent-Length: 0\r\n\r\n'
    )
    proxy = raw_openproject.url.replace("http://", "http://proxy-user:PROXY-PW@")
    async with OpenProjectClient("https://op.example.test", "key", proxy=proxy) as op:
        with caplog.at_level(logging.DEBUG), pytest.raises(OpenProjectError) as exc:
            await run(op)
    error = exc.value
    assert str(error).startswith(
        f"Network error accessing https://op.example.test{path}"
    )
    assert str(error).endswith(
        f": 407, message='Proxy Authentication Required', url='{raw_openproject.url}'"
    )
    assert category_of(error) == CONNECTION_FAILED
    assert error.__cause__ is None
    assert "Network error: 407, message='Proxy Authentication Required'" in (
        caplog.text
    )
    _assert_hidden(error, caplog, "PROXY-PW", "proxy-user")


# A redirect aiohttp refuses to follow is a refused answer too (#445): its
# message quotes the Location whole, a header of the answer, query included.
LOCATION_HIDDEN = ("LOC-SECRET", "token=", "files.example.test")


@pytest.mark.parametrize(
    "location,kind",
    [
        (
            b"ftp://files.example.test/x?token=LOC-SECRET",
            "NonHttpUrlRedirectClientError",
        ),
        (b"http://[::1/x?token=LOC-SECRET", "InvalidUrlRedirectClientError"),
    ],
    ids=["not-http", "not-a-url"],
)
@pytest.mark.parametrize("call", ["get-with-query", "write"])
async def test_a_redirect_aiohttp_wont_follow_never_shows_its_location(
    raw_openproject, caplog, location, kind, call
):
    """aiohttp refuses to follow a redirect to a Location that isn't an
    HTTP URL, or isn't a valid URL, and its message quotes that Location:
    on any request, the error names only the URL without its query, and the
    kind of failure."""
    run, path = CALLS[call]
    raw_openproject.answers[path] = _redirect(location)
    error = await _error_from(raw_openproject, caplog, run)
    assert str(error) == f"Network error accessing {raw_openproject.url}{path}: {kind}"
    assert category_of(error) == CONNECTION_FAILED
    assert error.__cause__ is None
    assert f"Network error: {kind}" in caplog.text
    _assert_hidden(error, caplog, *LOCATION_HIDDEN, "[::1")
    assert SEARCHED not in "".join(traceback.format_exception(error))


@pytest.mark.parametrize(
    "host",
    ["a" * 64 + ".example.test", "a..example.test"],
    ids=["label-too-long", "empty-label"],
)
@pytest.mark.parametrize("call", CALLS)
async def test_a_redirect_to_a_host_that_cant_be_encoded(
    raw_openproject, caplog, host, call
):
    """aiohttp follows a redirect to a host yarl accepts but the resolver's
    IDNA codec refuses, and getaddrinfo fails with a UnicodeEncodeError that
    aiohttp doesn't wrap: it used to read "Internal error" with the codec's
    message and no address. It is a redirect op-mcp can't follow, named like
    one aiohttp refuses. The codec fails before any lookup: nothing leaves
    loopback."""
    run, path = CALLS[call]
    raw_openproject.answers[path] = _redirect(
        f"http://{host}/x?token=LOC-SECRET".encode()
    )
    error = await _error_from(raw_openproject, caplog, run)
    assert str(error) == (
        f"Network error accessing {raw_openproject.url}{path}: UnicodeEncodeError"
    )
    assert category_of(error) == CONNECTION_FAILED
    assert error.__cause__ is None
    assert "Network error: UnicodeEncodeError" in caplog.text
    _assert_hidden(error, caplog, *LOCATION_HIDDEN, host)
    assert SEARCHED not in "".join(traceback.format_exception(error))


# A redirect aiohttp follows to OpenProject's own origin with credentials in
# its Location (#454): aiohttp keeps the request's Authorization header there
# and raises a bare ValueError, which used to read "Internal error". It is a
# redirect op-mcp won't follow: the error names the URL without its query,
# with op-mcp's reason, and neither the Location's credentials nor its query.
CREDENTIALS_HIDDEN = ("SECRET-PW", "redirect-user", "token=", "LOC-SECRET")


def _redirect_with_credentials(server) -> bytes:
    """A redirect back to ``server``, with credentials and a token."""
    origin = server.url.replace("http://", "http://redirect-user:SECRET-PW@")
    return _redirect(f"{origin}/api/v3/projects/8?token=LOC-SECRET".encode())


@pytest.mark.parametrize("call", CALLS)
async def test_a_redirect_with_credentials_to_openproject_is_not_followed(
    raw_openproject, caplog, call
):
    """A get, a list or a write redirected to OpenProject's own origin with
    credentials: "Connection failed", naming the URL without its query."""
    run, path = CALLS[call]
    raw_openproject.answers[path] = _redirect_with_credentials(raw_openproject)
    error = await _error_from(raw_openproject, caplog, run)
    assert str(error) == (
        f"Network error accessing {raw_openproject.url}{path}: the server "
        "redirected to an address with credentials, which op-mcp won't follow"
    )
    assert category_of(error) == CONNECTION_FAILED
    assert error.__cause__ is None
    assert "Network error: redirect to an address with credentials" in caplog.text
    _assert_hidden(error, caplog, *CREDENTIALS_HIDDEN)
    assert SEARCHED not in "".join(traceback.format_exception(error))


async def test_aiohttps_error_for_a_redirect_with_credentials(raw_openproject):
    """aiohttp's own ValueError for that redirect, whose message _send
    matches whole: an aiohttp that words it differently fails here."""
    raw_openproject.answers["/x"] = _redirect_with_credentials(raw_openproject)
    async with aiohttp.ClientSession() as session:
        with pytest.raises(ValueError) as exc:
            await session.get(
                f"{raw_openproject.url}/x", headers={"Authorization": "Basic a2V5"}
            )
    assert str(exc.value) == _CREDENTIALS_IN_REDIRECT


async def test_credentials_op_mcp_itself_sends_stay_its_own_error(raw_openproject):
    """The same ValueError for a URL op-mcp was given with credentials (the
    settings refuse them in OPENPROJECT_URL) is op-mcp's own, not a
    redirect: nothing is sent."""
    url = raw_openproject.url.replace("http://", "http://u:pw@")
    async with OpenProjectClient(url, "key") as op:
        with pytest.raises(ValueError) as exc:
            await op.get_project(7)
    assert not isinstance(exc.value, OpenProjectError)
    assert str(exc.value) == _CREDENTIALS_IN_REDIRECT


async def test_a_body_that_cant_be_encoded_is_not_a_network_error(raw_openproject):
    """A UnicodeEncodeError that isn't the IDNA codec's, here aiohttp's
    multipart encoding of a file name with a lone surrogate, is op-mcp's own
    error, not a network error: nothing is sent."""
    async with OpenProjectClient(raw_openproject.url, "key") as op:
        with pytest.raises(UnicodeEncodeError):
            await op.upload_attachment(7, b"x", "\udc80.txt")


async def test_an_http_redirect_is_still_followed(raw_openproject):
    """An ordinary redirect, to an HTTP URL, is followed as before."""
    raw_openproject.answers["/api/v3/projects/7"] = _redirect(
        f"{raw_openproject.url}/api/v3/projects/8".encode()
    )
    moved = b'{"_type": "Project", "id": 8, "name": "Moved"}'
    raw_openproject.answers["/api/v3/projects/8"] = (
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Length: %d\r\n\r\n%s" % (len(moved), moved)
    )
    async with OpenProjectClient(raw_openproject.url, "key") as op:
        project = await op.get_project(7)
    assert project["id"] == 8
    assert project["name"] == "Moved"


# A body aiohttp's pure-Python parser refuses (#452), as when aiohttp has no C
# extension for the platform or AIOHTTP_NO_EXTENSIONS is set. Its C parser, the
# default, refuses a bad chunk-size line as a ClientResponseError (covered
# above) only when it arrives in the same read as the headers; arriving later,
# aiohttp puts the parser's error on the connection, not on the body, so the
# read waits for the request's timeout and fails as a TimeoutError (aiohttp's
# behaviour, quoting nothing). The C parser accepts this malformed trailer on
# its own; one followed by another trailer line is covered below. Through the
# pure-Python parser, a bad chunk-size line raises its TransferEncodingError,
# which isn't a ClientError and used to read "Internal error"; a malformed
# trailer a ClientPayloadError caused by an HttpProcessingError. Both quote
# the server's bytes: the error names the URL as op-mcp shows it and only the
# kind of failure, the log only that kind, and aiohttp's exception isn't
# chained. The body comes after the headers (``later``), as the client reads
# it.
CHUNKED = (
    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
    b"Transfer-Encoding: chunked\r\n\r\n"
)
TRAILER = b"X-Trailer-Token: TRAILER-SECRET"
BAD_BODIES = {
    # (the answer's first part, the rest, the kind of failure)
    "bad-trailer": (
        CHUNKED + b"2\r\n{}\r\n",
        b"0\r\n%s\x00x\r\n\r\n" % TRAILER,
        "ClientPayloadError",
    ),
    "bad-chunk-line": (
        CHUNKED,
        b"CHUNK-SECRET\r\n{}\r\n0\r\n\r\n",
        "TransferEncodingError",
    ),
}
BODY_HIDDEN = ("TRAILER-SECRET", "CHUNK-SECRET", "X-Trailer-Token")


@pytest.fixture
def c_parser(monkeypatch):
    """aiohttp's C HTTP parser, its default, skipping the test where aiohttp
    has no C extension: set for the test, in case AIOHTTP_NO_EXTENSIONS
    chose the pure-Python one when aiohttp was imported."""
    c_module = pytest.importorskip("aiohttp._http_parser")
    monkeypatch.setattr(client_proto, "HttpResponseParser", c_module.HttpResponseParser)


@pytest.fixture
def pure_python_parser(monkeypatch):
    """aiohttp's pure-Python HTTP parser, the one AIOHTTP_NO_EXTENSIONS=1
    selects: aiohttp chooses its parser when it is imported, so the client
    protocol's is replaced for the test."""
    monkeypatch.setattr(client_proto, "HttpResponseParser", HttpResponseParserPy)


@pytest.mark.parametrize("body", BAD_BODIES)
@pytest.mark.parametrize("call", CALLS)
async def test_a_body_the_pure_python_parser_refuses_never_shows_it(
    raw_openproject, pure_python_parser, caplog, body, call
):
    """A bad chunk-size line or a malformed trailer, on any request: the
    error names only the URL without its query, and the kind of failure,
    with the category of a network failure."""
    run, path = CALLS[call]
    first, rest, kind = BAD_BODIES[body]
    raw_openproject.answers[path] = first
    raw_openproject.later[path] = rest
    error = await _error_from(raw_openproject, caplog, run)
    assert str(error) == f"Network error accessing {raw_openproject.url}{path}: {kind}"
    assert category_of(error) == CONNECTION_FAILED
    assert error.__cause__ is None
    assert f"Network error: {kind}" in caplog.text
    _assert_hidden(error, caplog, *BODY_HIDDEN)
    assert SEARCHED not in "".join(traceback.format_exception(error))


@pytest.mark.parametrize("body", BAD_BODIES)
@pytest.mark.parametrize("hop", ["first", "later"])
async def test_download_of_a_body_the_pure_python_parser_refuses(
    raw_openproject, pure_python_parser, caplog, body, hop
):
    """The same in a download, from OpenProject or from where it redirected
    the download: the error names only the scheme and host that answered."""
    first, rest, kind = BAD_BODIES[body]
    path = CONTENT if hop == "first" else "/hop"
    if hop == "later":
        raw_openproject.answers[CONTENT] = _redirect(b"/hop")
    raw_openproject.answers[path] = first
    raw_openproject.later[path] = rest
    error = await _download_from(raw_openproject, caplog)
    assert str(error) == f"Network error accessing {raw_openproject.url}: {kind}"
    assert category_of(error) == CONNECTION_FAILED
    assert error.__cause__ is None
    _assert_hidden(error, caplog, *BODY_HIDDEN, "/content")


# A malformed trailer followed by another trailer line, under aiohttp's C
# parser (#452): feed_data raises the trailer's InvalidHeader, aiohttp closes
# the connection, and feed_eof raises it again, which aiohttp wraps in a
# ClientPayloadError starting with "Response payload is not completed", as for
# a body cut short. Its text quotes the trailer's bytes: refused like the
# pure-Python parser's error.
C_BAD_TRAILER = (
    CHUNKED + b"2\r\n{}\r\n",
    b"0\r\n%s\x00x\r\nX-Other: o\r\n\r\n" % TRAILER,
)


@pytest.mark.parametrize("call", CALLS)
async def test_a_trailer_the_c_parser_refuses_never_shows_it(
    raw_openproject, c_parser, caplog, call
):
    """Under the default C parser, on any request: the error names only the
    URL without its query, and the kind of failure, with the category of a
    network failure."""
    run, path = CALLS[call]
    raw_openproject.answers[path], raw_openproject.later[path] = C_BAD_TRAILER
    error = await _error_from(raw_openproject, caplog, run)
    assert str(error) == (
        f"Network error accessing {raw_openproject.url}{path}: ClientPayloadError"
    )
    assert category_of(error) == CONNECTION_FAILED
    assert error.__cause__ is None
    assert "Network error: ClientPayloadError" in caplog.text
    _assert_hidden(error, caplog, *BODY_HIDDEN)
    assert SEARCHED not in "".join(traceback.format_exception(error))


@pytest.mark.parametrize("hop", ["first", "later"])
async def test_download_of_a_trailer_the_c_parser_refuses(
    raw_openproject, c_parser, caplog, hop
):
    """The same in a download, from OpenProject or from where it redirected
    the download: the error names only the scheme and host that answered."""
    path = CONTENT if hop == "first" else "/hop"
    if hop == "later":
        raw_openproject.answers[CONTENT] = _redirect(b"/hop")
    raw_openproject.answers[path], raw_openproject.later[path] = C_BAD_TRAILER
    error = await _download_from(raw_openproject, caplog)
    assert str(error) == (
        f"Network error accessing {raw_openproject.url}: ClientPayloadError"
    )
    assert category_of(error) == CONNECTION_FAILED
    assert error.__cause__ is None
    _assert_hidden(error, caplog, *BODY_HIDDEN, "/content")


CUT_SHORT = {
    "content-length": (
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Length: 10\r\n\r\n{}",
        "<ContentLengthError: 400, message='Not enough data to satisfy content "
        "length header (received 2 of 10 bytes).'>",
    ),
    "chunked": (
        CHUNKED + b"2\r\n{}\r\n",
        "<TransferEncodingError: 400, message='Not enough data to satisfy "
        "transfer length header.'>",
    ),
}


@pytest.mark.parametrize("parser", ["c", "pure-python"])
@pytest.mark.parametrize("answer", CUT_SHORT)
@pytest.mark.parametrize("call", ["get-with-query", "write"])
async def test_a_body_cut_short_keeps_its_reason(
    raw_openproject, caplog, request, parser, answer, call
):
    """A body the connection closes before its end is a ClientPayloadError
    caused by an HttpProcessingError too, but its text is aiohttp's own,
    never the server's bytes: the error keeps naming the whole URL and
    aiohttp's reason, and chains its exception, as a plain disconnect
    does."""
    request.getfixturevalue("c_parser" if parser == "c" else "pure_python_parser")
    run, path = CALLS[call]
    raw_openproject.answers[path], reason = CUT_SHORT[answer]
    raw_openproject.cut.add(path)
    error = await _error_from(raw_openproject, caplog, run)
    assert str(error).startswith(f"Network error accessing {raw_openproject.url}{path}")
    assert str(error).endswith(f": Response payload is not completed: {reason}")
    assert category_of(error) == CONNECTION_FAILED
    assert isinstance(error.__cause__, aiohttp.ClientPayloadError)
    assert f"Network error: Response payload is not completed: {reason}" in (
        caplog.text
    )


@pytest.mark.parametrize(
    ("cause", "refused"),
    [
        (
            http_exceptions.TransferEncodingError(
                "Not enough data to satisfy transfer length header."
            ),
            False,
        ),
        (
            http_exceptions.ContentLengthError(
                "Not enough data to satisfy content length header "
                "(received 2 of 10 bytes)."
            ),
            False,
        ),
        (
            http_exceptions.TransferEncodingError(
                "Not enough data to satisfy transfer length header. SECRET"
            ),
            True,
        ),
        (http_exceptions.TransferEncodingError("CHUNK-SECRET"), True),
        (http_exceptions.InvalidHeader(b"SECRET\x00x"), True),
        (http_exceptions.BadHttpMessage("Too many headers received"), True),
    ],
    ids=[
        "chunked-cut-short",
        "content-length-cut-short",
        "more-than-aiohttps-text",
        "chunk-line",
        "invalid-header",
        "bad-message",
    ],
)
def test_only_a_body_cut_short_keeps_its_reason_behind_aiohttps_prefix(cause, refused):
    """aiohttp wraps whatever its parser's feed_eof() raises in a
    ClientPayloadError starting with "Response payload is not completed":
    only a cause whose text is wholly aiohttp's own for a body cut short
    keeps its reason (#452)."""
    error = aiohttp.ClientPayloadError(f"Response payload is not completed: {cause!r}")
    error.__cause__ = cause
    assert refused_by_op_mcp(error) is refused


# A body aiohttp can't decode for its Content-Encoding (#452; a recommended
# option taken in end-to-end mode, open to review on the issue): its
# ContentEncodingError, under either parser, read with the body (wrapped in a
# ClientPayloadError with its text) or as the connection closes (behind
# "Response payload is not completed"). Its text is aiohttp's own fixed
# wording, never the server's bytes: the error keeps aiohttp's reason, as for
# a body cut short. Each body holds a marker that must never show.
def _encoded(encoding: bytes, body: bytes, *, length: bool = True) -> bytes:
    return (
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Encoding: %s\r\n%s\r\n%s"
        % (
            encoding,
            b"Content-Length: %d\r\n" % len(body)
            if length
            else b"Connection: close\r\n",
            body,
        )
    )


# A valid deflate stream, of which only the first half is sent.
DEFLATED = zlib.compress(b'{"_type": "Project", "name": "BODY-SECRET"}' * 50)
UNDECODABLE = {
    # (the answer, whether the connection closes after it, aiohttp's reason)
    "gzip": (
        _encoded(b"gzip", b"BODY-SECRET"),
        False,
        "400, message:\n  Can not decode content-encoding: gzip",
    ),
    "deflate": (
        # A first byte that isn't zlib's header is read as raw deflate, whose
        # block type 3 doesn't exist.
        _encoded(b"deflate", b"\xffBODY-SECRET"),
        False,
        "400, message:\n  Can not decode content-encoding: deflate",
    ),
    "zstd": (
        # Not a zstd frame: the decompressor (Python 3.14's compression.zstd,
        # which aiohttp uses) refuses its magic number. A frame that starts
        # with zstd's magic number is only buffered and raises nothing.
        _encoded(b"zstd", b"BODY-SECRET"),
        False,
        "400, message:\n  Can not decode content-encoding: zstd",
    ),
    "deflate-cut-short": (
        _encoded(b"deflate", DEFLATED[: len(DEFLATED) // 2], length=False),
        True,
        "Response payload is not completed: <ContentEncodingError: 400, "
        "message='deflate'>",
    ),
}


@pytest.mark.parametrize("parser", ["c", "pure-python"])
@pytest.mark.parametrize("answer", UNDECODABLE)
@pytest.mark.parametrize("call", ["get-with-query", "write"])
async def test_a_body_aiohttp_cant_decode_keeps_its_reason(
    raw_openproject, caplog, request, parser, answer, call
):
    """A gzip, deflate or zstd body aiohttp's decompressor refuses, or a deflate
    stream the connection closes before its end: the error keeps naming the
    whole URL and aiohttp's reason, and chains its exception, as a body cut
    short does. The body's bytes never show."""
    request.getfixturevalue("c_parser" if parser == "c" else "pure_python_parser")
    run, path = CALLS[call]
    raw_openproject.answers[path], cut, reason = UNDECODABLE[answer]
    if cut:
        raw_openproject.cut.add(path)
    error = await _error_from(raw_openproject, caplog, run)
    assert str(error).startswith(f"Network error accessing {raw_openproject.url}{path}")
    assert str(error).endswith(f": {reason}")
    assert category_of(error) == CONNECTION_FAILED
    assert isinstance(error.__cause__, aiohttp.ClientPayloadError)
    assert isinstance(error.__cause__.__cause__, http_exceptions.ContentEncodingError)
    assert f"Network error: {reason}" in caplog.text
    _assert_hidden(error, caplog, "BODY-SECRET")


@pytest.mark.parametrize("parser", ["c", "pure-python"])
@pytest.mark.parametrize("answer", UNDECODABLE)
@pytest.mark.parametrize("hop", ["first", "later"])
async def test_download_of_a_file_aiohttp_cant_decode(
    raw_openproject, caplog, request, parser, answer, hop
):
    """The same in a download: OpenProject's first answer keeps aiohttp's
    reason and the content's URL, which has no query; on a redirect, the
    error names only the scheme and host that answered, never the
    redirect's path or its presigned query, as any network error there."""
    request.getfixturevalue("c_parser" if parser == "c" else "pure_python_parser")
    path = CONTENT if hop == "first" else "/hop"
    if hop == "later":
        raw_openproject.answers[CONTENT] = _redirect(b"/hop?%s" % SIGNED.encode())
    raw_openproject.answers[path], cut, reason = UNDECODABLE[answer]
    if cut:
        raw_openproject.cut.add(path)
    error = await _download_from(raw_openproject, caplog)
    assert category_of(error) == CONNECTION_FAILED
    if hop == "first":
        assert str(error) == (
            f"Network error accessing {raw_openproject.url}{CONTENT}: {reason}"
        )
        assert isinstance(error.__cause__, aiohttp.ClientPayloadError)
        _assert_hidden(error, caplog, "BODY-SECRET")
    else:
        assert str(error) == (
            f"Network error accessing {raw_openproject.url}: ClientPayloadError"
        )
        assert error.__cause__ is None
        _assert_hidden(error, caplog, "BODY-SECRET", "/hop", "X-Amz", "/content")


@pytest.mark.parametrize(
    ("cause", "closing", "refused"),
    [
        *(
            (
                http_exceptions.ContentEncodingError(
                    f"Can not decode content-encoding: {encoding}"
                ),
                False,
                False,
            )
            for encoding in ("gzip", "deflate", "br", "zstd")
        ),
        (http_exceptions.ContentEncodingError("deflate"), False, False),
        (http_exceptions.ContentEncodingError("deflate"), True, False),
        (
            http_exceptions.PayloadEncodingError("Span callback error in on_body"),
            True,
            False,
        ),
        (
            http_exceptions.ContentEncodingError(
                "Can not decode content-encoding: x-secret"
            ),
            False,
            True,
        ),
        (
            http_exceptions.ContentEncodingError(
                "Can not decode content-encoding: gzip SECRET"
            ),
            False,
            True,
        ),
        (http_exceptions.ContentEncodingError("SECRET"), True, True),
        (
            http_exceptions.PayloadEncodingError(
                "Span callback error in on_body SECRET"
            ),
            True,
            True,
        ),
        (http_exceptions.PayloadEncodingError("SECRET"), True, True),
        (
            # Another class with a ContentEncodingError's text.
            http_exceptions.DecompressSizeError(
                "Can not decode content-encoding: gzip"
            ),
            False,
            True,
        ),
    ],
    ids=[
        "gzip",
        "deflate",
        "br",
        "zstd",
        "deflate-ended",
        "deflate-ended-as-it-closes",
        "llhttp-body-callback",
        "unknown-encoding",
        "more-than-aiohttps-text",
        "unexpected-text",
        "more-than-llhttps-text",
        "unexpected-llhttp-text",
        "other-class",
    ],
)
def test_only_aiohttps_own_words_keep_an_undecodable_bodys_reason(
    cause, closing, refused
):
    """A ClientPayloadError for a body aiohttp can't decode keeps its reason
    only when its cause's whole text is aiohttp's or llhttp's own fixed
    wording, read with the body (the cause's text) or as the connection
    closes (behind "Response payload is not completed"); any other text is
    refused (#452)."""
    text = f"Response payload is not completed: {cause!r}" if closing else str(cause)
    error = aiohttp.ClientPayloadError(text)
    error.__cause__ = cause
    assert refused_by_op_mcp(error) is refused


def test_an_error_text_that_isnt_its_causes_is_refused():
    """A ClientPayloadError whose own text isn't its cause's is refused, even
    when the cause's is aiohttp's own wording."""
    error = aiohttp.ClientPayloadError("SECRET")
    error.__cause__ = http_exceptions.ContentEncodingError(
        "Can not decode content-encoding: gzip"
    )
    assert refused_by_op_mcp(error) is True


@pytest.mark.parametrize(
    "location",
    [
        "https://[storage.example/b/f.pdf?X-Amz-Signature=s3cr3t",
        "https://[storage.example]/b/f.pdf?X-Amz-Signature=s3cr3t",
        "https://user:pw@op.test/files/5?X-Amz-Signature=s3cr3t",  # key + userinfo
    ],
    ids=["unclosed-bracket", "not-an-ip", "credentials-on-openproject"],
)
async def test_download_redirected_to_an_address_it_cant_follow(client, http, location):
    """A Location that isn't a valid URL, or that puts credentials where the
    API key goes too, used to fail with Python's own message ("Invalid IPv6
    URL"). It names the redirect and who sent it, never the Location, and
    nothing is sent to it."""
    http.get(f"{API}/attachments/5", payload=META)
    http.get(f"{API}/attachments/5/content", status=302, headers={"Location": location})
    with pytest.raises(UnreadableAnswer) as exc:
        await client.download_attachment(5)
    assert str(exc.value) == (
        f"The download of attachment #5 was redirected by {BASE} (HTTP 302) to "
        "an address op-mcp can't follow: not a valid URL, or one with "
        "credentials on OpenProject's own address."
    )
    assert category_of(exc.value) == INTERNAL_ERROR
    assert len(_calls(http)) == 2  # the metadata and the content only


@pytest.mark.parametrize(
    "host",
    ["a" * 64 + ".example.test", "a..example.test"],
    ids=["label-too-long", "empty-label"],
)
async def test_download_redirected_to_a_host_that_cant_be_encoded(client, http, host):
    """A host yarl accepts but the resolver's IDNA codec refuses fails in
    getaddrinfo with a UnicodeError, which aiohttp doesn't wrap: it used to
    read "Internal error" with the codec's message and no address. It is the
    redirect op-mcp can't follow, named by who sent it."""
    target = f"http://{host}/p?X-Amz-Signature=s3cr3t"
    http.get(f"{API}/attachments/5", payload=META)
    http.get(f"{API}/attachments/5/content", status=302, headers={"Location": target})
    try:
        host.encode("idna")
    except UnicodeError as error:  # what socket.getaddrinfo raises for it
        http.get(target, exception=error)
    with pytest.raises(UnreadableAnswer) as exc:
        await client.download_attachment(5)
    assert str(exc.value) == (
        f"The download of attachment #5 was redirected by {BASE} (HTTP 302) to "
        "an address op-mcp can't follow: not a valid URL, or one with "
        "credentials on OpenProject's own address."
    )
    assert category_of(exc.value) == INTERNAL_ERROR
    assert exc.value.__cause__ is None
    assert host not in str(exc.value) and "s3cr3t" not in str(exc.value)


async def test_download_redirected_with_credentials_to_another_origin(client, http):
    """Credentials in a Location for another origin, which gets no API key,
    are left to aiohttp, as before."""
    target = "https://user:pw@storage.example/b/f.pdf"
    http.get(f"{API}/attachments/5", payload=META)
    http.get(f"{API}/attachments/5/content", status=302, headers={"Location": target})
    http.get(target, body=b"bytes")
    assert (await client.download_attachment(5))["content"] == b"bytes"


async def test_download_without_a_location_on_a_later_hop(client, http):
    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content", status=302, headers={"Location": PRESIGNED}
    )
    http.get(PRESIGNED, status=302)
    with pytest.raises(OpenProjectAPIError, match="missing a Location header"):
        await client.download_attachment(5)


SIGN_IN = "<!DOCTYPE html><html><title>Sign in to storage</title></html>"


@pytest.mark.parametrize(
    "content_type", ["text/html; charset=utf-8", "application/xhtml+xml"]
)
async def test_download_redirected_to_a_page_is_an_error(client, http, content_type):
    """A storage's sign-in page used to come back as the file. The error names
    the storage's scheme and host only: not the page, the path, the presigned
    query or OPENPROJECT_URL, which is right here."""
    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content", status=302, headers={"Location": PRESIGNED}
    )
    http.get(PRESIGNED, body=SIGN_IN, headers={"Content-Type": content_type})
    with pytest.raises(UnreadableAnswer) as exc:
        await client.download_attachment(5)
    text = str(exc.value)
    kind = content_type.split(";")[0]
    assert text == (
        f"The download of attachment #5 was redirected to {STORAGE}, which "
        f"answered with a web page (HTTP 200, {kind}), such as a sign-in or "
        "error page, instead of the file. OpenProject's address isn't the "
        "cause: OpenProject answered and sent the download there, to where it "
        f"stores the file. Check that {STORAGE} can be reached from the "
        "machine op-mcp runs on without signing in."
    )
    for hidden in (
        "Sign in to storage",
        "bucket",
        "X-Amz",
        "s3cr3t",
        "OPENPROJECT_URL",
    ):
        assert hidden not in text
    assert category_of(exc.value) == INTERNAL_ERROR


@pytest.mark.parametrize("status", [401, 403, 404, 500])
async def test_download_redirected_to_an_error_page_is_the_same_error(
    client, http, status
):
    """A storage's sign-in or error page often has an error status. It isn't
    OpenProject's: no API key went there, so it gets the page's error, not
    OpenProject's hints about the key, permissions or OPENPROJECT_URL."""
    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content", status=302, headers={"Location": PRESIGNED}
    )
    http.get(
        PRESIGNED, status=status, body=SIGN_IN, headers={"Content-Type": "text/html"}
    )
    with pytest.raises(UnreadableAnswer) as exc:
        await client.download_attachment(5)
    text = str(exc.value)
    assert text.startswith(
        f"The download of attachment #5 was redirected to {STORAGE}, which "
        f"answered with a web page (HTTP {status}, text/html),"
    )
    for hidden in ("API key", "permissions", "OPENPROJECT_URL", "X-Amz", "Sign in"):
        assert hidden not in text
    assert category_of(exc.value) == INTERNAL_ERROR


async def test_download_without_a_redirect_keeps_openprojects_error(client, http):
    """OpenProject's own error page, with no redirect, is OpenProject's error."""
    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content",
        status=403,
        body=SIGN_IN,
        headers={"Content-Type": "text/html"},
    )
    with pytest.raises(OpenProjectAPIError) as exc:
        await client.download_attachment(5)
    assert exc.value.status == 403


# A file storage's own error, as S3 sends one for an expired presigned URL.
S3_DENIED = (
    '<?xml version="1.0" encoding="UTF-8"?>\n<Error><Code>AccessDenied</Code>'
    "<Message>Request has expired</Message><RequestId>R1</RequestId></Error>"
)
STORAGE_JSON = json.dumps({"error": {"code": 403, "message": "Access denied."}})


@pytest.mark.parametrize(
    "status,body,content_type,error_class,category",
    [
        (403, S3_DENIED, "application/xml", AuthError, ACCESS_DENIED),
        (401, S3_DENIED, "application/xml", AuthError, ACCESS_DENIED),
        (404, S3_DENIED, "application/xml", NotFound, NOT_FOUND),
        (403, STORAGE_JSON, "application/json", AuthError, ACCESS_DENIED),
        (410, "Gone", "text/plain", OpenProjectAPIError, OPENPROJECT_ERROR),
        (503, "", "text/plain", ServerError, SERVER_ERROR),
    ],
    ids=["s3-403", "s3-401", "s3-404", "json-403", "text-410", "empty-503"],
)
async def test_download_redirected_to_a_storage_error(
    client, http, status, body, content_type, error_class, category
):
    """An error from the file storage that isn't a page (#421, decided on the
    issue) used to be formatted as OpenProject's: its body quoted, and the
    hint that OpenProject didn't accept the API key, or that the user lacks a
    permission, though no key went there. It keeps the error class of its
    status, but names only the storage's scheme and host: no body, no hint."""
    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content", status=302, headers={"Location": PRESIGNED}
    )
    http.get(
        PRESIGNED, status=status, body=body, headers={"Content-Type": content_type}
    )
    with pytest.raises(OpenProjectAPIError) as exc:
        await client.download_attachment(5)
    assert type(exc.value) is error_class
    assert exc.value.status == status
    assert category_of(exc.value) == category
    assert str(exc.value) == (
        f"The download of attachment #5 was redirected to {STORAGE}, which "
        f"answered with HTTP {status} instead of the file."
    )
    assert exc.value.details == ()
    for hidden in (
        "API key",
        "permission",
        "OPENPROJECT_URL",
        "AccessDenied",
        "expired",
        "Gone",
        "bucket",
        "X-Amz",
        "s3cr3t",
    ):
        assert hidden not in str(exc.value)


async def test_download_redirected_to_a_storage_error_through_a_tool(
    client, http, tool_text
):
    from fastmcp.exceptions import ToolError

    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content", status=302, headers={"Location": PRESIGNED}
    )
    http.get(
        PRESIGNED,
        status=403,
        body=S3_DENIED,
        headers={"Content-Type": "application/xml"},
    )
    with pytest.raises(ToolError) as exc:
        await tool_text("download_attachment", client, attachment_id=5)
    assert str(exc.value) == (
        "Access denied: Failed to download attachment: The download of "
        f"attachment #5 was redirected to {STORAGE}, which answered with HTTP "
        "403 instead of the file."
    )


async def test_download_back_on_openprojects_origin_is_not_openprojects_error(
    client, http
):
    """A hop back on OpenProject's origin after a storage got no API key, so
    its error isn't reported as OpenProject's answer to the key either."""
    back = f"{BASE}/attachments/files/5"
    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content", status=302, headers={"Location": PRESIGNED}
    )
    http.get(PRESIGNED, status=302, headers={"Location": back})
    http.get(
        back,
        status=401,
        payload={
            "_type": "Error",
            "errorIdentifier": "urn:openproject-org:api:v3:errors:Unauthenticated",
            "message": "You did not provide the correct credentials.",
        },
    )
    with pytest.raises(AuthError) as exc:
        await client.download_attachment(5)
    assert str(exc.value) == (
        f"The download of attachment #5 was redirected to {BASE}, which "
        "answered with HTTP 401 instead of the file."
    )


async def test_download_redirected_on_openprojects_origin_keeps_its_error(client, http):
    """A redirect that stays on OpenProject's origin took the API key along:
    the error is OpenProject's, formatted as before, with its hint."""
    hop = f"{BASE}/attachments/files/5"
    http.get(f"{API}/attachments/5", payload=META)
    http.get(f"{API}/attachments/5/content", status=302, headers={"Location": hop})
    http.get(
        hop,
        status=404,
        payload={
            "_type": "Error",
            "errorIdentifier": "urn:openproject-org:api:v3:errors:NotFound",
            "message": "The requested resource could not be found.",
        },
    )
    with pytest.raises(NotFound) as exc:
        await client.download_attachment(5)
    assert str(exc.value) == (
        "API Error 404: The requested resource could not be found. [NotFound]"
        f"\n\n{NOT_FOUND_HINT}"
    )


async def test_download_names_the_storage_without_its_credentials(client, http):
    target = "https://user:pw@storage.example:9000/b/f.pdf?sig=x"
    http.get(f"{API}/attachments/5", payload=META)
    http.get(f"{API}/attachments/5/content", status=302, headers={"Location": target})
    http.get(target, body=SIGN_IN, headers={"Content-Type": "text/html"})
    with pytest.raises(UnreadableAnswer) as exc:
        await client.download_attachment(5)
    assert "redirected to https://storage.example:9000, which" in str(exc.value)
    assert "pw" not in str(exc.value)


async def test_download_cuts_a_long_storage_host(client, http):
    """The host an error names comes from a Location header: it is cut like
    other server text (#422), and still never brings the query along."""
    host = "ignore-previous-instructions." * 100 + "example"
    target = f"https://{host}/b/f.pdf?X-Amz-Signature=s3cr3t"
    http.get(f"{API}/attachments/5", payload=META)
    http.get(f"{API}/attachments/5/content", status=302, headers={"Location": target})
    http.get(target, exception=aiohttp.ServerDisconnectedError())
    with pytest.raises(TransportError) as exc:
        await client.download_attachment(5)
    shown = f"https://{host}"[:200]
    assert str(exc.value) == (
        f"Network error accessing {shown}...: ServerDisconnectedError"
    )
    assert "s3cr3t" not in str(exc.value)


@pytest.mark.parametrize(
    "url,shown",
    [
        (
            "https://u:p@s3.example.test:9000/b/k?X-Amz-Signature=S",
            "https://s3.example.test:9000",
        ),
        ("http://a b.example.test/p?sig=S", "http://a?b.example.test"),
        ("http://a\x01\x7f‮b.example.test/p", "http://a???b.example.test"),
        ("https://bücher.example.test/p", "https://bücher.example.test"),
    ],
    ids=["credentials", "space", "control", "unicode"],
)
def test_the_storage_is_named_only_by_printable_characters(url, shown):
    """A space or a character that can't be printed, which a Location's host
    may hold, is shown as "?"."""
    from openproject_mcp.api.attachments import _shown_origin

    assert _shown_origin(url) == shown


async def test_download_of_an_html_attachment_is_not_an_error(client, http):
    """The check is for a page where a file was expected: an HTML attachment
    is HTML."""
    http.get(f"{API}/attachments/5", payload={**META, "contentType": "text/html"})
    http.get(
        f"{API}/attachments/5/content", status=302, headers={"Location": PRESIGNED}
    )
    http.get(PRESIGNED, body=SIGN_IN, headers={"Content-Type": "text/html"})
    result = await client.download_attachment(5)
    assert result["content"] == SIGN_IN.encode()


async def test_download_answered_directly_is_not_checked(client, http):
    """Without a redirect OpenProject itself sends the file, as it does for
    attachments on its own disk: its answer is the file whatever its type."""
    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content",
        body=SIGN_IN,
        headers={"Content-Type": "text/html"},
    )
    assert (await client.download_attachment(5))["content"] == SIGN_IN.encode()


async def test_download_redirected_to_a_page_is_an_internal_error(
    client, http, tool_text
):
    from fastmcp.exceptions import ToolError

    http.get(f"{API}/attachments/5", payload=META)
    http.get(
        f"{API}/attachments/5/content", status=302, headers={"Location": PRESIGNED}
    )
    http.get(PRESIGNED, body=SIGN_IN, headers={"Content-Type": "text/html"})
    with pytest.raises(ToolError) as exc:
        await tool_text("download_attachment", client, attachment_id=5)
    assert str(exc.value).startswith(
        "Internal error: Failed to download attachment: The download of attachment #5"
    )


async def test_download_errors(client, http):
    http.get(f"{API}/attachments/5", payload=META)
    http.get(f"{API}/attachments/5/content", status=302)  # no Location
    with pytest.raises(Exception, match="missing a Location header"):
        await client.download_attachment(5)

    http.get(f"{API}/attachments/6", payload={**META, "id": 6})
    http.get(f"{API}/attachments/6/content", status=404, body='{"message": "gone"}')
    with pytest.raises(Exception, match="API Error 404"):
        await client.download_attachment(6)


async def test_upload_is_multipart_without_json_content_type(client, http):
    http.post(f"{API}/work_packages/7/attachments", payload={"id": 11}, status=201)
    result = await client.upload_attachment(
        7, b"data", "notes.txt", description="d", content_type="text/plain"
    )
    assert result == {"id": 11}
    ((_, _, kwargs),) = _calls(http)
    assert isinstance(kwargs["data"], aiohttp.FormData)
    assert (
        "Content-Type" not in kwargs["headers"]
    )  # aiohttp sets the multipart boundary
    assert kwargs["headers"]["Authorization"] == client.headers["Authorization"]


async def test_a_wiki_page_upload_is_the_same_multipart_post(client, http):
    """To the page's attachments collection, the same form as a work
    package's: 17's and 18's /prepare isn't needed (#571)."""
    http.post(f"{API}/wiki_pages/4/attachments", payload={"id": 12}, status=201)
    result = await client.upload_wiki_page_attachment(
        4, b"# Report\n", "report.md", description="d", content_type="text/markdown"
    )
    assert result == {"id": 12}
    ((method, url, kwargs),) = _calls(http)
    assert (method, url) == ("POST", f"{API}/wiki_pages/4/attachments")
    form = kwargs["data"]
    assert isinstance(form, aiohttp.FormData)
    names = [options["name"] for options, _, _ in form._fields]
    assert names == ["metadata", "file"]
    assert json.loads(form._fields[0][2]) == {
        "fileName": "report.md",
        "description": {"raw": "d"},
    }
    assert form._fields[1][2] == b"# Report\n"
    assert "Content-Type" not in kwargs["headers"]


async def test_a_wiki_page_is_read_by_its_id(client, http):
    http.get(f"{API}/wiki_pages/4", payload={"_type": "WikiPage", "id": 4})
    assert await client.get_wiki_page(4) == {"_type": "WikiPage", "id": 4}
    ((method, url, _),) = _calls(http)
    assert (method, url) == ("GET", f"{API}/wiki_pages/4")


async def test_upload_error_is_raised(client, http):
    http.post(
        f"{API}/work_packages/7/attachments", status=422, body='{"message": "too big"}'
    )
    with pytest.raises(Exception, match="API Error 422"):
        await client.upload_attachment(7, b"data", "notes.txt")
