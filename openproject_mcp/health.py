"""Liveness endpoint for the network transports (issue #49).

``GET /health`` answers 200 while the server process is serving HTTP. It is
what the Docker image's HEALTHCHECK calls, and it needs no client API key
(auth.py exempts exactly this path), so a probe needs no secret.

It deliberately does not contact OpenProject: an OpenProject outage should
not get the container restarted, and an unauthenticated caller should learn
nothing beyond "up". Use the ``test_connection`` tool to check OpenProject.
"""

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

HEALTH_PATH = "/health"


async def health(request: Request) -> Response:
    return JSONResponse({"status": "ok"})
