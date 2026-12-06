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

- ``env.json``: the container's URL and an admin API key (mode 600);
- ``pool.json``: the pool users and their keys (mode 600);
- ``slots/<n>.lock``: held by the relay that uses slot n;
- ``projects.jsonl``: every project a run created, for the cleanup.
"""

import fcntl
import json
import os
import secrets
import time
from pathlib import Path
from typing import IO, Any

from .opapi import Api

ENV_URL = "OPENPROJECT_EVAL_URL"
ENV_KEY = "OPENPROJECT_EVAL_API_KEY"


def write_private(path: Path, data: Any) -> None:
    """Write JSON readable by the owner only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1)


def load_env(state_dir: Path) -> dict[str, str]:
    """The container URL and admin key: the environment, else env.json."""
    url, key = os.getenv(ENV_URL), os.getenv(ENV_KEY)
    if url and key:
        return {"url": url, "admin_api_key": key}
    path = state_dir / "env.json"
    if not path.is_file():
        raise SystemExit(
            f"no OpenProject for the evals: set {ENV_URL} and {ENV_KEY}, or run "
            "scripts/run_evals.py --setup (docs/agent-evals.md)"
        )
    data = json.loads(path.read_text())
    return {"url": data["url"], "admin_api_key": data["admin_api_key"]}


def load_pool(state_dir: Path) -> list[dict[str, Any]]:
    path = state_dir / "pool.json"
    if not path.is_file():
        return []
    return list(json.loads(path.read_text())["slots"])


def claim_slot(state_dir: Path, slots: int, wait: float = 120.0) -> tuple[int, IO[str]]:
    """Lock a free pool slot; the lock lasts as long as the returned file is open."""
    lock_dir = state_dir / "slots"
    lock_dir.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + wait
    while True:
        for n in range(slots):
            f = open(lock_dir / f"{n}.lock", "a+")  # noqa: SIM115 (held open)
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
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
    identifier = f"op-eval-{slot}-{secrets.token_hex(3)}"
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


def record_project(state_dir: Path, project: dict[str, Any], case: str) -> None:
    line = json.dumps(
        {"id": project["id"], "identifier": project["identifier"], "case": case}
    )
    with open(state_dir / "projects.jsonl", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(line + "\n")
