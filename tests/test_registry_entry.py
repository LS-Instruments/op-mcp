"""op-mcp's entry for the official MCP registry (scripts/registry_entry.py, #705)."""

import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import registry_entry  # noqa: E402


def test_the_entry_names_the_released_version_and_python():
    server = registry_entry.entry("9.8.7")
    (package,) = server["packages"]
    assert server["version"] == package["version"] == "9.8.7"
    python = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    assert package["runtimeArguments"] == [
        {"type": "named", "name": "--python", "value": python}
    ]
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert package["identifier"] == project["project"]["name"]


@pytest.mark.parametrize("version", ["2.3.0rc1", "v2.3.0", "2.3", "2.3.0\n", "02.3.0"])
def test_only_a_final_version_gets_an_entry(version, capsys):
    assert registry_entry.main([version]) == 1
    printed = capsys.readouterr()
    assert printed.out == "" and "not a final version" in printed.err


def test_the_command_prints_the_entry(capsys):
    assert registry_entry.main(["9.8.7"]) == 0
    assert json.loads(capsys.readouterr().out) == registry_entry.entry("9.8.7")


def test_the_file_itself_names_no_release():
    server = json.loads((ROOT / registry_entry.TEMPLATE).read_text(encoding="utf-8"))
    assert {server["version"], server["packages"][0]["version"]} == {"0.0.0"}


def test_the_readme_proves_that_the_package_is_ours():
    """The registry looks for this line in the package's description on PyPI,
    which is the README (docs: "Package Types", PyPI)."""
    name = registry_entry.entry("9.8.7")["name"]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert re.findall(r"mcp-name: *(\S+)", readme) == [name]


def test_the_registrys_limits():
    """From its schema of 2025-12-11: longer texts are refused."""
    server = registry_entry.entry("9.8.7")
    assert len(server["description"]) <= 100
    assert len(server["title"]) <= 100
    assert re.fullmatch(r"[a-zA-Z0-9.-]+/[a-zA-Z0-9._-]+", server["name"])


WORKFLOW = yaml.safe_load(
    (ROOT / ".github" / "workflows" / "registry.yml").read_text(encoding="utf-8")
)


def _step(job: str, name: str) -> dict:
    (step,) = [s for s in WORKFLOW["jobs"][job]["steps"] if s.get("name") == name]
    return step


def test_only_a_person_publishes_the_entry():
    """A version in the registry can't be changed: no release, push or
    schedule starts the workflow, and a pull request only checks."""
    assert set(WORKFLOW[True]) == {"workflow_dispatch", "pull_request"}
    assert WORKFLOW["jobs"]["publish"]["if"] == (
        "github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'"
    )
    assert WORKFLOW["jobs"]["publish"]["needs"] == "entry"
    others = (ROOT / ".github" / "workflows").glob("*.yml")
    started = [
        path.name
        for path in others
        if path.name != "registry.yml"
        and "registry.yml" in path.read_text(encoding="utf-8")
    ]
    assert started == []


def test_the_job_that_can_publish_runs_no_code_of_the_repository():
    jobs = WORKFLOW["jobs"]
    assert WORKFLOW["permissions"] == {}
    assert jobs["entry"]["permissions"] == {"contents": "read"}
    assert jobs["publish"]["permissions"] == {"id-token": "write"}
    uses = [s["uses"].split("@")[0] for s in jobs["publish"]["steps"] if "uses" in s]
    assert uses == ["actions/download-artifact"]


def test_the_publisher_is_checked_before_it_runs():
    names = [s.get("name") for s in WORKFLOW["jobs"]["entry"]["steps"]]
    download = _step("entry", "Download the publisher, check its checksum")["run"]
    assert re.fullmatch(r"[0-9a-f]{64}", WORKFLOW["env"]["PUBLISHER_SHA256"])
    assert download.index("sha256sum --check --strict") < download.index("tar -xzf")
    assert names.index("Download the publisher, check its checksum") < names.index(
        "The entry is valid"
    )


def test_an_input_never_reaches_a_script_as_text():
    """Expressions go through env: a typed version can't add a command."""
    for job in WORKFLOW["jobs"].values():
        for step in job["steps"]:
            assert "${{" not in step.get("run", "")


@pytest.mark.skipif(sys.platform == "win32", reason="the step runs on Linux")
@pytest.mark.parametrize(
    ("ref", "version", "latest", "error"),
    [
        ("refs/heads/main", "2.3.0", "v2.3.0", None),
        ("refs/heads/other", "2.3.0", "v2.3.0", "Run this workflow on main"),
        ("refs/tags/v2.3.0", "2.3.0", "v2.3.0", "Run this workflow on main"),
        ("refs/heads/main", "2.3.0rc1", "v2.3.0rc1", "not a final version"),
        ("refs/heads/main", "$(id)", "v$(id)", "not a final version"),
        ("refs/heads/main", "2.2.0", "v2.3.0", "v2.2.0 is not the latest release"),
    ],
)
def test_only_the_latest_release_is_published(tmp_path, ref, version, latest, error):
    gh = tmp_path / "gh"
    gh.write_text(f"#!/bin/sh\necho '{latest}'\n", encoding="utf-8")
    gh.chmod(0o755)
    ran = subprocess.run(
        [
            "bash",
            "-e",
            "-c",
            _step("entry", "The version is the latest release")["run"],
        ],
        env={
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "GITHUB_REF": ref,
            "GITHUB_REPOSITORY": "LS-Instruments/op-mcp",
            "VERSION": version,
        },
        capture_output=True,
        text=True,
    )
    assert ran.returncode == (1 if error else 0), ran.stdout + ran.stderr
    if error:
        assert error in ran.stdout
