"""The system must not idle-sleep through an agent turn.

Regression for a turn lost to a standby: the machine suspended mid-turn, every
socket died with it, and on resume the window had lost the stream of a turn the
server still owned -- so the user was met with "An agent turn is still running,
but this window lost its connection to it" and offered to kill the work they
were waiting for. The turn surviving its stream is the other half of this
(`tests/test_agent_turn_overlap.py`); this half is not suspending in the first
place.
"""

import asyncio
import os
import subprocess
import sys
import threading
import time
from unittest.mock import AsyncMock

import pytest

import opalabotcli.agent_stdin as stdin_mod
from opalabotcli import keep_awake
from opalabotcli.keep_awake import SleepInhibitor, backend_for_platform


class FakeBackend:
    name = "fake"

    def __init__(self, fail=False):
        self.starts = []
        self.stops = 0
        self.fail = fail

    def start(self, reason):
        if self.fail:
            raise OSError("no inhibitor here")
        self.starts.append(reason)

    def stop(self):
        self.stops += 1


def test_the_hold_is_taken_once_and_released_once():
    backend = FakeBackend()
    inhibitor = SleepInhibitor(backend)

    assert inhibitor.acquire("turn") is True
    assert inhibitor.active is True
    assert backend.starts == ["turn"]

    inhibitor.release()
    assert inhibitor.active is False
    assert backend.stops == 1


def test_a_nested_holder_cannot_release_the_outer_one():
    """A worker delegation inside a turn must not let the system sleep."""
    backend = FakeBackend()
    inhibitor = SleepInhibitor(backend)

    inhibitor.acquire("turn")
    inhibitor.acquire("worker")
    assert backend.starts == ["turn"]

    inhibitor.release()
    assert inhibitor.active is True, "the turn still holds it"
    assert backend.stops == 0

    inhibitor.release()
    assert inhibitor.active is False
    assert backend.stops == 1


def test_a_release_without_a_hold_does_nothing():
    backend = FakeBackend()
    inhibitor = SleepInhibitor(backend)

    inhibitor.release()
    assert backend.stops == 0
    assert inhibitor.holders == 0

    # And the counter did not go negative, so the next real pair still works.
    inhibitor.acquire("turn")
    inhibitor.release()
    assert backend.stops == 1


def test_a_machine_that_cannot_inhibit_sleep_still_runs_its_turns(capsys):
    """Failing to hold off sleep is reported once, never raised into the turn."""
    backend = FakeBackend(fail=True)
    inhibitor = SleepInhibitor(backend)

    assert inhibitor.acquire("turn") is False
    assert inhibitor.active is False
    assert "Could not keep the system awake" in capsys.readouterr().err

    inhibitor.release()
    inhibitor.acquire("turn")
    assert capsys.readouterr().err == "", "the warning does not repeat every turn"


@pytest.mark.parametrize(
    "platform, expected",
    [("win32", "windows"), ("darwin", "macos"), ("linux", "linux"), ("sunos5", "none")],
)
def test_every_platform_resolves_to_its_own_backend(platform, expected, monkeypatch):
    monkeypatch.setattr(keep_awake, "is_wsl", lambda: False)
    assert backend_for_platform(platform).name == expected


# ── a hold is real, and ends with OpalaBot ──────────────────────────────────

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="the child-process backends are for POSIX hosts")


@posix_only
def test_a_child_that_holds_is_ended_by_stop():
    backend = keep_awake._SubprocessBackend("test", keep_awake._HOLD)
    backend.start("turn")
    process = backend._process
    assert process.poll() is None
    backend.stop()
    assert process.returncode == 0


@posix_only
def test_a_refused_hold_is_an_error_and_not_a_hold():
    backend = keep_awake._SubprocessBackend("test", ["sh", "-c", "echo 'Access denied' >&2; exit 1"])
    messages = []
    inhibitor = SleepInhibitor(backend)
    assert inhibitor.acquire(report=messages.append) is False
    assert len(messages) == 1 and "Access denied" in messages[0]


@posix_only
def test_a_child_that_never_answers_is_given_up(monkeypatch):
    monkeypatch.setattr(keep_awake._SubprocessBackend, "READY_TIMEOUT", 0.2)
    with pytest.raises(OSError, match="no answer"):
        keep_awake._SubprocessBackend("test", ["sleep", "30"]).start("turn")


@posix_only
def test_the_child_ends_when_opalabot_is_killed():
    script = ("import time; from opalabotcli import keep_awake as k; b = k._SubprocessBackend('t', k._HOLD); "
              "b.start('x'); print(b._process.pid, flush=True); time.sleep(60)")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    parent = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, cwd=root)
    child = int(parent.stdout.readline())
    parent.kill()
    parent.wait()
    parent.stdout.close()

    def alive():
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            return False
        # Nobody may have reaped it yet; a zombie holds nothing.
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(child)], capture_output=True, text=True).stdout
        return bool(state.strip()) and not state.strip().startswith("Z")

    assert wait_until(lambda: not alive())


def test_wsl_asks_windows(monkeypatch):
    monkeypatch.setattr(keep_awake, "is_wsl", lambda: True)
    monkeypatch.setattr(keep_awake, "powershell", lambda: "powershell.exe")
    backend = backend_for_platform("linux")
    assert backend.name == "wsl" and "SetThreadExecutionState" in backend._command[-1]
    monkeypatch.setattr(keep_awake, "powershell", lambda: "")
    assert backend_for_platform("linux").name == "none"


# ── turns ────────────────────────────────────────────────────────────────────

def wait_until(condition, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def turns(monkeypatch):
    """`handle_run` around a scripted turn, with a fake backend and a short delay."""
    backend = FakeBackend()
    monkeypatch.setattr(keep_awake, "inhibitor", SleepInhibitor(backend))
    monkeypatch.setattr(keep_awake, "TURN_HOLD_DELAY", 0.05)
    monkeypatch.setattr(stdin_mod, "_take_turn_lease", lambda data: None)
    monkeypatch.setattr(stdin_mod, "_release_turn_lease", lambda lease: None)
    monkeypatch.setattr(stdin_mod, "_open_plugin_servers", AsyncMock())

    def run(turn):
        monkeypatch.setattr(stdin_mod, "_handle_run", turn)
        return asyncio.run(stdin_mod.handle_run({}))

    return backend, run


def test_a_long_turn_holds_until_it_ends(turns):
    backend, run = turns

    async def turn(_data):
        for _ in range(200):
            await asyncio.sleep(0.01)
            if backend.starts:
                break
        assert backend.starts and backend.stops == 0
        raise ValueError("a turn that fails lets go too")

    with pytest.raises(ValueError):
        run(turn)
    assert wait_until(lambda: backend.stops == 1)


def test_a_short_turn_takes_no_hold(turns):
    backend, run = turns

    async def turn(_data):
        return "done"

    assert run(turn) == "done"
    time.sleep(0.15)
    assert backend.starts == [] and backend.stops == 0


def test_a_hold_taken_as_the_turn_ends_is_dropped(monkeypatch):
    backend = FakeBackend()
    started = threading.Event()

    def slow_start(reason):
        started.set()
        time.sleep(0.1)
        backend.starts.append(reason)

    monkeypatch.setattr(backend, "start", slow_start)
    monkeypatch.setattr(keep_awake, "inhibitor", SleepInhibitor(backend))
    before = None
    with keep_awake.TurnHold(delay=0):
        assert started.wait(5)
        before = time.monotonic()
    assert time.monotonic() - before < 0.09, "ending the turn does not wait for the hold"
    assert wait_until(lambda: backend.stops == 1)
    assert keep_awake.inhibitor.holders == 0


def test_a_failure_is_reported_in_the_turn(turns, monkeypatch):
    backend, run = turns
    backend.fail = True
    warnings = []
    monkeypatch.setattr(stdin_mod, "_report_warning", warnings.append)

    async def turn(_data):
        for _ in range(200):
            await asyncio.sleep(0.01)
            if warnings:
                return

    run(turn)
    assert len(warnings) == 1 and "keep the system awake" in warnings[0]
