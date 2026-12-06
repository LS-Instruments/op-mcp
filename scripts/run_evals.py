"""Run the agent evals of the plugin's skill (docs/agent-evals.md, #245).

`claude plugin eval` runs the cases in plugins/op-mcp/evals/ against op-mcp
from this checkout and a disposable OpenProject, on your Claude subscription:

    uv run python scripts/run_evals.py --setup
        Once per test container: an admin API key and a pool of non-admin
        users for the runs, in .op-evals/ (git-ignored). Takes the URL and
        admin key from OPENPROJECT_EVAL_URL and OPENPROJECT_EVAL_API_KEY, or
        mints a key in the running container named after
        OPENPROJECT_DOCKER_IMAGE (it never starts one).
    uv run python scripts/run_evals.py [--case GLOB] [--runs N]
            [--ablation with-without|none] [--no-server-only]
            [--max-cost-usd USD] [--concurrency N] [--model MODEL]
        Stages the plugin with the test server, runs the suite, deletes the
        runs' projects and prints a summary with the scores, the deltas and
        the token use; everything else stays in .op-evals/results/<time>/.

The plugin is staged twice, both with op-mcp from this checkout as its only
MCP server (`op-test`) and never the released package: `with-skill` holds the
skill, `server-only` doesn't. `--ablation with-without` adds the harness's
no-plugin arm (no skill and no server); the skill's own effect is the
difference between `with-skill` and `server-only`.

The report is never published (`--no-publish`), and ANTHROPIC_API_KEY is
removed from the environment of `claude`, so the runs use the subscription.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "op-mcp"
STATE = ROOT / ".op-evals"
SERVER = "op-test"
PLUGIN_NAME = "op-mcp"
TOOL_PREFIX = f"mcp__plugin_{PLUGIN_NAME}_{SERVER}"

sys.path.insert(0, str(ROOT / "tests"))

from agent_evals import sandbox  # noqa: E402
from agent_evals.opapi import Api  # noqa: E402


def _progress(message: str) -> None:
    print(f"[run_evals] {message}", file=sys.stderr, flush=True)


# Set-up -------------------------------------------------------------------------


def _container() -> str:
    import openproject_container as oc

    image = os.getenv("OPENPROJECT_DOCKER_IMAGE", oc.DEFAULT_IMAGE)
    name = oc.container_name(image)
    if not oc._is_running(name):
        raise SystemExit(
            f"container {name} isn't running; this script never starts one "
            "(start it with the integration tests, OPENPROJECT_DOCKER_KEEP=1)"
        )
    return name


def _mint(container: str, logins: list[str | None]) -> dict[str | None, str]:
    """API keys for these users (None: the first admin), in one rails runner."""
    import openproject_container as oc

    finds = [
        "User.where(admin: true).order(:id).first"
        if login is None
        else f"User.find_by!(login: {json.dumps(login)})"
        for login in logins
    ]
    ruby = "; ".join(
        f'puts "TOKEN{i}=#{{Token::API.create!(user: {find}).plain_value}}"'
        for i, find in enumerate(finds)
    )
    _progress(f"minting {len(logins)} API key(s) in {container} (rails runner)")
    out = oc.rails_runner(container, ruby, timeout=900).stdout
    keys: dict[str | None, str] = {}
    for i, login in enumerate(logins):
        match = re.search(rf"^TOKEN{i}=(\S+)$", out, re.M)
        if not match:
            raise SystemExit(f"could not mint a key for {login or 'the admin'}")
        keys[login] = match.group(1)
    return keys


def setup(pool_size: int) -> None:
    STATE.mkdir(mode=0o700, exist_ok=True)
    url, key = os.getenv(sandbox.ENV_URL), os.getenv(sandbox.ENV_KEY)
    container = None
    env_path = STATE / "env.json"
    if url and key:
        sandbox.write_private(env_path, {"url": url, "admin_api_key": key})
    elif not env_path.is_file():
        import openproject_container as oc

        container = _container()
        port = oc._published_port(container)
        url = f"http://127.0.0.1:{port}"
        key = _mint(container, [None])[None]
        sandbox.write_private(
            env_path, {"url": url, "admin_api_key": key, "container": container}
        )
    env = sandbox.load_env(STATE)
    admin = Api(env["url"], env["admin_api_key"])
    root = admin.get("")
    _progress(f"OpenProject {root.get('coreVersion', '?')} at {env['url']}")

    slots = sandbox.load_pool(STATE)
    missing = pool_size - len(slots)
    if missing > 0:
        import secrets

        new = []
        for _ in range(missing):
            login = f"op-eval-{secrets.token_hex(4)}"
            user = admin.post(
                "/users",
                {
                    "login": login,
                    "email": f"{login}@example.test",
                    "firstName": "Eval",
                    "lastName": login,
                    "status": "active",
                    "password": secrets.token_urlsafe(24) + "aA1!",
                },
            )
            new.append({"login": login, "user_id": user["id"]})
        container = (
            container
            or json.loads(env_path.read_text()).get("container")
            or _container()
        )
        keys = _mint(container, [u["login"] for u in new])
        for user in new:
            user["api_key"] = keys[user["login"]]
        slots += new
        sandbox.write_private(STATE / "pool.json", {"url": env["url"], "slots": slots})
    _progress(f"pool: {len(slots)} non-admin user(s)")


# Staging --------------------------------------------------------------------------


def stage(arm: str, with_skill: bool, work: Path) -> Path:
    """A copy of the plugin whose only MCP server is the test server."""
    target = work / "stage" / arm / PLUGIN_NAME
    if target.exists():
        shutil.rmtree(target)
    (target / ".claude-plugin").mkdir(parents=True)
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
    uv = shutil.which("uv") or "uv"
    staged = {
        "name": PLUGIN_NAME,
        "version": manifest["version"],
        "description": f"op-mcp eval stage ({arm}): op-mcp from {ROOT}",
        "mcpServers": {
            SERVER: {
                "command": sys.executable,
                "args": [
                    "-m",
                    "agent_evals.proxy",
                    "--state-dir",
                    str(STATE),
                    "--repo",
                    str(ROOT),
                    "--uv",
                    uv,
                ],
                "env": {
                    "PYTHONPATH": str(ROOT / "tests"),
                    "UV_CACHE_DIR": _uv_dir("cache", "dir"),
                    "UV_PYTHON_INSTALL_DIR": _uv_dir("python", "dir"),
                },
            }
        },
    }
    (target / ".claude-plugin" / "plugin.json").write_text(json.dumps(staged, indent=2))
    if with_skill:
        shutil.copytree(PLUGIN / "skills", target / "skills")
    shutil.copytree(
        PLUGIN / "evals", target / "evals", ignore=shutil.ignore_patterns("results")
    )
    return target


def _uv_dir(*args: str) -> str:
    return subprocess.run(
        ["uv", *args], capture_output=True, text=True, check=True
    ).stdout.strip()


# Running ----------------------------------------------------------------------------


def run_suite(
    plugin: Path,
    arm: str,
    ablation: str,
    out: Path,
    work: Path,
    args: argparse.Namespace,
    budget: float,
) -> dict[str, Any] | None:
    tmp = work / "runs" / arm
    tmp.mkdir(parents=True)
    result = out / f"{arm}.json"
    command = [
        "claude",
        "plugin",
        "eval",
        str(plugin),
        "--trust-plugin",
        "--no-publish",
        "--mocks",
        "off",
        "--allow-tools",
        TOOL_PREFIX,
        "--ablation",
        ablation,
        "--runs",
        str(args.runs),
        "--concurrency",
        str(args.concurrency),
        "--max-cost-usd",
        f"{budget:.2f}",
        "--threshold",
        str(args.threshold),
        "--keep-temp",
        "--json",
        str(result),
        "--report",
        str(out / f"{arm}.html"),
        "--output-dir",
        str(out / arm),
    ]
    if args.model:
        command += ["--model", args.model]
    if args.judge_model:
        command += ["--judge-model", args.judge_model]
    for glob in args.case or []:
        command += ["--case", glob]
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    env["TMPDIR"] = str(tmp)
    _progress(f"{arm}: {' '.join(command[3:])}")
    started = time.monotonic()
    code = subprocess.run(command, env=env, cwd=work).returncode
    _progress(f"{arm}: exit {code} after {time.monotonic() - started:.0f}s")
    if not result.is_file():
        return None
    data: dict[str, Any] = json.loads(result.read_text())
    return data


def _trace_facts(trace: Path) -> dict[str, Any]:
    """Token use and the MCP servers and tools a run could reach, from its trace."""
    facts: dict[str, Any] = {
        "tokens": {"input": 0, "cache_creation": 0, "cache_read": 0, "output": 0},
        "mcp_servers": None,
        "foreign_tools": [],
        "skill_used": False,
    }
    if not trace.is_file():
        return facts
    foreign = set()
    for line in trace.read_text().splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "system" and event.get("subtype") == "init":
            facts["mcp_servers"] = [s.get("name") for s in event.get("mcp_servers", [])]
            for tool in event.get("tools", []):
                if tool.startswith("mcp__") and not tool.startswith(TOOL_PREFIX + "__"):
                    foreign.add(tool)
        if event.get("type") == "assistant":
            for block in event.get("message", {}).get("content", []):
                name = block.get("name", "") if isinstance(block, dict) else ""
                if name == "Skill":
                    facts["skill_used"] = True
                if name.startswith("mcp__") and not name.startswith(TOOL_PREFIX + "__"):
                    foreign.add(name)
        if event.get("type") == "result":
            # Per model, subagents included; the session's usage otherwise.
            per_model = list((event.get("modelUsage") or {}).values())
            usage = event.get("usage", {})
            tokens = facts["tokens"]
            if per_model:
                for model in per_model:
                    tokens["input"] += model.get("inputTokens", 0)
                    tokens["cache_creation"] += model.get("cacheCreationInputTokens", 0)
                    tokens["cache_read"] += model.get("cacheReadInputTokens", 0)
                    tokens["output"] += model.get("outputTokens", 0)
            else:
                tokens["input"] += usage.get("input_tokens", 0)
                tokens["cache_creation"] += usage.get("cache_creation_input_tokens", 0)
                tokens["cache_read"] += usage.get("cache_read_input_tokens", 0)
                tokens["output"] += usage.get("output_tokens", 0)
    facts["foreign_tools"] = sorted(foreign)
    return facts


def summarize(results: dict[str, dict[str, Any]], out: Path) -> str:
    rows = []
    isolation = []
    totals: dict[str, float] = {}
    scores: dict[tuple[str, str], float] = {}
    for label, data in results.items():
        for case in data.get("cases", []):
            for arm, runs in case.get("arms", {}).items():
                name = label if arm == "with" else f"{label}/no-plugin"
                done = [r for r in runs if r]
                if not done:
                    continue
                facts = [_trace_facts(Path(r.get("tracePath") or "")) for r in done]
                tok = {
                    k: sum(f["tokens"][k] for f in facts) for k in facts[0]["tokens"]
                }
                cost = sum(r.get("costUsd", 0) + r.get("judgeCostUsd", 0) for r in done)
                totals[name] = totals.get(name, 0) + cost
                mean = sum(r.get("score", 0) for r in done) / len(done)
                scores[(case["name"], name)] = mean
                n = len(done)
                rows.append(
                    f"| {case['name']} | {name} | {mean:.2f} | {n} | "
                    f"{sum(r.get('turns', 0) for r in done) / n:.0f} | "
                    f"{tok['input'] // n} / {tok['cache_creation'] // n} / "
                    f"{tok['cache_read'] // n} / {tok['output'] // n} | "
                    f"{cost / n:.2f} | {sum(f['skill_used'] for f in facts)}/{n} |"
                )
                for r, f in zip(done, facts, strict=True):
                    servers = f["mcp_servers"]
                    ok = (
                        servers is not None
                        and set(servers) <= {f"plugin:{PLUGIN_NAME}:{SERVER}"}
                        and not f["foreign_tools"]
                    )
                    isolation.append(
                        f"- {case['name']} / {name}: "
                        f"{'ok' if ok else 'NOT ISOLATED'}: MCP servers {servers}, "
                        f"other MCP tools {f['foreign_tools'] or 'none'}"
                        + ("" if r.get("tracePath") else " (no trace)")
                    )
    lines = [
        "| Case | Arm | Score | Runs | Turns | Tokens per run: input / cache write / "
        "cache read / output | Cost per run (USD equivalent) | Skill loaded |",
        "|---|---|---|---|---|---|---|---|",
        *rows,
        "",
    ]
    deltas = []
    for case in sorted({c for c, _ in scores}):
        with_skill = scores.get((case, "with-skill"))
        server = scores.get((case, "server-only"))
        none = scores.get((case, "with-skill/no-plugin"))
        parts = []
        if with_skill is not None and server is not None:
            parts.append(f"skill delta {with_skill - server:+.2f}")
        if with_skill is not None and none is not None:
            parts.append(f"plugin delta {with_skill - none:+.2f}")
        if parts:
            deltas.append(f"- {case}: " + ", ".join(parts))
    if deltas:
        lines += ["Deltas (with-skill minus the other arm):", *deltas, ""]
    lines += [
        "Total cost (USD equivalent): "
        + ", ".join(f"{k} {v:.2f}" for k, v in totals.items()),
        "",
        "Isolation (from each run's trace):",
        *isolation,
        "",
    ]
    text = "\n".join(lines)
    (out / "summary.md").write_text(text)
    return text


# Clean-up --------------------------------------------------------------------------


def cleanup_projects(first_line: int) -> None:
    path = STATE / "projects.jsonl"
    if not path.is_file():
        return
    lines = path.read_text().splitlines()[first_line:]
    ids = [json.loads(line)["id"] for line in lines if line.strip()]
    if not ids:
        return
    import openproject_container as oc

    env = sandbox.load_env(STATE)
    instance = oc.OpenProjectInstance(url=env["url"], api_key=env["admin_api_key"])
    _progress(f"deleting the runs' {len(ids)} project(s), one at a time")
    try:
        instance.delete_projects(ids)
    except oc.OpenProjectHarnessError as exc:
        _progress(f"clean-up incomplete: {exc}")


def remove_work(work: Path) -> None:
    """The staged plugins and the run directories --keep-temp kept (sealed
    read-only by the harness), once their traces are summarized."""
    if not work.exists():
        return
    for path in [work, *work.rglob("*")]:
        if path.is_dir() and not path.is_symlink():
            path.chmod(stat.S_IRWXU)
    shutil.rmtree(work)


def _project_lines() -> int:
    path = STATE / "projects.jsonl"
    return len(path.read_text().splitlines()) if path.is_file() else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--setup", action="store_true", help="prepare .op-evals/ and exit"
    )
    parser.add_argument(
        "--pool", type=int, default=4, help="--setup: pool users (default 4)"
    )
    parser.add_argument("--case", action="append", help="case name glob (repeatable)")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument(
        "--ablation", choices=["with-without", "none"], default="with-without"
    )
    parser.add_argument(
        "--no-server-only",
        action="store_true",
        help="skip the server-only arm (then there is no skill delta)",
    )
    parser.add_argument("--max-cost-usd", type=float, default=15.0)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--judge-model", default=None)
    parser.add_argument("--threshold", type=float, default=0.0)
    parser.add_argument("--keep-traces", action="store_true")
    parser.add_argument("--keep-projects", action="store_true")
    args = parser.parse_args(argv)

    if args.setup:
        setup(max(args.pool, args.concurrency))
        return 0
    if os.environ.get("ANTHROPIC_API_KEY"):
        _progress(
            "ANTHROPIC_API_KEY is set: not passed on, the runs use the subscription"
        )
    pool = sandbox.load_pool(STATE)
    if len(pool) < args.concurrency:
        raise SystemExit(
            f"the pool has {len(pool)} user(s) for --concurrency {args.concurrency}: "
            f"run --setup --pool {args.concurrency}"
        )
    sandbox.load_env(STATE)

    out = STATE / "results" / time.strftime("%Y%m%dT%H%M%S")
    out.mkdir(parents=True)
    # Outside the checkout: the runs mustn't sit in a git repository.
    work = Path(tempfile.mkdtemp(prefix="op-evals-"))
    first = _project_lines()
    results: dict[str, dict[str, Any]] = {}
    spent = 0.0
    arms = [("with-skill", True, args.ablation)]
    if not args.no_server_only:
        arms.append(("server-only", False, "none"))
    try:
        for arm, with_skill, ablation in arms:
            budget = args.max_cost_usd - spent
            if budget <= 0:
                _progress(f"{arm}: skipped, --max-cost-usd {args.max_cost_usd} spent")
                break
            plugin = stage(arm, with_skill, work)
            data = run_suite(plugin, arm, ablation, out, work, args, budget)
            if data is None:
                continue
            results[arm] = data
            spent += float(data.get("costUsd") or 0)
        print(summarize(results, out))
        print(f"Results: {out}")
    finally:
        if not args.keep_projects:
            cleanup_projects(first)
        if args.keep_traces:
            _progress(f"staged plugins and run directories kept in {work}")
        else:
            remove_work(work)
    return 0


if __name__ == "__main__":
    sys.exit(main())
