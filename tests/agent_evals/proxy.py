"""The MCP server of the eval runs: op-mcp from this checkout, behind a stdio relay.

The staged plugin (scripts/run_evals.py) starts this as its only MCP server,
``op-test``. It

1. takes a pool user and creates the run's project, seeded with the case's
   start state (``EVAL_OP_CASE``, set in the case's ``case.yaml``); set-up
   fails if the project lacks a type the case's earlier turn names
   (``history.TYPES_NAMED``);
2. starts ``uv run --directory <repo> op-mcp`` with that user's key, and
   passes the MCP messages through unchanged;
3. after every tool call, and before the agent sees its answer, writes into
   the run directory (the current directory); after a call of a tool that
   writes, it first reads the project back with the admin key:

   - ``op-eval/run.json``: the project, the pool slot, the server command and
     the version op-mcp reported;
   - ``op-eval/seed.json`` and ``op-eval/state.json``: the start state and
     the latest one;
   - ``op-eval/calls.jsonl``: every tool call, its arguments, whether it
     writes and whether it failed;
   - ``op-eval/checks.txt``: the case's checks on the latest state and the
     calls so far (whether the agent read its writes back, say), or
     ``FAIL set-up: <why>`` if the sandbox couldn't be set up;
   - ``op-eval/error.txt``: the traceback of a failed set-up or relay step.

So the files hold the final state as soon as the agent's last write
returns, and the checks the calls after it, and the graders read them after
the run.

With ``--text-only`` the agent reads what Claude Desktop's reads (#634): each
answer loses its structured part (JSON), and each tool the schema that
promises one. Claude Code gives its model the JSON when there is one, Desktop
the text (ADR 0006).

Nothing here talks to the
model or to any other MCP server.

Run as ``python -m agent_evals.proxy --state-dir ... --repo ... --uv ...``
with ``tests/`` on PYTHONPATH.
"""

import argparse
import json
import os
import subprocess
import sys
import threading
import traceback
from pathlib import Path
from typing import IO, Any

from . import cases, checks, history, plan, sandbox, snapshot
from .opapi import Api

OUT = Path("op-eval")
_WRITE_PREFIXES = ("create_", "update_", "delete_", "add_", "upload_")


def _write(path: Path, text: str) -> None:
    """Replace a file atomically, so a grader never reads half of it."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _dump(data: Any) -> str:
    return json.dumps(data, indent=1, sort_keys=True) + "\n"


def check_types(api: Api, project_id: int, case: str) -> None:
    """Fail set-up when the project lacks a type the case's history names.

    The approved change set of a two-turn case names types; an agent that
    doesn't find one stops and asks, which the skill allows, and the run
    scores 0 for a reason that isn't the agent's.
    """
    names = history.TYPES_NAMED.get(case, ())
    if not names:
        return
    available = [str(t["name"]) for t in api.elements(f"/projects/{project_id}/types")]
    missing = [name for name in names if name not in available]
    if missing:
        raise RuntimeError(
            f"the project has no type {', '.join(missing)}, which the history of "
            f"{case} names (tests/agent_evals/history.py); its types: "
            f"{', '.join(available) or 'none'}"
        )


def without_json(message: dict[str, Any]) -> dict[str, Any]:
    """An answer of the server without its structured part, or, for a list of
    tools, without the schemas that promise one: a client may refuse a tool's
    answer that lacks what its schema promises. Anything else is unchanged."""
    result = message.get("result")
    if not isinstance(result, dict):
        return message
    slim = {k: v for k, v in result.items() if k != "structuredContent"}
    if isinstance(result.get("tools"), list):
        slim["tools"] = [
            {k: v for k, v in tool.items() if k != "outputSchema"}
            for tool in result["tools"]
        ]
    return {**message, "result": slim}


class Relay:
    text_only = False

    def __init__(self, args: argparse.Namespace) -> None:
        self.text_only = args.text_only
        self.state_dir = Path(args.state_dir)
        self.repo = Path(args.repo)
        self.uv = args.uv
        self.case_name = os.environ.get("EVAL_OP_CASE", "")
        if self.case_name not in cases.CASES:
            raise SystemExit(
                f"agent_evals.proxy: unknown EVAL_OP_CASE {self.case_name!r}"
            )
        self.case = cases.CASES[self.case_name]
        env = sandbox.load_env(self.state_dir)
        self.admin = Api(env["url"], env["admin_api_key"])
        self.url = env["url"]
        self.ready = threading.Event()
        self.failed: str | None = None
        self.out_lock = threading.Lock()
        self.pending: dict[Any, tuple[str, dict[str, Any]]] = {}
        self.list_requests: set[Any] = set()
        self.init_requests: set[Any] = set()
        self.read_only: dict[str, bool] = {}
        self.calls: list[dict[str, Any]] = []
        self.seed: dict[str, Any] | None = None
        self.now: dict[str, Any] | None = None
        self.project: dict[str, Any] | None = None
        self.run_info: dict[str, Any] = {"case": self.case_name}
        OUT.mkdir(exist_ok=True)

    # Set-up --------------------------------------------------------------

    def claim(self) -> dict[str, Any]:
        pool = sandbox.load_pool(self.state_dir, self.url)
        if not pool:
            raise SystemExit(
                "agent_evals.proxy: no pool users; run scripts/run_evals.py --setup"
            )
        slot, self._lock = sandbox.claim_slot(self.state_dir, len(pool))
        user = pool[slot]
        self.run_info.update(slot=slot, user_id=user["user_id"], login=user["login"])
        return user

    def provision(self, user: dict[str, Any]) -> None:
        try:
            sandbox.detach(self.admin, user["user_id"])
            project = sandbox.create_project(
                self.admin, plan.PROJECT_NAME, self.run_info["slot"]
            )
            sandbox.record_project(self.state_dir, self.url, project, self.case_name)
            self.project = project
            sandbox.add_member(
                self.admin, project["id"], user["user_id"], sandbox.role_id(self.admin)
            )
            check_types(self.admin, project["id"], self.case_name)
            cases.SEEDS[self.case.seed](self.admin, project["id"])
            self.seed = snapshot.take(self.admin, project["id"])
            self.run_info.update(
                project_id=project["id"],
                project_identifier=project["identifier"],
                seed=self.case.seed,
            )
            _write(OUT / "seed.json", _dump(self.seed))
            self.refresh()
        except Exception as exc:  # reported in the run directory and to the agent
            self.failed = f"eval sandbox set-up failed: {exc}"
            _write(OUT / "error.txt", traceback.format_exc())
            # Every check fails, and checks.txt, which the runner keeps, says why.
            _write(OUT / "checks.txt", f"FAIL set-up: {exc}\n")
            print(f"agent_evals.proxy: {self.failed}", file=sys.stderr, flush=True)
        finally:
            _write(OUT / "run.json", _dump(self.run_info))
            self.ready.set()

    # State ----------------------------------------------------------------

    def refresh(self) -> None:
        """Read the project back, then re-render the checks."""
        if self.seed is None or self.project is None:
            return
        try:
            self.now = snapshot.take(self.admin, self.project["id"])
        except Exception as exc:
            self.now = None
            _write(OUT / "checks.txt", f"FAIL snapshot: {exc}\n")
            return
        _write(OUT / "state.json", _dump(self.now))
        self.render()

    def render(self) -> None:
        """The checks on the latest state and every call so far."""
        if self.seed is None or self.now is None:
            return
        _write(
            OUT / "checks.txt",
            checks.render(self.case.checker(self.seed, self.now, self.calls)),
        )

    def is_write(self, tool: str) -> bool:
        if tool in self.read_only:
            return not self.read_only[tool]
        return tool.startswith(_WRITE_PREFIXES)

    # Relay ------------------------------------------------------------------

    def send(self, stream: IO[bytes], message: dict[str, Any]) -> None:
        with self.out_lock:
            stream.write(json.dumps(message).encode() + b"\n")
            stream.flush()

    def client_to_server(self, child: subprocess.Popen[bytes]) -> None:
        assert child.stdin is not None
        for line in sys.stdin.buffer:
            try:
                msg = json.loads(line)
            except ValueError:
                msg = None
            if isinstance(msg, dict) and "id" in msg:
                method = msg.get("method")
                if method == "tools/call":
                    self.ready.wait()
                    params = msg.get("params") or {}
                    if self.failed:
                        self.send(
                            sys.stdout.buffer,
                            {
                                "jsonrpc": "2.0",
                                "id": msg["id"],
                                "error": {"code": -32603, "message": self.failed},
                            },
                        )
                        continue
                    self.pending[msg["id"]] = (
                        str(params.get("name", "")),
                        params.get("arguments") or {},
                    )
                elif method == "tools/list":
                    self.list_requests.add(msg["id"])
                elif method == "initialize":
                    self.init_requests.add(msg["id"])
            child.stdin.write(line)
            child.stdin.flush()
        child.stdin.close()

    def on_response(self, msg: dict[str, Any]) -> None:
        rid = msg.get("id")
        result = msg.get("result") or {}
        if rid in self.list_requests:
            self.list_requests.discard(rid)
            for tool in result.get("tools", []):
                hint = (tool.get("annotations") or {}).get("readOnlyHint")
                self.read_only[tool["name"]] = hint is True
        elif rid in self.init_requests:
            self.init_requests.discard(rid)
            self.run_info["server_info"] = result.get("serverInfo")
            _write(OUT / "run.json", _dump(self.run_info))
        elif rid in self.pending:
            tool, arguments = self.pending.pop(rid)
            call = {
                "tool": tool,
                "arguments": arguments,
                "write": self.is_write(tool),
                "error": bool("error" in msg or result.get("isError")),
            }
            self.calls.append(call)
            with open(OUT / "calls.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(call) + "\n")
            if call["write"]:
                self.refresh()
            else:
                self.render()

    def run(self) -> int:
        user = self.claim()
        command = [self.uv, "run", "--directory", str(self.repo), "op-mcp"]
        # An empty settings file: no .env of the checkout is read.
        env_file = self.state_dir / "op-mcp.env"
        env_file.touch()
        command += ["--env-file", str(env_file)]
        self.run_info["command"] = command
        env = dict(os.environ)
        for name in list(env):
            if name.startswith(("OPENPROJECT_", "EVAL_")):
                del env[name]
        env.update(OPENPROJECT_URL=self.url, OPENPROJECT_API_KEY=user["api_key"])
        child = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env
        )
        threading.Thread(target=self.provision, args=(user,), daemon=True).start()
        threading.Thread(
            target=self.client_to_server, args=(child,), daemon=True
        ).start()
        assert child.stdout is not None
        for line in child.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                msg = None
            if isinstance(msg, dict) and "id" in msg and "method" not in msg:
                try:
                    self.on_response(msg)
                except Exception:
                    _write(OUT / "error.txt", traceback.format_exc())
                if self.text_only:
                    line = json.dumps(without_json(msg)).encode() + b"\n"
            with self.out_lock:
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()
        return child.wait()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--uv", default="uv")
    parser.add_argument("--text-only", action="store_true")
    return Relay(parser.parse_args(argv)).run()


if __name__ == "__main__":
    sys.exit(main())
