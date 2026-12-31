"""Each eval run's own OpenProject sandbox, on the shared test container.

The agent never gets an admin key. The runner (scripts/run_evals.py) keeps a
pool of non-admin users with API keys in ``.op-evals/pool.json``; each run's
relay takes a free one (a lock file per slot, held as long as the run lasts),
removes it from the projects of earlier runs, and makes it a member of a new
project of its own. So the agent sees one project, named as in the prompts,
and can't change anything else on the container, which other test sessions
share. The harness reads and seeds with the admin key, which stays in this
process.

The state directory (``.op-evals/`` in the checkout, git-ignored) holds:

- ``env.json``: the test container's name, its URL on 127.0.0.1 and an
  admin API key (mode 600), written by ``--setup``. It is the only place the
  runner, the relay and the clean-up take the instance from: nothing reads
  an OpenProject URL or key from the environment;
- ``pool.json``: the pool users and their keys (mode 600), for that URL;
- ``slots/<n>.lock``: held by the relay that uses slot n;
- ``projects.jsonl``: every project a run created, with the URL it was
  created on, for the clean-up.
"""

import json
import os
import secrets
import time
from pathlib import Path
from typing import IO, Any

import file_lock

from .opapi import Api, ApiError

PROJECT_PREFIX = "op-eval-"


def write_private(path: Path, data: Any) -> None:
    """Write JSON readable by the owner only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)


def load_env(state_dir: Path) -> dict[str, str]:
    """The test container, its URL and the admin key, from env.json only."""
    path = state_dir / "env.json"
    if not path.is_file():
        raise SystemExit(
            "no OpenProject for the evals: run scripts/run_evals.py --setup "
            "(docs/agent-evals.md)"
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data.get("container"):
        raise SystemExit(
            f"{path} names no test container: remove it and pool.json, then run "
            "scripts/run_evals.py --setup"
        )
    return {
        "url": data["url"],
        "admin_api_key": data["admin_api_key"],
        "container": data["container"],
    }


def load_pool(state_dir: Path, url: str | None = None) -> list[dict[str, Any]]:
    """The pool users that have a key; with ``url``, only if the pool is for it."""
    path = state_dir / "pool.json"
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if url is not None and data.get("url") != url:
        raise SystemExit(
            f"{path} is for {data.get('url')}, not {url}: run "
            "scripts/run_evals.py --setup"
        )
    return [s for s in data["slots"] if s.get("api_key")]


def claim_slot(state_dir: Path, slots: int, wait: float = 120.0) -> tuple[int, IO[str]]:
    """Lock a free pool slot; the lock lasts as long as the returned file is open."""
    lock_dir = state_dir / "slots"
    lock_dir.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + wait
    while True:
        for n in range(slots):
            f = open(lock_dir / f"{n}.lock", "a+", encoding="utf-8")  # noqa: SIM115 (held open)
            if not file_lock.try_lock(f.fileno()):
                f.close()
                continue
            return n, f
        if time.monotonic() > deadline:
            raise RuntimeError(f"no free eval user in the pool of {slots}")
        time.sleep(1.0)


def role_id(api: Api, name: str = "Project admin") -> int:
    roles = api.elements("/roles")
    for role in roles:
        if role.get("name") == name:
            return int(role["id"])
    raise RuntimeError(f"no role named {name!r}")


def detach(api: Api, user_id: int) -> None:
    """Remove the user from every project, so it sees only the next one."""
    filters = [{"principal": {"operator": "=", "values": [str(user_id)]}}]
    for membership in api.elements("/memberships", filters=filters):
        api.delete(f"/memberships/{membership['id']}")


def create_project(api: Api, name: str, slot: int) -> dict[str, Any]:
    identifier = f"{PROJECT_PREFIX}{slot}-{secrets.token_hex(3)}"
    return api.post(
        "/projects", {"name": name, "identifier": identifier, "public": False}
    )


def add_member(api: Api, project_id: int, user_id: int, role: int) -> None:
    api.post(
        "/memberships",
        {
            "_links": {
                "project": {"href": f"/api/v3/projects/{project_id}"},
                "principal": {"href": f"/api/v3/users/{user_id}"},
                "roles": [{"href": f"/api/v3/roles/{role}"}],
            }
        },
    )


# Another person in a run's project, for a case where the user asks for a
# write on someone else's behalf. One user on the container, shared by every
# run and never in the pool: the relay detaches a pool user from every other
# project when a run takes it.
COLLEAGUE = {"login": "op-eval-colleague", "firstName": "Alex", "lastName": "Morgan"}


def colleague(api: Api) -> int:
    """The colleague's user ID; the user is created on first use."""
    login = COLLEAGUE["login"]
    filters = [{"login": {"operator": "=", "values": [login]}}]
    for attempt in range(2):
        # The login checked too: a filter OpenProject ignored would hand back
        # the admin, who would then pass for the colleague.
        found = [
            u
            for u in api.elements("/users", filters=filters)
            if u.get("login") == login and not u.get("admin")
        ]
        if found:
            return int(found[0]["id"])
        try:
            user = api.post(
                "/users",
                {
                    **COLLEAGUE,
                    "email": f"{login}@example.test",
                    "status": "active",
                    "password": secrets.token_urlsafe(24) + "aA1!",
                },
            )
        except ApiError as exc:
            # Another run's relay created it in between: read it again.
            if exc.status != 422 or attempt:
                raise
            continue
        return int(user["id"])
    raise AssertionError("unreachable")


def record_project(
    state_dir: Path, url: str, project: dict[str, Any], case: str
) -> None:
    """Note a run's project and the instance it is on, for the clean-up."""
    line = json.dumps(
        {
            "url": url,
            "id": project["id"],
            "identifier": project["identifier"],
            "case": case,
        }
    )
    with open(state_dir / "projects.jsonl", "a", encoding="utf-8") as f:
        file_lock.lock(f.fileno())
        f.write(line + "\n")
