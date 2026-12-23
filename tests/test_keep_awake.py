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
import json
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
def test_every_platform_resolves_to_its_own_backend(platform, expected):
    assert backend_for_platform(platform).name == expected


