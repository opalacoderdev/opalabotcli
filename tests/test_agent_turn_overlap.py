"""One agent turn at a time, and a turn outlives its lost client stream.

Regression for a turn parked on `ask_question` whose GUI stream was lost (system
standby): the GUI started a second turn, the first turn's cancellation ran its
cleanup in the middle of the second, removed the second turn's GUI input hooks,
and the second turn's question went to `input()` on the server console. A lost
stream must also never end a turn that is only waiting for the user's answer.
"""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest

import opalabotcli.agent_stdin as stdin_mod
import opalabotcli.terminal as T


def _hooks():
    return {name: getattr(T, name) for name in stdin_mod._TURN_INPUT_HOOK_NAMES}


def test_removing_an_earlier_turns_hooks_keeps_a_later_turns_hooks(monkeypatch):
    for name in stdin_mod._TURN_INPUT_HOOK_NAMES:
        monkeypatch.setattr(T, name, None)

    async def a_confirm(*_a, **_k): ...
    async def a_ask(*_a, **_k): ...
    async def a_terminal(*_a, **_k): ...
    async def b_confirm(*_a, **_k): ...
    async def b_ask(*_a, **_k): ...
    async def b_terminal(*_a, **_k): ...

    restore_a = stdin_mod._install_turn_input_hooks(a_confirm, a_ask, a_terminal)
    restore_b = stdin_mod._install_turn_input_hooks(b_confirm, b_ask, b_terminal)

    restore_a()
    assert _hooks() == {
        "_async_confirm_hook": b_confirm,
        "_async_ask_hook": b_ask,
        "_async_interactive_terminal_hook": b_terminal,
    }

    restore_b()
    assert T._async_ask_hook is a_ask


def test_a_single_turn_restores_every_hook_it_installed(monkeypatch):
    for name in stdin_mod._TURN_INPUT_HOOK_NAMES:
        monkeypatch.setattr(T, name, None)

    async def hook(*_a, **_k): ...

    restore = stdin_mod._install_turn_input_hooks(hook, hook, hook)
    restore()
    assert set(_hooks().values()) == {None}


