"""A small OpenProject API v3 client for the eval harness (standard library only).

The harness reads and seeds the run's project with it. It never runs in the
agent's place: the agent only reaches OpenProject through op-mcp.
"""

import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class ApiError(RuntimeError):
    """OpenProject answered with an error status."""

    def __init__(self, method: str, path: str, status: int, body: str) -> None:
        super().__init__(f"{method} {path} -> HTTP {status}: {body[:300]}")
        self.status = status


class Api:
    """Calls to one OpenProject with one API key."""

    def __init__(self, url: str, api_key: str, timeout: float = 60.0) -> None:
        self.url = url.rstrip("/")
        self._auth = "Basic " + base64.b64encode(f"apikey:{api_key}".encode()).decode()
        self.timeout = timeout

    def request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """One call; retries a 502/503 (a busy container) a few times."""
        data = json.dumps(body).encode() if body is not None else None
        for attempt in range(5):
            req = urllib.request.Request(
                f"{self.url}/api/v3{path}", data=data, method=method
            )
            req.add_header("Authorization", self._auth)
            req.add_header("Content-Type", "application/json")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    text = resp.read().decode()
                return json.loads(text) if text else {}
            except urllib.error.HTTPError as exc:
                text = exc.read().decode()
                if exc.code in (502, 503) and attempt < 4:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise ApiError(method, path, exc.code, text) from exc
        raise AssertionError("unreachable")

    def get(self, path: str) -> dict[str, Any]:
        return self.request("GET", path)

    def post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.request("POST", path, body)

    def patch(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.request("PATCH", path, body)

    def delete(self, path: str) -> dict[str, Any]:
        return self.request("DELETE", path)

    def elements(self, path: str, filters: list[Any] | None = None) -> list[Any]:
        """Every element of a collection, page by page."""
        out: list[Any] = []
        offset = 1
        while True:
            query: dict[str, str] = {"pageSize": "200", "offset": str(offset)}
            if filters is not None:
                query["filters"] = json.dumps(filters)
            sep = "&" if "?" in path else "?"
            page = self.get(f"{path}{sep}{urllib.parse.urlencode(query)}")
            batch = page.get("_embedded", {}).get("elements", [])
            out.extend(batch)
            if not batch or len(out) >= int(page.get("total", len(out))):
                return out
            offset += 1


def link_id(resource: dict[str, Any], name: str) -> int | None:
    """The numeric ID at the end of a resource's ``_links[name].href``."""
    href = (resource.get("_links", {}).get(name) or {}).get("href")
    if not href:
        return None
    tail = href.rstrip("/").rsplit("/", 1)[-1]
    return int(tail) if tail.isdigit() else None


def link_title(resource: dict[str, Any], name: str) -> str | None:
    link = resource.get("_links", {}).get(name) or {}
    title = link.get("title")
    return title if isinstance(title, str) else None
