"""One Rails process for a session's scripts (tests/openproject_container.py,
#588): the real loop in the computer's own Ruby, behind a stand-in ``docker``."""

import shutil
import stat
import time

import openproject_container as oc
import pytest
from system_env import posix_only

pytestmark = pytest.mark.skipif(shutil.which("ruby") is None, reason="needs Ruby")

DOCKER = r"""#!/bin/sh
# docker exec NAME sh -c "kill -9 PID" | docker exec -i -u app -w /app NAME bundle ... LOOP
{ printf "%.60s" "$*" | tr "\n" " "; echo; } >> "$CALLS"
if [ "$3" = sh ]; then exec sh -c "$5"; fi
for loop in "$@"; do :; done
echo "a warning from the boot"
exec ruby -e '
  module ActiveRecord
    class Base
      def self.connection; self; end
      def self.clear_query_cache; end
      def self.uncached; yield; end
    end
  end
  module RequestStore
    def self.store; @store ||= {}; end
    def self.clear!; store.clear; end
  end
' -e "$loop"
"""


@pytest.fixture(autouse=True)
def calls(monkeypatch, tmp_path):
    """The stand-in ``docker`` first on PATH; the calls it got."""
    posix_only("shell scripts as programs")
    docker = tmp_path / "bin" / "docker"
    docker.parent.mkdir()
    docker.write_text(DOCKER, encoding="utf-8")
    docker.chmod(docker.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", str(docker.parent), prepend=":")
    monkeypatch.setenv("CALLS", str(tmp_path / "calls"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("OPENPROJECT_TEST_INSTANCE_SETTINGS", "1")
    monkeypatch.setattr(oc, "_rails_processes", {})
    yield lambda: (tmp_path / "calls").read_text(encoding="utf-8").splitlines()
    oc.stop_rails_processes()


def _pid(name="c"):
    return oc.rails_runner(name, "puts Process.pid").stdout


def test_every_script_runs_in_one_process(calls):
    assert _pid() == _pid()
    assert len(calls()) == 1


def test_each_container_has_its_own():
    assert _pid("c") != _pid("d")


def test_the_output_is_the_script_s_alone():
    result = oc.rails_runner("c", 'puts "ä\nb"; warn "careful"')
    assert (result.stdout, result.stderr) == ("ä\nb\n", "careful\n")
    assert oc.rails_runner("c", "1").stdout == ""


def test_scripts_do_not_see_each_other_s_state():
    oc.rails_runner("c", "x = 1; RequestStore.store[:user] = 2")
    result = oc.rails_runner("c", "puts defined?(x).inspect, RequestStore.store")
    assert result.stdout == "nil\n{}\n"


def test_a_script_that_fails_leaves_the_process_running(calls):
    pid = _pid()
    with pytest.raises(oc.OpenProjectHarnessError, match="no such project"):
        oc.rails_runner("c", 'raise "no such project"')
    with pytest.raises(oc.OpenProjectHarnessError):
        oc.rails_runner("c", "this is not ruby")
    with pytest.raises(oc.OpenProjectHarnessError):
        oc.rails_runner("c", "exit 3")
    assert _pid() == pid


def test_a_script_that_hangs_is_killed_in_the_container(calls):
    _pid()
    started = time.monotonic()
    with pytest.raises(oc.OpenProjectHarnessError, match="timed out after 1s"):
        oc.rails_runner("c", "sleep", timeout=1)
    assert time.monotonic() - started < 10
    assert calls()[-1].startswith("exec c sh -c kill -9 ")
    assert _pid()  # a new process


def test_an_interrupted_script_leaves_no_answer_behind(monkeypatch):
    """Ctrl-C while waiting: the next script must not read the late answer."""
    _pid()
    process = oc._rails_processes["c"]

    def interrupted(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(process, "_answer", interrupted)
    with pytest.raises(KeyboardInterrupt):
        oc.rails_runner("c", 'puts "DELETED=1"')
    assert oc.rails_runner("c", 'puts "second"').stdout == "second\n"


@pytest.mark.skipif(shutil.which("pkill") is None, reason="needs pkill")
def test_a_boot_that_hangs_is_killed_in_the_container(monkeypatch, calls):
    monkeypatch.setattr(oc, "RAILS_LOOP", "# MARK\nsleep")
    with pytest.raises(oc.OpenProjectHarnessError, match="timed out after 1s"):
        oc.rails_runner("c", "puts 1", timeout=1)
    assert calls()[-1].startswith("exec c sh -c pkill -9 -f op-mcp-")


def test_a_process_that_ends_says_so_and_is_replaced():
    first = _pid()
    with pytest.raises(oc.OpenProjectHarnessError, match="a warning from the boot"):
        oc.rails_runner("c", "exit!")
    assert _pid() != first


def test_a_shared_container_gets_no_kept_process(monkeypatch):
    monkeypatch.setenv("OPENPROJECT_TEST_INSTANCE_SETTINGS", "0")
    monkeypatch.setattr(oc, "RailsProcess", pytest.fail)
    oc.rails_runner("c", "puts 1")
    assert oc._rails_processes == {}


def test_the_end_of_the_session_stops_them():
    _pid()
    process = oc._rails_processes["c"]
    oc.stop_rails_processes()
    assert not process.alive()
