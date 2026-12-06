"""Run the official MCP conformance suite against op-mcp (#276).

The suite is @modelcontextprotocol/conformance, pinned with its lockfile in
.github/conformance/ (install it with
`npm ci --prefix .github/conformance --ignore-scripts`). It acts as an MCP
client and checks a server over streamable HTTP, scenario by scenario, at one
revision of the specification. CI's "MCP conformance" job runs it at each
revision op-mcp serves; the job is informational for now (CONTRIBUTING.md,
"Tests"). Standard library only.

    python scripts/conformance.py run --out DIR [--spec-version REV]...
        Starts op-mcp from its command line on 127.0.0.1, without client
        authentication and with OPENPROJECT_URL on a closed loopback port (no
        OpenProject: a tool that calls it fails at once), and runs the suite
        at each revision (default: all of REVISIONS) against it, with that
        revision's expected failures. Results go to DIR/REV, the server's log
        to DIR/op-mcp-REV.log. Fails when the suite reports a failure that
        isn't expected, an expected failure that no longer fails (a stale
        entry: it passes, was skipped or wasn't run), or when a scenario the
        suite should have run wrote no result.
    python scripts/conformance.py baseline --spec-version REV --from DIR/REV
        Rewrites .github/conformance/expected-failures-REV.yml from a run's
        results: the checks that failed, each with the reason the file gave
        it, or a TODO for a new one. A TODO fails tests/test_conformance_script.py
        until someone writes why it fails.

The suite exits 0 when a scenario doesn't apply at the revision, and writes
nothing for a scenario it couldn't run, so `run` asks the suite which
scenarios apply (`conformance list`) and checks each wrote its checks.json.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SUITE_DIR = ROOT / ".github" / "conformance"
SUITE_BIN = SUITE_DIR / "node_modules" / ".bin" / "conformance"
PACKAGE = "@modelcontextprotocol/conformance"

# The revisions op-mcp serves: the legacy era's initialize handshake and the
# current era (tests/conftest.py, ERAS).
REVISIONS = ("2025-11-25", "2026-07-28")

HOST = "127.0.0.1"  # never 0.0.0.0: the server runs without authentication
# The time limits. A whole revision, LIST + HEALTH + SUITE + twice STOP (a
# kill after SIGTERM), stays well inside its CI step's timeout-minutes, so a
# hang ends in this script's error and op-mcp's log, not in the step being
# cancelled (tests/test_conformance_script.py checks it). A revision's suite
# run takes seconds.
HEALTH_TIMEOUT = 30.0  # seconds for op-mcp to answer /health
LIST_TIMEOUT = 30.0  # seconds for `conformance list`
SUITE_TIMEOUT = 120.0  # seconds for one revision's run, every scenario
SCENARIO_TIMEOUT_MS = 20_000  # the suite's own limit per scenario
STOP_TIMEOUT = 10.0  # seconds for op-mcp to stop after SIGTERM

# The statuses the suite records for a check, ranked as it ranks them when a
# check ID appears more than once in a scenario (the worst one counts). INFO
# is never scored. A WARNING fails the baseline check like a FAILURE.
RANK = {"FAILURE": 3, "WARNING": 2, "SUCCESS": 1, "SKIPPED": 0}
FAILING = {"FAILURE", "WARNING"}

# The suite names a scenario's result directory server-<scenario>-<timestamp>,
# the timestamp an ISO time with ":" and "." made "-".
RESULT_DIR = re.compile(r"server-(?P<scenario>.+)-\d{4}-\d{2}-\d{2}T[\d-]+Z")
LISTED = re.compile(r"^\s+- (?P<scenario>\S+)(?: \[.*\])?$")
ENTRY = re.compile(r"^  - (?P<entry>[^\s#]+)(?:\s+#\s?(?P<reason>.*))?$")
TODO = "TODO"


class ConformanceError(Exception):
    """A run or a baseline that can't be trusted; the message says why."""


# --- the expected failures ----------------------------------------------------


def baseline_path(revision: str) -> Path:
    return SUITE_DIR / f"expected-failures-{revision}.yml"


def parse_baseline(text: str) -> dict[str, str]:
    """The entries of an expected-failures file, each with its reason.

    The file is the suite's format, written by `baseline`: a `server:` list of
    `<scenario>` or `<scenario>:<check-id>` entries, each followed on its line
    by `# <reason>`. Comments and blank lines are free; anything else is
    refused, so that the file stays one this script can rewrite. As the suite
    does, refuses a scenario listed whole and by one of its checks.
    """
    entries: dict[str, str] = {}
    in_server = False
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.rstrip() in ("server:", "server: []"):
            in_server = True
            continue
        match = ENTRY.match(line.rstrip())
        if not in_server or not match:
            raise ConformanceError(f"line {number}: not a `server:` entry: {line!r}")
        entry = match["entry"]
        if entry in entries:
            raise ConformanceError(f"line {number}: {entry} is listed twice")
        entries[entry] = (match["reason"] or "").strip()
    whole = {entry for entry in entries if ":" not in entry}
    for entry in entries:
        if ":" in entry and entry.split(":", 1)[0] in whole:
            raise ConformanceError(
                f"{entry}: its scenario is listed whole; remove one of the two"
            )
    return entries


def load_baseline(revision: str) -> dict[str, str]:
    path = baseline_path(revision)
    if not path.is_file():
        return {}
    try:
        return parse_baseline(path.read_text(encoding="utf-8"))
    except ConformanceError as exc:
        raise ConformanceError(f"{path.relative_to(ROOT)}: {exc}") from None


def scenarios_of(entries: Iterable[str]) -> set[str]:
    return {entry.split(":", 1)[0] for entry in entries}


# --- the results ----------------------------------------------------------------


def read_results(directory: Path) -> dict[str, list[dict[str, Any]]]:
    """Each scenario's checks, from the checks.json files of a run."""
    results: dict[str, list[dict[str, Any]]] = {}
    for checks in sorted(directory.glob("*/checks.json")):
        match = RESULT_DIR.fullmatch(checks.parent.name)
        if not match:
            continue
        scenario = match["scenario"]
        if scenario in results:
            raise ConformanceError(
                f"{directory}: two results for {scenario}; use a new output directory"
            )
        results[scenario] = json.loads(checks.read_text(encoding="utf-8"))
    return results


def worst(checks: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """Each scored check ID's status, the worst when the ID repeats (INFO isn't
    scored), as the suite reads them against the expected failures."""
    statuses: dict[str, str] = {}
    for check in checks:
        status = check.get("status", "")
        if status == "INFO":
            continue
        current = statuses.get(check["id"])
        if current is None or RANK.get(status, 0) >= RANK.get(current, 0):
            statuses[check["id"]] = status
    return statuses


def failures(scenario: str, checks: Sequence[Mapping[str, Any]]) -> list[str]:
    """The baseline entries for a scenario's failures.

    The whole scenario when every check it scored failed; otherwise one
    `<scenario>:<check-id>` per failed check, so the checks that pass stay
    enforced.
    """
    statuses = worst(checks)
    failed = sorted(check for check, status in statuses.items() if status in FAILING)
    scored = [check for check, status in statuses.items() if status != "SKIPPED"]
    if not failed:
        return []
    if len(failed) == len(scored):
        return [scenario]
    return [f"{scenario}:{check}" for check in failed]


def first_error(checks: Sequence[Mapping[str, Any]], entry: str) -> str:
    """The suite's message for an entry's failure: a hint for its reason."""
    check_id = entry.split(":", 1)[1] if ":" in entry else None
    for check in checks:
        if check.get("status") in FAILING and check_id in (None, check["id"]):
            return " ".join(str(check.get("errorMessage") or "").split())[:120]
    return ""


def render_baseline(
    revision: str,
    results: Mapping[str, Sequence[Mapping[str, Any]]],
    reasons: Mapping[str, str],
) -> str:
    """The expected-failures file for a run's results.

    Each entry keeps the reason `reasons` gives it; a new one gets a TODO
    with the suite's message.
    """
    lines = [
        f"# The MCP conformance suite's expected failures for op-mcp at {revision}",
        "# (.github/conformance/package.json pins the suite; #276).",
        "#",
        "# Written by `python scripts/conformance.py baseline`; edit only the",
        "# reasons. The run fails on a failure missing here and on an entry that",
        "# now passes: when a change fixes one, regenerate this file in the same",
        "# pull request (CONTRIBUTING.md, Tests).",
        "",
        "server:",
    ]
    entries = sorted(
        entry for scenario in results for entry in failures(scenario, results[scenario])
    )
    for entry in entries:
        reason = reasons.get(entry, "").strip()
        if not reason:
            hint = first_error(results[entry.split(":", 1)[0]], entry)
            reason = f"{TODO}: why? The suite says: {hint}".rstrip(": ")
        lines.append(f"  - {entry}  # {reason}")
    if not entries:
        lines[-1] = "server: []"
    return "\n".join(lines) + "\n"


# --- running the suite --------------------------------------------------------


def free_port() -> int:
    """A loopback port nothing listens on (bound, then closed)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((HOST, 0))
        return int(sock.getsockname()[1])


def server_env(base: Mapping[str, str], openproject_port: int) -> dict[str, str]:
    """op-mcp's environment: none of the caller's op-mcp, MCP or fastmcp
    settings (a client key would turn authentication on, a real OpenProject
    URL would be called), no authentication, and an OpenProject on a closed
    loopback port, so a tool that calls it fails at once."""
    env = {
        key: value
        for key, value in base.items()
        if not key.startswith(("OPENPROJECT_", "MCP_", "FASTMCP_"))
    }
    env.update(
        {
            "MCP_ALLOW_UNAUTHENTICATED": "1",
            "OPENPROJECT_URL": f"http://{HOST}:{openproject_port}",
            "OPENPROJECT_API_KEY": "conformance-not-a-key",
            "FASTMCP_MCP_CAMELCASE_COMPAT": "false",
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


def server_command(python: str, port: int) -> list[str]:
    """op-mcp's command line (python -m openproject_mcp is the `op-mcp` command)."""
    return [
        python,
        "-m",
        "openproject_mcp",
        "--transport",
        "http",
        "--host",
        HOST,
        "--port",
        str(port),
    ]


def list_command(suite: Path, revision: str) -> list[str]:
    return [str(suite), "list", "--server", "--spec-version", revision]


def suite_command(
    suite: Path, url: str, revision: str, baseline: Path | None, out: Path
) -> list[str]:
    """Every server scenario that applies at the revision (`--suite all`: the
    default leaves out the pending ones), at that revision's wire."""
    command = [
        str(suite),
        "server",
        "--url",
        url,
        "--suite",
        "all",
        "--spec-version",
        revision,
        "--timeout",
        str(SCENARIO_TIMEOUT_MS),
        "--output-dir",
        str(out),
    ]
    if baseline is not None:
        command += ["--expected-failures", str(baseline)]
    return command


def parse_list(output: str) -> list[str]:
    """The server scenarios `conformance list --server` prints."""
    return [
        match["scenario"]
        for line in output.splitlines()
        if (match := LISTED.match(line))
    ]


def _text(output: str | bytes | None) -> str:
    """A process's captured output, which a timeout can leave as bytes."""
    if isinstance(output, bytes):
        return output.decode("utf-8", errors="replace")
    return output or ""


def applicable(suite: Path, revision: str) -> list[str]:
    """The scenarios `server --suite all --spec-version REV` runs: the same
    filter as `list --server --spec-version REV`. A failure keeps what the
    suite said (an unknown revision, a Node too old for it), since op-mcp
    hasn't started and has no log to read."""
    try:
        listed = subprocess.run(
            list_command(suite, revision),
            capture_output=True,
            text=True,
            timeout=LIST_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ConformanceError(
            f"`conformance list` didn't finish within {LIST_TIMEOUT:.0f} s:\n"
            f"{_text(exc.stdout)}{_text(exc.stderr)}"
        ) from None
    if listed.returncode != 0:
        raise ConformanceError(
            f"`conformance list` exited {listed.returncode}:\n"
            f"{listed.stdout}{listed.stderr}"
        )
    scenarios = parse_list(listed.stdout)
    if not scenarios:
        raise ConformanceError(
            f"`conformance list` named no scenario:\n{listed.stdout}"
        )
    return scenarios


def wait_for_health(url: str, server: subprocess.Popen[bytes], deadline: float) -> None:
    """Until op-mcp answers 200 on /health; fails if it exits or the time is up."""
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise ConformanceError(
                f"op-mcp exited ({server.returncode}) before serving"
            )
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except urllib.error.URLError, OSError:
            pass
        time.sleep(0.2)
    raise ConformanceError(f"op-mcp didn't answer {url} within {HEALTH_TIMEOUT:.0f} s")


def stop(server: subprocess.Popen[bytes]) -> None:
    if server.poll() is None:
        server.terminate()
        try:
            server.wait(STOP_TIMEOUT)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(STOP_TIMEOUT)


def unaccounted(
    expected: Iterable[str],
    results: Mapping[str, Sequence[Mapping[str, Any]]],
    baseline: Iterable[str],
) -> list[str]:
    """What makes a run untrustworthy though the suite may exit 0: a scenario
    that applies but wrote no result, a baseline entry for a scenario that
    doesn't apply, and a `<scenario>:<check-id>` entry whose check didn't
    fail, because it wasn't run, was skipped or passed. The suite ignores the
    first two kinds of entry, and reports only a check that passed as stale."""
    expected = set(expected)
    baseline = sorted(baseline)
    problems = [
        f"{scenario}: applies at this revision but wrote no checks.json"
        for scenario in sorted(expected - set(results))
    ]
    problems += [
        f"{scenario}: in the expected failures but doesn't apply at this "
        "revision; remove it (python scripts/conformance.py baseline)"
        for scenario in sorted(scenarios_of(baseline) - expected)
    ]
    for entry in baseline:
        scenario, _, check_id = entry.partition(":")
        if not check_id or scenario not in results:
            continue
        status = worst(results[scenario]).get(check_id)
        if status not in FAILING:
            problems.append(
                f"{entry}: in the expected failures but no longer fails at this "
                f"revision ({status or 'not run'}); regenerate the file "
                "(python scripts/conformance.py baseline)"
            )
    return problems


@dataclass
class Leg:
    revision: str
    returncode: int  # the suite's: 0 when every failure is expected, none stale
    problems: list[str]  # unaccounted()
    scenarios: int  # the scenarios that wrote a result
    expected_failures: int  # entries in the revision's expected failures
    log: Path  # op-mcp's

    @property
    def passed(self) -> bool:
        return self.returncode == 0 and not self.problems


def summary(legs: Sequence[Leg]) -> str:
    """The run's result as Markdown, for the CI job's summary."""
    lines = [
        "### MCP conformance",
        "",
        "| Revision | Scenarios run | Expected failures | Result |",
        "|---|---|---|---|",
    ]
    for leg in legs:
        result = (
            "passed" if leg.passed else f"**failed** (suite exit code {leg.returncode})"
        )
        lines.append(
            f"| {leg.revision} | {leg.scenarios} | {leg.expected_failures} | {result} |"
        )
    lines += [
        f"- {leg.revision}: {problem}" for leg in legs for problem in leg.problems
    ]
    return "\n".join(lines) + "\n"


def run_revision(revision: str, out: Path, suite: Path, python: str) -> Leg:
    """One revision: op-mcp started, the suite run against it, op-mcp stopped."""
    results_dir = out / revision
    if results_dir.exists() and any(results_dir.iterdir()):
        raise ConformanceError(f"{results_dir} isn't empty; use a new --out")
    results_dir.mkdir(parents=True, exist_ok=True)
    baseline = load_baseline(revision)
    expected = applicable(suite, revision)

    port, openproject_port = free_port(), free_port()
    log_path = out / f"op-mcp-{revision}.log"
    with (
        tempfile.TemporaryDirectory(prefix="op-mcp-conformance-") as cwd,
        log_path.open("wb") as log,
    ):
        # A directory of its own, so no .env is read.
        server = subprocess.Popen(
            server_command(python, port),
            cwd=cwd,
            env=server_env(os.environ, openproject_port),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            wait_for_health(
                f"http://{HOST}:{port}/health",
                server,
                time.monotonic() + HEALTH_TIMEOUT,
            )
            command = suite_command(
                suite,
                f"http://{HOST}:{port}/mcp",
                revision,
                baseline_path(revision) if baseline_path(revision).is_file() else None,
                results_dir,
            )
            print(f"$ {' '.join(command)}", flush=True)
            try:
                returncode = subprocess.run(
                    command, stdin=subprocess.DEVNULL, timeout=SUITE_TIMEOUT
                ).returncode
            except subprocess.TimeoutExpired:
                raise ConformanceError(
                    f"the suite didn't finish within {SUITE_TIMEOUT:.0f} s"
                ) from None
        except ConformanceError:
            stop(server)
            print(f"--- op-mcp's log ({log_path}) ---", file=sys.stderr)
            print(
                log_path.read_text(encoding="utf-8", errors="replace"), file=sys.stderr
            )
            raise
        finally:
            stop(server)
    results = read_results(results_dir)
    problems = unaccounted(expected, results, baseline)
    return Leg(revision, returncode, problems, len(results), len(baseline), log_path)


def run(revisions: Sequence[str], out: Path, suite: Path | None = None) -> int:
    suite = suite or SUITE_BIN
    if not suite.is_file():
        raise ConformanceError(
            f"{suite} is missing; install the pinned suite with "
            "`npm ci --prefix .github/conformance --ignore-scripts`"
        )
    out.mkdir(parents=True, exist_ok=True)
    legs = []
    for revision in revisions:
        print(f"::group::MCP conformance at {revision}", flush=True)
        try:
            legs.append(run_revision(revision, out, suite, sys.executable))
        finally:
            print("::endgroup::", flush=True)
    for leg in legs:
        verdict = "passed" if leg.passed else f"FAILED; op-mcp's log: {leg.log}"
        print(f"{leg.revision}: {verdict} (suite exit code {leg.returncode})")
        for problem in leg.problems:
            print(f"  - {problem}")
    if step_summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(step_summary, "a", encoding="utf-8") as file:
            file.write(summary(legs))
    return 0 if all(leg.passed for leg in legs) else 1


def write_baseline(revision: str, results_dir: Path) -> int:
    results = read_results(results_dir)
    if not results:
        raise ConformanceError(f"{results_dir}: no checks.json; run the suite first")
    old = load_baseline(revision)
    text = render_baseline(revision, results, old)
    new = parse_baseline(text)
    path = baseline_path(revision)
    path.write_text(text, encoding="utf-8")
    for entry in sorted(set(new) - set(old)):
        print(f"+ {entry}")
    for entry in sorted(set(old) - set(new)):
        print(f"- {entry}")
    todo = [entry for entry, reason in new.items() if reason.startswith(TODO)]
    print(f"{path.relative_to(ROOT)}: {len(new)} entries, {len(todo)} without a reason")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="conformance.py", description=(__doc__ or "").split("\n\n")[0]
    )
    commands = parser.add_subparsers(dest="command", required=True)
    run_parser = commands.add_parser("run", help="run the suite against op-mcp")
    run_parser.add_argument("--out", type=Path, required=True)
    run_parser.add_argument(
        "--spec-version", action="append", choices=REVISIONS, dest="revisions"
    )
    baseline_parser = commands.add_parser(
        "baseline", help="rewrite a revision's expected failures from a run"
    )
    baseline_parser.add_argument("--spec-version", choices=REVISIONS, required=True)
    baseline_parser.add_argument("--from", type=Path, required=True, dest="results")
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return run(args.revisions or REVISIONS, args.out.resolve())
        return write_baseline(args.spec_version, args.results)
    except (ConformanceError, subprocess.SubprocessError, OSError) as exc:
        print(f"conformance.py: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
