"""Ctrl+C reaches the commands the CLI runs on Windows (cli_shell.enable_ctrl_c_for_children)."""

import sys

from opalabotcli import cli_shell


def test_enabling_ctrl_c_clears_the_inherited_ignore_flag(monkeypatch):
    import ctypes

    calls = []

    class _Kernel32:
        def SetConsoleCtrlHandler(self, handler, add):
            calls.append((handler, add))
            return 1

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda name, use_last_error=False: _Kernel32(), raising=False)

    assert cli_shell.enable_ctrl_c_for_children() is True
    # (NULL, FALSE) is the documented call that makes a process -- and the
    # processes it creates afterwards -- honour Ctrl+C again.
    assert calls == [(None, False)]


def test_a_failure_to_enable_ctrl_c_is_reported(monkeypatch, capsys):
    import ctypes

    class _Kernel32:
        def SetConsoleCtrlHandler(self, handler, add):
            return 0

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda name, use_last_error=False: _Kernel32(), raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)

    assert cli_shell.enable_ctrl_c_for_children() is False
    assert "error 5" in capsys.readouterr().out


def test_enabling_ctrl_c_is_a_no_op_outside_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert cli_shell.enable_ctrl_c_for_children() is False
