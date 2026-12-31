"""A fake OpenProject on 127.0.0.1, for tests that run op-mcp as a real
process (#276).

A stdlib HTTP server in a thread of the test process, so it works with any
pytest-asyncio loop scope. It never reaches past loopback:

    with FakeOpenProject() as op:
        env = {"OPENPROJECT_URL": op.url, ...}

It answers what the wire-level error matrix (tests/test_wire_errors.py)
needs:

- ``GET /api/v3``: the API root, with the ``coreVersion`` given (default
  16.6.0, older than the sprints' 17.3, so a sprint tool is "Unavailable");
- ``GET /api/v3/work_packages/<id>``: the recorded work package
  (``tests/contract/fixtures/17``) for its own ID, else the answer
  ``WORK_PACKAGE_ANSWERS`` gives for that ID: an error status, a 200 body the
  tool can't format, or a connection closed without an answer;
- ``POST /api/v3/work_packages/<its own ID>/attachments``: keeps the file and
  answers the recorded attachment under the file's name and size; ``GET
  /api/v3/attachments/<ATTACHMENT_ID>`` and ``/content`` give it back (#297);
- anything else: OpenProject's 404 error.

Every request is recorded in ``requests`` as ``(method, path,
Authorization header)``, so a test can check which key the server sent.
"""

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass
from email import message_from_bytes, policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent / "contract" / "fixtures" / "17"


def _recorded(name: str) -> Any:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))["body"]


def _error(identifier: str, message: str) -> dict[str, Any]:
    return {
        "_type": "Error",
        "errorIdentifier": f"urn:openproject-org:api:v3:errors:{identifier}",
        "message": message,
    }


@dataclass(frozen=True)
class Answer:
    """What the fake answers: ``status`` with ``body`` (JSON unless bytes),
    or, with ``drop``, nothing: it closes the connection."""

    status: int = 200
    body: Any = None
    drop: bool = False


WORK_PACKAGE = _recorded("work_package")
NOT_FOUND = _recorded("error_404_not_found")
ATTACHMENT = _recorded("attachment_uploaded")
ATTACHMENT_ID = ATTACHMENT["id"]

# Work package ID -> the answer for it. The IDs are the statuses they answer
# with, where there is one.
DROPPED = 599
MALFORMED = 700
WORK_PACKAGE_ANSWERS: dict[int, Answer] = {
    400: Answer(400, _error("InvalidQuery", "Filters are invalid.")),
    401: Answer(401, _error("Unauthenticated", "You did not provide a valid key.")),
    403: Answer(403, _error("MissingPermission", "You are not authorized.")),
    404: Answer(404, NOT_FOUND),
    409: Answer(409, _error("UpdateConflict", "Outdated lock version.")),
    418: Answer(418, _error("Teapot", "I'm a teapot.")),
    422: Answer(422, _error("PropertyConstraintViolation", "Subject is blank.")),
    500: Answer(500, b"Internal Server Error"),
    DROPPED: Answer(drop=True),
    # A 200 whose body is not an object: the tool can't format it, a fault
    # of op-mcp ("Internal error") rather than of the caller.
    MALFORMED: Answer(200, []),
}


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def log_message(self, format: str, *args: Any) -> None:
        pass  # no access log on the test's stderr

    def do_POST(self) -> None:
        self._respond(self._upload)

    def do_GET(self) -> None:
        self._respond(self._answer)

    def _respond(self, answering: Callable[[str], Answer]) -> None:
        self.server.requests.append(
            (self.command, self.path, self.headers.get("Authorization"))
        )
        answer = answering(self.path.split("?", 1)[0].rstrip("/"))
        if answer.drop:
            self.close_connection = True
            return
        if isinstance(answer.body, bytes):
            data, content_type = answer.body, "text/plain"
        else:
            data, content_type = (
                json.dumps(answer.body).encode(),
                "application/hal+json",
            )
        self.send_response(answer.status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _upload(self, path: str) -> Answer:
        """Keep the ``file`` part of a multipart upload."""
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if path != f"/api/v3/work_packages/{WORK_PACKAGE['id']}/attachments":
            return Answer(404, NOT_FOUND)
        head = f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode()
        form = message_from_bytes(head + body, policy=policy.HTTP)
        for part in form.iter_parts():
            name = part.get_filename()
            if name is not None:
                content = part.get_payload(decode=True)
                assert isinstance(content, bytes)
                self.server.file = (name, content)
        return self._attachment()

    def _attachment(self) -> Answer:
        if self.server.file is None:
            return Answer(404, NOT_FOUND)
        name, content = self.server.file
        return Answer(200, ATTACHMENT | {"fileName": name, "fileSize": len(content)})

    def _answer(self, path: str) -> Answer:
        if path == f"/api/v3/attachments/{ATTACHMENT_ID}":
            return self._attachment()
        if path == f"/api/v3/attachments/{ATTACHMENT_ID}/content" and self.server.file:
            return Answer(200, self.server.file[1])
        if path == "/api/v3":
            return Answer(
                200,
                {
                    "_type": "Root",
                    "coreVersion": self.server.core_version,
                    "_links": {},
                },
            )
        prefix = "/api/v3/work_packages/"
        if path.startswith(prefix) and path[len(prefix) :].isdigit():
            wp_id = int(path[len(prefix) :])
            if wp_id == WORK_PACKAGE["id"]:
                return Answer(200, WORK_PACKAGE)
            return WORK_PACKAGE_ANSWERS.get(wp_id, Answer(404, NOT_FOUND))
        return Answer(404, NOT_FOUND)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    core_version: str
    requests: list[tuple[str, str, str | None]]
    file: tuple[str, bytes] | None  # the name and content last uploaded


class FakeOpenProject:
    """The fake, serving on 127.0.0.1 at ``url`` inside the ``with`` block."""

    def __init__(self, core_version: str = "16.6.0") -> None:
        self.core_version = core_version
        self._server: _Server | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        assert self._server is not None, "use the fake in a with block"
        host, port = self._server.server_address[:2]
        return f"http://{host!s}:{port}"

    @property
    def requests(self) -> list[tuple[str, str, str | None]]:
        """``(method, path, Authorization)`` of every request so far."""
        assert self._server is not None, "use the fake in a with block"
        return self._server.requests

    def __enter__(self) -> FakeOpenProject:
        server = _Server(("127.0.0.1", 0), _Handler)
        server.core_version = self.core_version
        server.requests = []
        server.file = None
        self._server = server
        self._thread = threading.Thread(
            target=server.serve_forever, name="fake-openproject", daemon=True
        )
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        assert self._server is not None and self._thread is not None
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=10)
