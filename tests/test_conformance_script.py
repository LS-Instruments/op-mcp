"""scripts/conformance.py, which runs the official MCP conformance suite (#276).

CI's "MCP conformance" job runs the suite (Node) against op-mcp at each
protocol revision; these tests need no Node and no network. They check what
decides whether a run can be trusted: the expected failures, the results the
suite writes, the scenarios that wrote nothing, and how op-mcp is started.
"""

import importlib.util
import json
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from conftest import ERAS

ROOT = Path(__file__).resolve().parent.parent
SUITE_DIR = ROOT / ".github" / "conformance"

_spec = importlib.util.spec_from_file_location(
    "conformance", ROOT / "scripts" / "conformance.py"
)
assert _spec and _spec.loader
conformance = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = conformance  # dataclasses look their module up
_spec.loader.exec_module(conformance)

STAMP = "2026-12-06T00-13-12-713Z"


def check(check_id: str, status: str, message: str = "") -> dict:
    return {"id": check_id, "status": status, "errorMessage": message or None}


# --- the pin and the committed expected failures ----------------------------------


def test_the_suite_is_pinned_to_one_version_with_its_lockfile():
    """An exact version (a prerelease, 0.2.0-alpha.N: the line that knows
    2026-07-28), and the lockfile resolves it, with an integrity hash for
    every package, so a run changes only with a change here."""
    package = json.loads((SUITE_DIR / "package.json").read_text(encoding="utf-8"))
    pin = package["dependencies"][conformance.PACKAGE]
    assert re.fullmatch(r"\d+\.\d+\.\d+(-[\w.]+)?", pin)
    lock = json.loads((SUITE_DIR / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["packages"][""]["dependencies"] == {conformance.PACKAGE: pin}
    assert lock["packages"][f"node_modules/{conformance.PACKAGE}"]["version"] == pin
    installed = {name: entry for name, entry in lock["packages"].items() if name}
    assert all(entry.get("integrity") for entry in installed.values())


def test_the_revisions_are_the_eras_the_tests_run_in():
    assert sorted(conformance.REVISIONS) == sorted(ERAS.values())


@pytest.mark.parametrize("revision", conformance.REVISIONS)
def test_each_expected_failure_says_why(revision: str):
    """Every entry has a reason, and none is the TODO a new entry gets: a
    failure is expected because someone said why."""
    entries = conformance.load_baseline(revision)
    assert entries, f"no expected failures for {revision}"
    missing = [e for e, reason in entries.items() if not reason or "TODO" in reason]
    assert missing == []


@pytest.mark.parametrize("revision", conformance.REVISIONS)
def test_the_baseline_is_what_the_suite_reads(revision: str):
    """The suite reads the file as YAML: the same entries, under `server`."""
    path = conformance.baseline_path(revision)
    assert yaml.safe_load(path.read_text(encoding="utf-8")) == {
        "server": list(conformance.load_baseline(revision))
    }


@pytest.mark.parametrize("revision", conformance.REVISIONS)
def test_host_and_origin_checks_are_expected_to_fail_until_280(revision: str):
    """op-mcp doesn't check Host and Origin yet: #280 adds it, makes this
    entry stale, and the run then says to remove it."""
    entries = conformance.load_baseline(revision)
    reason = entries["dns-rebinding-protection:localhost-host-rebinding-rejected"]
    assert "#280" in reason


# --- reading and writing the expected failures --------------------------------------

BASELINE = """\
# comment
server:
  # a comment between entries
  - tools-call-image:tools-call-image  # fixture: no test_image_content
  - server-sse-polling  # fixture: no test_reconnection

"""


def test_a_baseline_is_read_with_its_reasons():
    assert conformance.parse_baseline(BASELINE) == {
        "tools-call-image:tools-call-image": "fixture: no test_image_content",
        "server-sse-polling": "fixture: no test_reconnection",
    }
    assert conformance.parse_baseline("server: []\n") == {}
    assert conformance.parse_baseline("server:\n") == {}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("client:\n  - initialize  # x\n", "not a `server:` entry"),
        ("  - ping  # before server:\n", "not a `server:` entry"),
        ("server:\n  - ping: x  # a mapping\n", "not a `server:` entry"),
        ("server:\n  - ping  # a\n  - ping  # b\n", "twice"),
        ("server:\n  - ping  # a\n  - ping:ping  # b\n", "listed whole"),
    ],
)
def test_a_baseline_the_script_cant_rewrite_is_refused(text: str, message: str):
    with pytest.raises(conformance.ConformanceError, match=message):
        conformance.parse_baseline(text)


def test_the_worst_status_of_a_repeated_check_counts():
    """As the suite reads them: INFO isn't scored, the worst status wins."""
    checks = [
        check("a", "SUCCESS"),
        check("a", "FAILURE"),
        check("a", "SUCCESS"),
        check("b", "INFO"),
        check("c", "SKIPPED"),
        check("d", "WARNING"),
    ]
    assert conformance.worst(checks) == {"a": "FAILURE", "c": "SKIPPED", "d": "WARNING"}


def test_a_scenario_whose_every_scored_check_fails_is_listed_whole():
    checks = [
        check("incoming-sse-event", "FAILURE"),
        check("server-sse-retry-field", "WARNING"),
        check("stream-closed", "INFO"),
        check("not-run", "SKIPPED"),
    ]
    assert conformance.failures("server-sse-polling", checks) == ["server-sse-polling"]


def test_otherwise_each_failed_check_is_listed_so_the_others_stay_enforced():
    checks = [
        check("tools-call-image", "FAILURE"),
        check("wire-schema-valid", "SUCCESS"),
        check("list-changed", "WARNING"),
    ]
    assert conformance.failures("tools-call-image", checks) == [
        "tools-call-image:list-changed",
        "tools-call-image:tools-call-image",
    ]
    assert conformance.failures("ping", [check("ping", "SUCCESS")]) == []


def test_a_rewritten_baseline_keeps_its_reasons_and_marks_new_entries():
    results = {
        "tools-call-image": [
            check("tools-call-image", "FAILURE", "No image content found"),
            check("wire-schema-valid", "SUCCESS"),
        ],
        "tools-call-audio": [
            check("tools-call-audio", "FAILURE", "No audio\n content found"),
            check("wire-schema-valid", "SUCCESS"),
        ],
        "ping": [check("ping", "SUCCESS")],
    }
    text = conformance.render_baseline(
        "2025-11-25",
        results,
        {"tools-call-image:tools-call-image": "fixture", "gone": "fixed since"},
    )
    assert conformance.parse_baseline(text) == {
        "tools-call-audio:tools-call-audio": (
            "TODO: why? The suite says: No audio content found"
        ),
        "tools-call-image:tools-call-image": "fixture",
    }
    assert yaml.safe_load(text)["server"] == [
        "tools-call-audio:tools-call-audio",
        "tools-call-image:tools-call-image",
    ]
    empty = conformance.render_baseline("2025-11-25", {"ping": results["ping"]}, {})
    assert yaml.safe_load(empty) == {"server": []}


def test_the_baseline_command_rewrites_the_file_from_a_run(
    tmp_path: Path, monkeypatch, capsys
):
    monkeypatch.setattr(conformance, "SUITE_DIR", tmp_path)
    monkeypatch.setattr(conformance, "ROOT", tmp_path)
    (tmp_path / "expected-failures-2025-11-25.yml").write_text(
        "server:\n  - ping  # was failing\n", encoding="utf-8"
    )
    run = tmp_path / "run"
    result = run / f"server-tools-call-image-{STAMP}"
    result.mkdir(parents=True)
    (result / "checks.json").write_text(
        json.dumps([check("tools-call-image", "FAILURE", "No image")]),
        encoding="utf-8",
    )
    args = ["baseline", "--spec-version", "2025-11-25", "--from", str(run)]
    assert conformance.main(args) == 0
    assert capsys.readouterr().out.splitlines()[:2] == ["+ tools-call-image", "- ping"]
    assert conformance.load_baseline("2025-11-25") == {
        "tools-call-image": "TODO: why? The suite says: No image"
    }
    # No results: nothing to write from.
    assert conformance.main([*args[:-1], str(tmp_path / "empty")]) == 2


# --- the results of a run -----------------------------------------------------------


def write_result(directory: Path, scenario: str, checks: list[dict]) -> None:
    result = directory / f"server-{scenario}-{STAMP}"
    result.mkdir(parents=True)
    (result / "checks.json").write_text(json.dumps(checks), encoding="utf-8")


def test_results_are_read_by_scenario(tmp_path: Path):
    """The suite writes server-<scenario>-<timestamp>/checks.json; a
    scenario's name can start with "server-" too."""
    write_result(tmp_path, "server-initialize", [check("server-initialize", "SUCCESS")])
    write_result(tmp_path, "tools-list", [check("tools-list", "SUCCESS")])
    (tmp_path / f"server-skipped-{STAMP}").mkdir()  # not applicable: no checks.json
    (tmp_path / "op-mcp.log").write_text("", encoding="utf-8")
    results = conformance.read_results(tmp_path)
    assert sorted(results) == ["server-initialize", "tools-list"]
    assert results["tools-list"] == [check("tools-list", "SUCCESS")]


def test_two_results_for_a_scenario_are_refused(tmp_path: Path):
    write_result(tmp_path, "ping", [])
    other = tmp_path / "server-ping-2026-12-06T01-00-00-000Z"
    other.mkdir()
    (other / "checks.json").write_text("[]", encoding="utf-8")
    with pytest.raises(conformance.ConformanceError, match="two results for ping"):
        conformance.read_results(tmp_path)


def test_a_scenario_that_wrote_nothing_fails_the_run():
    """The suite exits 0 when a scenario doesn't apply or couldn't run; a
    missing result, and an entry for a scenario that doesn't apply, are
    caught here."""
    problems = conformance.unaccounted(
        ["ping", "tools-list", "caching"],
        {"ping": [], "tools-list": [check("tools-list", "FAILURE")]},
        ["tools-list:tools-list", "sse-polling"],
    )
    assert problems == [
        "caching: applies at this revision but wrote no checks.json",
        "sse-polling: in the expected failures but doesn't apply at this revision; "
        "remove it (python scripts/conformance.py baseline)",
    ]
    assert conformance.unaccounted(["ping"], {"ping": []}, []) == []


def test_an_entry_whose_check_no_longer_fails_fails_the_run():
    """The suite calls a check-level entry stale only when its check passed:
    not when a suite update renamed or dropped the check, nor when it was
    skipped. Left in the file, such an entry would hide the check's next
    failure. A whole-scenario entry is the suite's to judge."""
    results = {
        "tools-call-image": [check("tools-call-image-content", "FAILURE")],
        "elicitation": [
            check("general", "SKIPPED"),
            check("defaults", "WARNING"),
            check("enums", "SUCCESS"),
        ],
        "server-sse-polling": [check("retry", "SUCCESS")],
    }
    problems = conformance.unaccounted(
        results,
        results,
        [
            "tools-call-image:tools-call-image",
            "elicitation:general",
            "elicitation:defaults",
            "elicitation:enums",
            "server-sse-polling",
        ],
    )
    regenerate = "regenerate the file (python scripts/conformance.py baseline)"
    assert problems == [
        "elicitation:enums: in the expected failures but no longer fails at "
        f"this revision (SUCCESS); {regenerate}",
        "elicitation:general: in the expected failures but no longer fails at "
        f"this revision (SKIPPED); {regenerate}",
        "tools-call-image:tools-call-image: in the expected failures but no "
        f"longer fails at this revision (not run); {regenerate}",
    ]


def test_the_applicable_scenarios_come_from_the_suites_list():
    output = (
        "Server scenarios (test against a server):\n"
        "  - server-initialize [2025-06-18,2025-11-25]\n"
        "  - sep-2640-skills-directory [extension]\n"
        "  - caching\n"
        "\n"
    )
    assert conformance.parse_list(output) == [
        "server-initialize",
        "sep-2640-skills-directory",
        "caching",
    ]


def test_the_summary_names_each_revision_and_its_problems():
    legs = [
        conformance.Leg("2025-11-25", 0, [], 33, 23, Path("a.log")),
        conformance.Leg("2026-07-28", 1, ["caching: wrote nothing"], 40, 36, Path("b")),
    ]
    text = conformance.summary(legs)
    assert "| 2025-11-25 | 33 | 23 | passed |" in text
    assert "| 2026-07-28 | 40 | 36 | **failed** (suite exit code 1) |" in text
    assert "- 2026-07-28: caching: wrote nothing" in text


# --- starting op-mcp and the suite --------------------------------------------------


def test_op_mcp_runs_on_loopback_without_authentication_or_openproject():
    """No client key, OpenProject URL or fastmcp setting of the caller's gets
    through: authentication is off only because this server listens on
    127.0.0.1, and a tool that calls OpenProject fails at once."""
    env = conformance.server_env(
        {
            "PATH": "/bin",
            "MCP_API_KEYS": "secret:Someone",
            "OPENPROJECT_URL": "https://openproject.example.com",
            "OPENPROJECT_API_KEY": "real",
            "OPENPROJECT_PROXY": "http://proxy.example.com",
            "FASTMCP_HTTP_HOST_ORIGIN_PROTECTION": "auto",
        },
        4321,
    )
    assert env == {
        "PATH": "/bin",
        "MCP_ALLOW_UNAUTHENTICATED": "1",
        "OPENPROJECT_URL": "http://127.0.0.1:4321",
        "OPENPROJECT_API_KEY": "conformance-not-a-key",
        "FASTMCP_MCP_CAMELCASE_COMPAT": "false",
        "PYTHONUNBUFFERED": "1",
    }
    assert conformance.server_command("python", 8123) == [
        "python",
        "-m",
        "openproject_mcp",
        "--transport",
        "http",
        "--host",
        "127.0.0.1",
        "--port",
        "8123",
    ]


def test_the_free_port_is_closed():
    port = conformance.free_port()
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock,
        pytest.raises(ConnectionRefusedError),
    ):
        sock.connect(("127.0.0.1", port))


def test_the_suite_runs_every_applicable_scenario_against_the_baseline(tmp_path):
    suite = Path("conformance")
    command = conformance.suite_command(
        suite, "http://127.0.0.1:1/mcp", "2026-07-28", Path("b.yml"), tmp_path
    )
    assert command[:4] == ["conformance", "server", "--url", "http://127.0.0.1:1/mcp"]
    options = dict(zip(command[4::2], command[5::2], strict=True))
    assert options == {
        "--suite": "all",
        "--spec-version": "2026-07-28",
        "--timeout": "20000",
        "--output-dir": str(tmp_path),
        "--expected-failures": "b.yml",
    }
    assert conformance.list_command(suite, "2025-11-25") == [
        "conformance",
        "list",
        "--server",
        "--spec-version",
        "2025-11-25",
    ]


def test_a_run_without_the_installed_suite_says_how_to_install_it(tmp_path, capsys):
    with pytest.raises(conformance.ConformanceError, match="npm ci --prefix"):
        conformance.run(["2025-11-25"], tmp_path, suite=tmp_path / "missing")


def test_a_run_refuses_an_output_directory_with_results(tmp_path: Path):
    (tmp_path / "2025-11-25" / "old").mkdir(parents=True)
    with pytest.raises(conformance.ConformanceError, match="isn't empty"):
        conformance.run_revision("2025-11-25", tmp_path, tmp_path, sys.executable)


# --- a whole run, against a fake suite ------------------------------------------

# The suite as run() drives it, without Node: `list` prints the listing,
# `server` checks op-mcp answers, then writes each scenario's checks.json and
# exits as told. config.json, next to it, says what to do; calls.jsonl gets
# each command line.
FAKE_SUITE = """\
#!{python}
import json, pathlib, sys, time, urllib.request

here = pathlib.Path(__file__).parent
config = json.loads((here / "config.json").read_text())
with (here / "calls.jsonl").open("a") as calls:
    calls.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1] == "list":
    print(config.get("list", "Server scenarios:\\n  - ping\\n  - tools-list"))
    sys.stderr.write(config.get("list_stderr", ""))
    sys.exit(config.get("list_exit", 0))
options = dict(zip(sys.argv[2::2], sys.argv[3::2]))
health = options["--url"].removesuffix("/mcp") + "/health"
with urllib.request.urlopen(health, timeout=5) as response:
    assert response.status == 200
time.sleep(config.get("sleep", 0))
for scenario, checks in config.get("results", {{}}).items():
    result = pathlib.Path(options["--output-dir"]) / f"server-{{scenario}}-{stamp}"
    result.mkdir()
    (result / "checks.json").write_text(json.dumps(checks))
sys.exit(config.get("exit", 0))
"""

PASSING = {
    "ping": [check("ping", "SUCCESS")],
    "tools-list": [check("tools-list", "SUCCESS")],
}


@pytest.fixture
def fake_suite(tmp_path: Path, monkeypatch):
    """A fake suite, configured by calling it; the op-mcp processes run()
    starts; the run's step summary. No baseline unless a test writes one."""
    suite_dir = tmp_path / "suite"
    suite_dir.mkdir()
    suite = suite_dir / "conformance"
    suite.write_text(
        FAKE_SUITE.format(python=sys.executable, stamp=STAMP), encoding="utf-8"
    )
    suite.chmod(0o755)
    monkeypatch.setattr(conformance, "SUITE_DIR", suite_dir)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    servers: list[subprocess.Popen] = []

    class Recorded(subprocess.Popen):
        def __init__(self, args, *rest, **options):
            super().__init__(args, *rest, **options)
            if args[1:3] == ["-m", "openproject_mcp"]:
                servers.append(self)

    monkeypatch.setattr(conformance.subprocess, "Popen", Recorded)

    def configure(**config) -> Path:
        (suite_dir / "config.json").write_text(json.dumps(config), encoding="utf-8")
        return suite

    configure.servers = servers  # type: ignore[attr-defined]
    configure.summary = tmp_path / "summary.md"  # type: ignore[attr-defined]
    configure.calls = suite_dir / "calls.jsonl"  # type: ignore[attr-defined]
    return configure


def test_a_run_passes_when_every_scenario_passed_or_failed_as_expected(
    fake_suite, tmp_path: Path
):
    """The suite gets op-mcp's URL and the revision's expected failures; op-mcp
    is stopped after it, and the summary says the revision passed."""
    baseline = conformance.baseline_path("2025-11-25")
    baseline.write_text("server:\n  - ping:ping  # a reason\n", encoding="utf-8")
    results = {**PASSING, "ping": [check("ping", "FAILURE")]}
    suite = fake_suite(results=results)
    assert conformance.run(["2025-11-25"], tmp_path / "out", suite) == 0
    (server,) = fake_suite.servers
    assert server.poll() is not None
    calls = [
        json.loads(line)
        for line in fake_suite.calls.read_text(encoding="utf-8").splitlines()
    ]
    assert [call[0] for call in calls] == ["list", "server"]
    assert calls[1][calls[1].index("--expected-failures") + 1] == str(baseline)
    assert "| 2025-11-25 | 2 | 1 | passed |" in fake_suite.summary.read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize(
    ("config", "baseline", "reported"),
    [
        ({"results": PASSING, "exit": 1}, "", "suite exit code 1"),
        (
            {"results": {"ping": PASSING["ping"]}},
            "",
            "tools-list: applies at this revision but wrote no checks.json",
        ),
        (
            {"results": PASSING},
            "  - tools-list:gone  # renamed by a suite update\n",
            "tools-list:gone: in the expected failures but no longer fails",
        ),
    ],
    ids=["suite-failed", "no-result", "stale-entry"],
)
def test_a_run_fails_on_a_failure_a_missing_result_or_a_stale_entry(
    fake_suite, tmp_path: Path, config: dict, baseline: str, reported: str
):
    conformance.baseline_path("2026-07-28").write_text(
        f"server:\n{baseline}", encoding="utf-8"
    )
    suite = fake_suite(**config)
    assert conformance.run(["2026-07-28"], tmp_path / "out", suite) == 1
    (server,) = fake_suite.servers
    assert server.poll() is not None
    summary = fake_suite.summary.read_text(encoding="utf-8")
    assert "| 2026-07-28 |" in summary and "**failed**" in summary
    assert reported in summary


def test_a_suite_that_hangs_is_stopped_and_op_mcps_log_shown(
    fake_suite, tmp_path: Path, monkeypatch, capsys
):
    monkeypatch.setattr(conformance, "SUITE_TIMEOUT", 1.0)
    suite = fake_suite(results=PASSING, sleep=60)
    with pytest.raises(conformance.ConformanceError, match="within 1 s"):
        conformance.run(["2025-11-25"], tmp_path / "out", suite)
    (server,) = fake_suite.servers
    assert server.poll() is not None
    assert "--- op-mcp's log" in capsys.readouterr().err


def test_a_failed_list_says_what_the_suite_said(
    fake_suite, tmp_path: Path, monkeypatch, capsys
):
    """op-mcp hasn't started yet, so the suite's own words are all there is."""
    suite = fake_suite(list_exit=1, list_stderr="Error: unknown spec version\n")
    monkeypatch.setattr(conformance, "SUITE_BIN", suite)
    args = ["run", "--spec-version", "2025-11-25", "--out", str(tmp_path / "out")]
    assert conformance.main(args) == 2
    err = capsys.readouterr().err
    assert "`conformance list` exited 1" in err
    assert "Error: unknown spec version" in err
    assert fake_suite.servers == []


class _Exited:
    returncode = 3

    def poll(self) -> int:
        return 3


def test_waiting_for_op_mcp_stops_when_it_exits():
    with pytest.raises(conformance.ConformanceError, match=r"exited \(3\)"):
        conformance.wait_for_health("http://127.0.0.1:1/health", _Exited(), 1e12)


def test_waiting_for_op_mcp_has_a_deadline():
    class Running:
        def poll(self) -> None:
            return None

    port = conformance.free_port()
    with pytest.raises(conformance.ConformanceError, match="didn't answer"):
        conformance.wait_for_health(f"http://127.0.0.1:{port}/health", Running(), 0)


def test_a_server_that_ignores_sigterm_is_killed():
    calls = []

    class Stubborn:
        def poll(self) -> None:
            return None

        def terminate(self) -> None:
            calls.append("terminate")

        def wait(self, timeout: float) -> int:
            calls.append(f"wait {timeout:.0f}")
            if calls.count("terminate") and "kill" not in calls:
                raise subprocess.TimeoutExpired("op-mcp", timeout)
            return -9

        def kill(self) -> None:
            calls.append("kill")

    conformance.stop(Stubborn())
    assert calls == ["terminate", "wait 10", "kill", "wait 10"]


# --- the CI job ---------------------------------------------------------------------


def _ci_job() -> dict:
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    return workflow["jobs"]["conformance"]


def test_the_ci_job_runs_each_revision_and_keeps_the_results():
    """One step per revision, each with its own time limit; the second runs
    when the first fails, and the results are uploaded either way."""
    job = _ci_job()
    assert job["name"] == "MCP conformance"
    assert job["timeout-minutes"] <= 20
    runs = [
        step
        for step in job["steps"]
        if "scripts/conformance.py run" in step.get("run", "")
    ]
    assert [re.search(r"--spec-version (\S+)", s["run"])[1] for s in runs] == list(
        conformance.REVISIONS
    )
    assert all(step.get("timeout-minutes") for step in runs)
    upload = next(s for s in job["steps"] if "upload-artifact" in s.get("uses", ""))
    assert upload["if"] == "always()"
    install = next(s for s in job["steps"] if "npm ci" in s.get("run", ""))
    assert "--prefix .github/conformance --ignore-scripts" in install["run"]


def test_the_ci_job_can_become_a_required_check():
    """Informational for now; tests/test_rulesets.py's rules hold already, so
    making it required is a change to .github/rulesets/main.json only."""
    job = _ci_job()
    assert not {"if", "needs", "strategy"} & set(job)


def test_a_hang_ends_in_the_scripts_error_not_the_steps_timeout():
    """Each revision's worst case (the suite's list, op-mcp's start, the suite,
    a SIGTERM then a kill) leaves a run step time to start `uv run` and print
    op-mcp's log; and the job outlasts every step it limits, so a slow first
    leg can't cancel the second."""
    worst_case = (
        conformance.LIST_TIMEOUT
        + conformance.HEALTH_TIMEOUT
        + conformance.SUITE_TIMEOUT
        + 2 * conformance.STOP_TIMEOUT
    )
    job = _ci_job()
    limited = [step for step in job["steps"] if "timeout-minutes" in step]
    runs = [s for s in limited if "scripts/conformance.py run" in s["run"]]
    assert runs
    assert all(step["timeout-minutes"] * 60 >= worst_case + 30 for step in runs)
    assert job["timeout-minutes"] >= sum(s["timeout-minutes"] for s in limited)
