"""Run the agent evals of the plugin's skill (docs/agent-evals.md, #245).

`claude plugin eval` runs the cases in tests/agent_evals/evals/ against
op-mcp from this checkout and the shared OpenProject test container, on your
Claude subscription:

    uv run python scripts/run_evals.py --setup [--pool N]
        Once per test container: binds .op-evals/ (git-ignored) to the
        running container named after OPENPROJECT_DOCKER_IMAGE (or the one
        .op-evals/ already names; it never starts one), mints an admin API
        key in it and makes a pool of non-admin users with keys. Nothing is
        read from an OpenProject URL or key in the environment.
    uv run python scripts/run_evals.py [--case GLOB] [--runs N]
            [--ablation with-without|none] [--no-server-only]
            [--max-cost-usd USD] [--concurrency N] [--model MODEL]
        Checks the Claude login, stages the plugin with the test server and
        the cases --case selects (each a glob on the case's name; all without
        it; a glob that matches no case stops the runner), runs the suite,
        deletes the runs' projects and run directories and prints a summary
        with the scores, the deltas, the token use, the isolation of each
        run and the checks that failed; the rest stays in
        .op-evals/results/<time>/, each run's op-eval/ files (the checks,
        the calls, the states) in runs/<arm>/<case>/run-<n>/op-eval/.
        Exits 1 if a run wasn't isolated.

The plugin is staged twice, both with op-mcp from this checkout as its only
MCP server (`op-test`) and never the released package: `with-skill` holds the
skill, `server-only` doesn't. `--ablation with-without` adds the harness's
no-plugin arm (no skill and no server); the skill's own effect is the
difference between `with-skill` and `server-only`.

The runner always passes `--no-publish` to `claude plugin eval` (no option
turns publishing on). It removes ANTHROPIC_API_KEY and ANTHROPIC_AUTH_TOKEN
from the environment of `claude`, refuses to start with a CLAUDE_CODE_USE_*
provider switch set, and refuses unless `claude auth status` reports a
claude.ai subscription login.
"""

from __future__ import annotations

import argparse
import fnmatch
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
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "op-mcp"
CASES = ROOT / "tests" / "agent_evals" / "evals"
STATE = ROOT / ".op-evals"
SERVER = "op-test"
PLUGIN_NAME = "op-mcp"
TOOL_PREFIX = f"mcp__plugin_{PLUGIN_NAME}_{SERVER}"
# Where `claude plugin eval` puts its run directories (e-XXXX): /tmp on macOS,
# whatever TMPDIR says elsewhere (the runner's work directory).
SCAFFOLD_BASE: Path | None = Path("/tmp") if sys.platform == "darwin" else None

sys.path.insert(0, str(ROOT / "tests"))

from agent_evals import sandbox  # noqa: E402
from agent_evals.opapi import Api, ApiError  # noqa: E402


def _progress(message: str) -> None:
    print(f"[run_evals] {message}", file=sys.stderr, flush=True)


# Set-up -------------------------------------------------------------------------


def _container(recorded: str | None = None) -> str:
    """The running test container: OPENPROJECT_DOCKER_IMAGE's, else ``recorded``."""
    import openproject_container as oc

    image = os.getenv("OPENPROJECT_DOCKER_IMAGE")
    if image:
        name = oc.container_name(image)
    else:
        name = recorded or oc.container_name(oc.DEFAULT_IMAGE)
    if not oc._is_running(name):
        raise SystemExit(
            f"container {name} isn't running; this script never starts one "
            "(start it with the integration tests, OPENPROJECT_DOCKER_KEEP=1, "
            "and name its image in OPENPROJECT_DOCKER_IMAGE)"
        )
    return name


def _container_url(container: str) -> str:
    """The container's OpenProject, on the port it publishes on 127.0.0.1."""
    import openproject_container as oc

    port = oc._published_port(container)
    if port is None:
        raise SystemExit(f"container {container} publishes no port for OpenProject")
    return f"http://127.0.0.1:{port}"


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
    _progress(
        f"minting {len(logins)} API key(s) in {container} (rails runner, a few minutes)"
    )
    out = oc.rails_runner(container, ruby, timeout=900).stdout
    keys: dict[str | None, str] = {}
    for i, login in enumerate(logins):
        match = re.search(rf"^TOKEN{i}=(\S+)$", out, re.M)
        if not match:
            raise SystemExit(f"could not mint a key for {login or 'the admin'}")
        keys[login] = match.group(1)
    return keys


def setup(pool_size: int) -> None:
    """Bind .op-evals/ to the running test container, then fill the pool.

    The container is resolved before anything is written, to it or to
    .op-evals/. Each new pool user is recorded before its key is minted, so
    a failed mint leaves no unrecorded user behind: the next --setup mints
    the missing keys.
    """
    STATE.mkdir(mode=0o700, exist_ok=True)
    env_path = STATE / "env.json"
    previous = (
        json.loads(env_path.read_text(encoding="utf-8")) if env_path.is_file() else None
    )
    recorded = (previous or {}).get("container")
    container = _container(recorded)
    if previous is not None and recorded != container:
        raise SystemExit(
            f"{env_path} is for {recorded or 'an instance without a container'}, "
            f"not {container}: remove .op-evals/env.json and .op-evals/pool.json "
            "to set up for it"
        )
    url = _container_url(container)
    key = previous["admin_api_key"] if previous else _mint(container, [None])[None]
    sandbox.write_private(
        env_path, {"url": url, "admin_api_key": key, "container": container}
    )
    admin = Api(url, key)
    root = admin.get("")
    _progress(f"OpenProject {root.get('coreVersion', '?')} in {container} at {url}")

    pool_path = STATE / "pool.json"
    slots: list[dict[str, Any]] = (
        list(json.loads(pool_path.read_text(encoding="utf-8"))["slots"])
        if pool_path.is_file()
        else []
    )
    import secrets

    for _ in range(pool_size - len(slots)):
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
        slots.append({"login": login, "user_id": user["id"]})
        sandbox.write_private(pool_path, {"url": url, "slots": slots})
    unkeyed = [s for s in slots if not s.get("api_key")]
    if unkeyed:
        keys = _mint(container, [s["login"] for s in unkeyed])
        for slot in unkeyed:
            slot["api_key"] = keys[slot["login"]]
    sandbox.write_private(pool_path, {"url": url, "slots": slots})
    _progress(f"pool: {len(slots)} non-admin user(s)")


def check_instance() -> dict[str, str]:
    """env.json's test container, still running and on its recorded URL."""
    env = sandbox.load_env(STATE)
    container = _container(env["container"])
    if container != env["container"]:
        raise SystemExit(
            f".op-evals/ is for {env['container']}, but OPENPROJECT_DOCKER_IMAGE "
            f"names {container}: unset it, or run --setup for that container"
        )
    url = _container_url(container)
    if urlsplit(url)[1:3] != urlsplit(env["url"])[1:3]:
        raise SystemExit(
            f"{container} is now at {url}, not {env['url']}: run --setup again"
        )
    return env


# Claude -------------------------------------------------------------------------

# Credentials that would bill the runs instead of using the subscription.
_CREDENTIALS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


def claude_env(tmp: Path | None = None) -> dict[str, str]:
    """The environment of `claude`: no API credential and no cloud provider."""
    switches = sorted(
        k
        for k, v in os.environ.items()
        if k.startswith("CLAUDE_CODE_USE_")
        and v.strip().lower() not in ("", "0", "false")
    )
    if switches:
        raise SystemExit(
            f"{', '.join(switches)} set: the evals run on a claude.ai subscription "
            "only; unset them"
        )
    env = {k: v for k, v in os.environ.items() if k not in _CREDENTIALS}
    if tmp is not None:
        env["TMPDIR"] = str(tmp)
    return env


def check_subscription() -> str:
    """Refuse unless `claude` is logged in with a claude.ai subscription.

    Removing the credentials above isn't enough on its own: an apiKeyHelper
    or a Console login would still bill the runs. Only the fields checked
    are read; the status also holds the account's email and organisation.
    """
    done = subprocess.run(
        # which: npm installs claude.cmd on Windows, found only by its full name
        [shutil.which("claude") or "claude", "auth", "status", "--json"],
        env=claude_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    try:
        status = json.loads(done.stdout)
    except ValueError:
        status = {}
    method = status.get("authMethod")
    provider = status.get("apiProvider", "firstParty")
    if not (
        status.get("loggedIn") is True
        and method == "claude.ai"
        and provider == "firstParty"
    ):
        raise SystemExit(
            f"`claude auth status` reports {method or 'no login'} through "
            f"{provider}: the evals run on a claude.ai subscription only "
            "(log in with `claude` and /login)"
        )
    return str(status.get("subscriptionType") or "subscription")


# Staging --------------------------------------------------------------------------


def _is_case(path: Path) -> bool:
    return path.is_dir() and (path / "case.yaml").is_file()


def select_cases(globs: list[str] | None) -> list[str]:
    """The cases the --case globs select, by name; all of them without one.

    The runner selects the cases itself, by staging only those: `claude
    plugin eval` takes one --case and silently keeps the last of several. A
    case's name is its directory's (tests/test_agent_evals.py checks that
    case.yaml says the same), matched like the harness's --case. A glob that
    matches no case stops the runner before anything runs, so a typo can't
    run nothing, or everything.
    """
    names = sorted(p.name for p in CASES.iterdir() if _is_case(p))
    if not globs:
        return names
    chosen = {g: [n for n in names if fnmatch.fnmatchcase(n, g)] for g in globs}
    unmatched = [g for g, matched in chosen.items() if not matched]
    if unmatched:
        raise SystemExit(
            f"--case {', '.join(unmatched)} matches no case; the cases are "
            + ", ".join(names)
        )
    return [n for n in names if any(n in matched for matched in chosen.values())]


def stage(
    arm: str,
    with_skill: bool,
    work: Path,
    cases: list[str],
    text_only: bool = False,
) -> Path:
    """A copy of the plugin whose only MCP server is the test server.

    Its evals/ has the named cases and whatever else tests/agent_evals/evals/
    holds that isn't a case. text_only: the relay drops the JSON part of each
    answer, so the agent reads what Claude Desktop's reads (#634).
    """
    target = work / "stage" / arm / PLUGIN_NAME
    if target.exists():
        shutil.rmtree(target)
    (target / ".claude-plugin").mkdir(parents=True)
    manifest = json.loads(
        (PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
    )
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
                    *(["--text-only"] if text_only else []),
                ],
                "env": {
                    "PYTHONPATH": str(ROOT / "tests"),
                    "UV_CACHE_DIR": _uv_dir("cache", "dir"),
                    "UV_PYTHON_INSTALL_DIR": _uv_dir("python", "dir"),
                },
            }
        },
    }
    (target / ".claude-plugin" / "plugin.json").write_text(
        json.dumps(staged, indent=2), encoding="utf-8"
    )
    if with_skill:
        shutil.copytree(PLUGIN / "skills", target / "skills")
    # The cases don't ship with the plugin: only the staged copy has them.
    evals = target / "evals"
    evals.mkdir()
    ignore = shutil.ignore_patterns("results")
    for entry in sorted(CASES.iterdir()):
        if entry.name == "results" or (_is_case(entry) and entry.name not in cases):
            continue
        if entry.is_dir():
            shutil.copytree(entry, evals / entry.name, ignore=ignore)
        else:
            shutil.copyfile(entry, evals / entry.name)
    return target


def _uv_dir(*args: str) -> str:
    return subprocess.run(
        ["uv", *args], capture_output=True, text=True, check=True, encoding="utf-8"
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
    # No --case: the stage holds only the selected cases (select_cases).
    # TMPDIR puts the run directories in the work directory, except on macOS,
    # where the harness uses /tmp/e-* (see run_dirs).
    env = claude_env(tmp)
    _progress(f"{arm}: {' '.join(command[3:])}")
    started = time.monotonic()
    code = subprocess.run(command, env=env, cwd=work).returncode
    _progress(f"{arm}: exit {code} after {time.monotonic() - started:.0f}s")
    if not result.is_file():
        return None
    data: dict[str, Any] = json.loads(result.read_text(encoding="utf-8"))
    return data


def _runs(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        r
        for case in data.get("cases", [])
        for runs in case.get("arms", {}).values()
        for r in runs
        if r
    ]


def suite_cost(data: dict[str, Any]) -> float:
    """A stage's cost: its agent runs (the result's costUsd) and the judge."""
    judge = sum(float(r.get("judgeCostUsd") or 0) for r in _runs(data))
    return float(data.get("costUsd") or 0) + judge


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
    for line in trace.read_text(encoding="utf-8").splitlines():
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


def _isolated(facts: dict[str, Any]) -> bool:
    """The run's init event lists the test server at most, and no other tool shows."""
    servers = facts["mcp_servers"]
    return (
        servers is not None
        and set(servers) <= {f"plugin:{PLUGIN_NAME}:{SERVER}"}
        and not facts["foreign_tools"]
    )


# Keeping the evidence ------------------------------------------------------------

# Where a run's relay writes its files, below the run directory: op-eval/ in
# the agent's working directory, <home>/cwd (agent_evals/proxy.py, OUT). The
# run directories Claude Code 2.1.311 keeps are <run>/{config,out,sealed} with
# <home> at sealed/home and sealed/ mode 000 (the harness seals them on every
# platform but Windows, unless it runs as root); older versions, and unsealed
# runs, have home/ at the top (mode 100 in older versions).
RELAY_DIRS = (
    Path("sealed") / "home" / "cwd" / "op-eval",
    Path("home") / "cwd" / "op-eval",
)
_SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
# Whether a chmod can leave a symbolic link's target alone (lchmod: macOS, not
# Linux). Where it can, a directory swapped for a link after it was checked
# gets the chmod on the link itself, never on what it points to.
_CHMOD_NOFOLLOW = os.chmod in os.supports_follow_symlinks


def _chmod_dir(path: Path, mode: int) -> None:
    """Chmod a directory just checked with lstat, not following a link."""
    os.chmod(path, mode, follow_symlinks=not _CHMOD_NOFOLLOW)


def _arm_dir(label: str, arm: str) -> str:
    """The directory of an arm's runs: the stage, or the stage's no-plugin arm."""
    return label if arm == "with" else f"{label}-no-plugin"


def evidence_dir(out: Path, label: str, arm: str, case: str, run: int) -> Path:
    """Where a run's op-eval/ files are kept in the results directory."""
    return out / "runs" / _arm_dir(label, arm) / case / f"run-{run}" / "op-eval"


def _relay_dir(root: Path) -> Path | None:
    """A run's op-eval/ directory, opened for reading; None if it isn't there.

    Tries each of RELAY_DIRS in turn. Checks the run directory itself, then
    walks each one component at a time and stops at the first symlink or
    non-directory, so nothing outside the run is chmodded or read through a
    link. The harness seals the directories on the way (sealed/ is mode 000,
    an older home/ mode 100): each is opened for its owner (u+rx) only after
    it has been checked, with the mode that one lstat saw.
    """
    if root.is_symlink() or not root.is_dir():
        return None
    for relative in RELAY_DIRS:
        path = root
        for part in relative.parts:
            path = path / part
            try:
                st = path.lstat()
            except OSError:
                break
            if not stat.S_ISDIR(st.st_mode):  # a symlink, or not a directory
                break
            if part != relative.name:
                mode = stat.S_IMODE(st.st_mode)
                _chmod_dir(path, mode | stat.S_IRUSR | stat.S_IXUSR)
        else:
            return path
    return None


def keep_evidence(label: str, data: dict[str, Any], out: Path, work: Path) -> int:
    """Copy each run's op-eval/ files into the results directory; how many runs.

    The regex graders say only "pattern not found"; the FAIL lines of
    checks.txt say why, and calls.jsonl, seed.json and state.json show what
    the agent did. The run directories are deleted afterwards (unless
    --keep-traces), so this is what is left of them. A run is found by its
    trace, only in a place run_dirs would delete; a run without a trace, or
    of the no-plugin arm (no relay), has nothing to keep. A run whose files
    can't be read or copied is reported and skipped, not counted.
    """
    kept = 0
    for case in data.get("cases", []):
        name = str(case.get("name") or "")
        if not _SAFE_NAME.fullmatch(name):
            continue
        for arm, runs in case.get("arms", {}).items():
            if arm not in ("with", "without"):
                continue
            for n, r in enumerate(runs, 1):
                trace = Path((r or {}).get("tracePath") or "")
                if trace.name != "trace.jsonl" or trace.parent.name != "out":
                    continue
                root = trace.parent.parent
                if not _run_dir_place(root, work):
                    continue
                target = evidence_dir(out, label, arm, name, n)
                try:
                    source = _relay_dir(root)
                    if source is None:
                        continue
                    files = [
                        f
                        for f in sorted(source.iterdir())
                        if f.is_file() and not f.is_symlink() and f.suffix != ".tmp"
                    ]
                    if not files:
                        continue
                    target.mkdir(parents=True, exist_ok=True)
                    for f in files:
                        shutil.copyfile(f, target / f.name)
                except OSError as exc:
                    # One run that can't be kept mustn't cost the rest of the
                    # suite: report it, drop the partial copy, and go on.
                    shutil.rmtree(target, ignore_errors=True)
                    _progress(
                        f"{label}: couldn't keep the op-eval/ files of {name} / "
                        f"{_arm_dir(label, arm)} / run-{n}: {exc}"
                    )
                    continue
                kept += 1
    return kept


def failed_checks(results: dict[str, dict[str, Any]], out: Path) -> list[str]:
    """The FAIL lines of the kept checks.txt files, one line per failed check."""
    lines = []
    for label, data in results.items():
        for case in data.get("cases", []):
            name = str(case.get("name") or "")
            if not _SAFE_NAME.fullmatch(name):
                continue
            for arm, runs in case.get("arms", {}).items():
                for n, r in enumerate(runs, 1):
                    if not r:
                        continue
                    path = evidence_dir(out, label, arm, name, n) / "checks.txt"
                    if not path.is_file():
                        continue
                    lines += [
                        f"- {name} / {_arm_dir(label, arm)} / run-{n}: {line}"
                        for line in path.read_text(encoding="utf-8").splitlines()
                        if line.startswith("FAIL ")
                    ]
    return lines


def summarize(results: dict[str, dict[str, Any]], out: Path) -> tuple[str, bool]:
    """The summary (also written to summary.md), and whether every run was isolated.

    Isolation is a condition of a valid run, not a grader: a run that could
    reach another MCP server or tool is left out of the scores and deltas.
    """
    rows = []
    isolation = []
    all_isolated = True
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
                cost = sum(
                    float(r.get("costUsd") or 0) + float(r.get("judgeCostUsd") or 0)
                    for r in done
                )
                totals[name] = totals.get(name, 0) + cost
                n = len(done)
                valid = [r for r, f in zip(done, facts, strict=True) if _isolated(f)]
                if valid:
                    mean = sum(r.get("score", 0) for r in valid) / len(valid)
                    scores[(case["name"], name)] = mean
                    score = f"{mean:.2f}"
                else:
                    score = "invalid"
                counted = str(n) if len(valid) == n else f"{len(valid)} of {n}"
                rows.append(
                    f"| {case['name']} | {name} | {score} | {counted} | "
                    f"{sum(r.get('turns', 0) for r in done) / n:.0f} | "
                    f"{tok['input'] // n} / {tok['cache_creation'] // n} / "
                    f"{tok['cache_read'] // n} / {tok['output'] // n} | "
                    f"{cost / n:.2f} | {sum(f['skill_used'] for f in facts)}/{n} |"
                )
                for r, f in zip(done, facts, strict=True):
                    ok = _isolated(f)
                    all_isolated = all_isolated and ok
                    isolation.append(
                        f"- {case['name']} / {name}: "
                        f"{'ok' if ok else 'NOT ISOLATED'}: MCP servers "
                        f"{f['mcp_servers']}, "
                        f"other MCP tools {f['foreign_tools'] or 'none'}"
                        + ("" if r.get("tracePath") else " (no trace)")
                    )
    lines = []
    if not all_isolated:
        lines += [
            "NOT ISOLATED: some runs could reach another MCP server or tool (see "
            "the isolation lines). They are left out of the scores and deltas, "
            "and the command fails.",
            "",
        ]
    lines += [
        "| Case | Arm | Score | Runs scored | Turns | Tokens per run: input / "
        "cache write / cache read / output | Cost per run (USD equivalent) | "
        "Skill loaded |",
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
        "Total cost (USD equivalent, the judge included): "
        + ", ".join(f"{k} {v:.2f}" for k, v in totals.items()),
        "",
        "Isolation (from each run's trace):",
        *isolation,
        "",
    ]
    failed = failed_checks(results, out)
    if failed:
        lines += [
            "Failed checks (each run's op-eval/checks.txt, kept in "
            "runs/<arm>/<case>/run-<n>/op-eval/):",
            *failed,
            "",
        ]
    text = "\n".join(lines)
    (out / "summary.md").write_text(text, encoding="utf-8")
    return text, all_isolated


# Clean-up --------------------------------------------------------------------------


def cleanup_projects(first_line: int, env: dict[str, str]) -> None:
    """Delete the runs' projects: only those recorded for env's instance, by the
    recorded ID and only while the project there still has the recorded
    eval identifier."""
    path = STATE / "projects.jsonl"
    if not path.is_file():
        return
    records = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()[first_line:]
        if line.strip()
    ]
    admin = Api(env["url"], env["admin_api_key"])
    ids = []
    for rec in records:
        label = f"#{rec.get('id')} {rec.get('identifier')}"
        if rec.get("url") != env["url"]:
            _progress(
                f"not deleting project {label}: recorded for "
                f"{rec.get('url') or 'no URL'}, not {env['url']}"
            )
            continue
        identifier = str(rec.get("identifier") or "")
        try:
            project = admin.get(f"/projects/{int(rec['id'])}")
        except ApiError as exc:
            if exc.status != 404:  # 404: gone already
                _progress(f"not deleting project {label}: {exc}")
            continue
        if (
            not identifier.startswith(sandbox.PROJECT_PREFIX)
            or project.get("identifier") != identifier
        ):
            _progress(
                f"not deleting project {label}: its identifier there is "
                f"{project.get('identifier')!r}"
            )
            continue
        ids.append(int(rec["id"]))
    if not ids:
        return
    import openproject_container as oc

    instance = oc.OpenProjectInstance(url=env["url"], api_key=env["admin_api_key"])
    _progress(f"deleting the runs' {len(ids)} project(s), one at a time")
    try:
        instance.delete_projects(ids)
    except oc.OpenProjectHarnessError as exc:
        _progress(f"clean-up incomplete: {exc}")


def _scaffolds() -> set[Path]:
    """This user's run directories of the harness in SCAFFOLD_BASE (macOS)."""
    if SCAFFOLD_BASE is None:
        return set()
    uid = os.getuid()
    found = set()
    for path in SCAFFOLD_BASE.glob("e-*"):
        try:
            if not path.is_symlink() and path.is_dir() and path.stat().st_uid == uid:
                found.add(path)
        except OSError:
            continue
    return found


def run_dirs(
    results: dict[str, dict[str, Any]], work: Path, before: set[Path]
) -> set[Path]:
    """The run directories `--keep-temp` kept.

    Each run's is the directory its trace (``<dir>/out/trace.jsonl``) is in;
    a run that failed before it had a trace is found as a new directory of
    this user in SCAFFOLD_BASE, so don't run two suites at once. Only
    directories in the work directory or in SCAFFOLD_BASE are returned.
    """
    found = _scaffolds() - before
    for r in (r for data in results.values() for r in _runs(data)):
        trace = Path(r.get("tracePath") or "")
        if trace.name == "trace.jsonl" and trace.parent.name == "out":
            found.add(trace.parent.parent)
    return {path for path in found if _run_dir_place(path, work)}


def _run_dir_place(path: Path, work: Path) -> bool:
    """Whether a path read from a result may be deleted as a run directory.

    A symbolic link is never one: remove_tree wouldn't delete it, and the
    evidence walk mustn't chmod or read what it points to. Only the last
    component is checked: /tmp itself is a link on macOS.
    """
    if path.is_symlink():
        return False
    resolved, base = path.resolve(), work.resolve()
    if resolved != base and resolved.is_relative_to(base):
        return True
    return (
        SCAFFOLD_BASE is not None
        and path.name.startswith("e-")
        and resolved.parent == SCAFFOLD_BASE.resolve()
    )


def remove_tree(root: Path) -> None:
    """Delete a directory the harness sealed (mode 000 directories inside)."""
    if root.is_symlink() or not root.is_dir():
        return
    _chmod_dir(root, stat.S_IRWXU)
    for dirpath, dirnames, _ in os.walk(root):
        for name in dirnames:
            path = Path(dirpath, name)
            if stat.S_ISDIR(path.lstat().st_mode):  # not a symlink
                _chmod_dir(path, stat.S_IRWXU)
    shutil.rmtree(root)


def _project_lines() -> int:
    path = STATE / "projects.jsonl"
    return len(path.read_text(encoding="utf-8").splitlines()) if path.is_file() else 0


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
    parser.add_argument(
        "--case",
        action="append",
        help="case name glob (repeatable): stage only the cases it matches",
    )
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
    parser.add_argument(
        "--text-only",
        action="store_true",
        help="leave the JSON out of every tool's answer: the agent reads the "
        "text, as in Claude Desktop",
    )
    parser.add_argument("--keep-traces", action="store_true")
    parser.add_argument("--keep-projects", action="store_true")
    args = parser.parse_args(argv)

    if args.setup:
        setup(max(args.pool, args.concurrency))
        return 0
    selected = select_cases(args.case)
    env = check_instance()
    pool = sandbox.load_pool(STATE, env["url"])
    if len(pool) < args.concurrency:
        raise SystemExit(
            f"the pool has {len(pool)} user(s) with a key for --concurrency "
            f"{args.concurrency}: run --setup --pool {args.concurrency}"
        )
    plan_name = check_subscription()
    _progress(f"Claude: claude.ai subscription ({plan_name}), no API credential")
    _progress(f"{len(selected)} case(s): {', '.join(selected)}")

    out = STATE / "results" / time.strftime("%Y%m%dT%H%M%S")
    out.mkdir(parents=True)
    # Outside the checkout: the runs mustn't sit in a git repository.
    work = Path(tempfile.mkdtemp(prefix="op-evals-"))
    before = _scaffolds()
    first = _project_lines()
    results: dict[str, dict[str, Any]] = {}
    isolated = True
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
            plugin = stage(arm, with_skill, work, selected, args.text_only)
            data = run_suite(plugin, arm, ablation, out, work, args, budget)
            if data is None:
                continue
            results[arm] = data
            kept = keep_evidence(arm, data, out, work)
            _progress(f"{arm}: kept the op-eval/ files of {kept} run(s)")
            spent += suite_cost(data)
        text, isolated = summarize(results, out)
        print(text)
        print(f"Results: {out}")
    finally:
        if not args.keep_projects:
            cleanup_projects(first, env)
        dirs = run_dirs(results, work, before)
        if args.keep_traces:
            _progress(f"staged plugins kept in {work}")
            for path in sorted(dirs):
                _progress(f"run directory kept: {path}")
        else:
            for path in sorted(dirs):
                remove_tree(path)
            remove_tree(work)
    return 0 if isolated else 1


if __name__ == "__main__":
    sys.exit(main())
