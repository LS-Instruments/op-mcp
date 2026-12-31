"""op-mcp's entry for the official MCP registry (scripts/registry_entry.py, #705)."""

import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml
from pydantic import SecretStr

from openproject_mcp.settings import OpenProjectSettings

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


def test_the_entry_starts_op_mcp():
    """A wrong setting name passes the registry's own check, and leaves its
    users with a server that can't start."""
    (package,) = registry_entry.entry("9.8.7")["packages"]
    assert package["registryType"] == "pypi"
    assert package["runtimeHint"] == "uvx"
    assert package["transport"] == {"type": "stdio"}
    required = {
        field.validation_alias: field.annotation is SecretStr
        for field in OpenProjectSettings.model_fields.values()
        if field.is_required()
    }
    asked = {
        variable["name"]: variable.get("isSecret", False)
        for variable in package["environmentVariables"]
        if variable["isRequired"]
    }
    assert asked == required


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


@pytest.mark.parametrize(
    ("job", "first_use"),
    [("entry", "The entry is valid"), ("publish", "Publish")],
)
def test_each_job_checks_the_publisher_before_it_runs(job, first_use):
    names = [s.get("name") for s in WORKFLOW["jobs"][job]["steps"]]
    download = _step(job, "Download the publisher, check its checksum")["run"]
    assert re.fullmatch(r"[0-9a-f]{64}", WORKFLOW["env"]["PUBLISHER_SHA256"])
    assert download.index("sha256sum --check --strict") < download.index("tar -xzf")
    assert names.index("Download the publisher, check its checksum") < names.index(
        first_use
    )


def test_only_the_entry_goes_from_one_job_to_the_other():
    (upload,) = [
        s
        for s in WORKFLOW["jobs"]["entry"]["steps"]
        if s.get("uses", "").startswith("actions/upload-artifact@")
    ]
    assert upload["with"]["path"] == "${{ runner.temp }}/registry/server.json"


def test_the_text_comes_from_main_and_the_python_version_from_the_release():
    (checkout,) = [
        s
        for s in WORKFLOW["jobs"]["entry"]["steps"]
        if s.get("uses", "").startswith("actions/checkout@")
    ]
    assert "ref" not in checkout["with"]
    fetch = _step("entry", "The release's Python version")["run"]
    assert 'git fetch --depth 1 origin "refs/tags/v$VERSION"\n' in fetch
    assert "git checkout FETCH_HEAD -- .python-version\n" in fetch


def test_every_check_runs_and_in_time():
    """Each check is a step before the one that relies on it, and none is
    switched off or allowed to fail."""
    jobs = {
        job: [s.get("name") or s["uses"].split("@")[0] for s in config["steps"]]
        for job, config in WORKFLOW["jobs"].items()
    }
    assert jobs == {
        "entry": [
            "The version is the latest release",
            "PyPI has the version, with the registry's name in it",
            "actions/checkout",
            "The release's Python version",
            "astral-sh/setup-uv",
            "Write the entry",
            "Download the publisher, check its checksum",
            "The entry is valid",
            "actions/upload-artifact",
        ],
        "publish": [
            "actions/download-artifact",
            "The entry is still the latest release's",
            "Download the publisher, check its checksum",
            "Publish",
        ],
    }
    conditions = {
        s["name"]: s["if"]
        for config in WORKFLOW["jobs"].values()
        for s in config["steps"]
        if "if" in s
    }
    assert conditions == dict.fromkeys(
        [
            "The version is the latest release",
            "PyPI has the version, with the registry's name in it",
            "The release's Python version",
        ],
        "github.event_name == 'workflow_dispatch'",
    )
    text = (ROOT / ".github" / "workflows" / "registry.yml").read_text("utf-8")
    assert "continue-on-error" not in text


def test_an_input_never_reaches_a_script_as_text():
    """Expressions go through env: a typed version can't add a command."""
    for job in WORKFLOW["jobs"].values():
        for step in job["steps"]:
            assert "${{" not in step.get("run", "")


def _run(tmp_path, step, latest, **env):
    """Run a step's script with a gh that answers with the latest release."""
    gh = tmp_path / "gh"
    gh.write_text(f"#!/bin/sh\necho '{latest}'\n", encoding="utf-8")
    gh.chmod(0o755)
    return subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env={
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "GITHUB_REPOSITORY": "LS-Instruments/op-mcp",
            "RUNNER_TEMP": str(tmp_path),
            **env,
        },
        capture_output=True,
        text=True,
    )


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
    step = _step("entry", "The version is the latest release")
    ran = _run(tmp_path, step, latest, GITHUB_REF=ref, VERSION=version)
    assert ran.returncode == (1 if error else 0), ran.stdout + ran.stderr
    if error:
        assert error in ran.stdout


@pytest.mark.skipif(sys.platform == "win32", reason="the step runs on Linux")
@pytest.mark.parametrize(
    ("change", "latest", "error"),
    [
        ({}, "v2.3.0", None),
        ({}, "v2.3.1", "v2.3.0 is not the latest release"),
        ({"version": "2.2.0"}, "v2.3.0", "isn't op-mcp 2.3.0's"),
        ({"name": "io.github.LS-Instruments/other"}, "v2.3.0", "isn't op-mcp 2.3.0's"),
        ({"packages": []}, "v2.3.0", "isn't op-mcp 2.3.0's"),
    ],
)
def test_the_publishing_job_checks_again(tmp_path, change, latest, error):
    """GitHub can repeat this job alone, days after the first one passed."""
    (tmp_path / "registry").mkdir()
    (tmp_path / "registry" / "server.json").write_text(
        json.dumps(registry_entry.entry("2.3.0") | change), encoding="utf-8"
    )
    step = _step("publish", "The entry is still the latest release's")
    ran = _run(tmp_path, step, latest, VERSION="2.3.0")
    assert ran.returncode == (1 if error else 0), ran.stdout + ran.stderr
    if error:
        assert error in ran.stdout


@pytest.mark.skipif(sys.platform == "win32", reason="the step runs on Linux")
@pytest.mark.parametrize(
    ("info", "error"),
    [
        ({"yanked": False, "description": "mcp-name: NAME -->"}, None),
        ({"yanked": True, "description": "mcp-name: NAME -->"}, "is yanked"),
        ({"yanked": False, "description": "op-mcp"}, "doesn't carry"),
    ],
)
def test_pypi_must_have_the_version_with_the_registrys_name(tmp_path, info, error):
    name = registry_entry.entry("2.3.0")["name"]
    info = info | {"description": info["description"].replace("NAME", name)}
    (tmp_path / "pypi.json").write_text(json.dumps({"info": info}), encoding="utf-8")
    curl = tmp_path / "curl"
    curl.write_text("#!/bin/sh\n", encoding="utf-8")
    curl.chmod(0o755)
    step = _step("entry", "PyPI has the version, with the registry's name in it")
    ran = _run(tmp_path, step, "", VERSION="2.3.0")
    assert ran.returncode == (1 if error else 0), ran.stdout + ran.stderr
    if error:
        assert error in ran.stdout
