"""A click opens OpalaBot in a terminal window of its own (monitors/terminal.py, --chat)."""

import asyncio
import base64
import subprocess
import sys
import types

import pytest

from opalabotcli import cli
from opalabotcli import terminal as T
from opalabotcli.monitors import terminal
from opalabotcli.project import ProjectStore


@pytest.fixture(autouse=True)
def plain_environment(monkeypatch):
    monkeypatch.delenv("OPALABOTCLI_HOME", raising=False)
    monkeypatch.delenv("TERMINAL", raising=False)


def _found(monkeypatch, *names):
    monkeypatch.setattr(terminal.shutil, "which", lambda name: f"/bin/{name}" if name in names else None)


def test_linux_prefers_the_users_terminal_then_the_desktops(monkeypatch):
    _found(monkeypatch, "xterm", "gnome-terminal", "x-terminal-emulator")
    assert terminal.linux_argv(["opala", "a b"]) == ["/bin/x-terminal-emulator", "-e", "opala", "a b"]
    monkeypatch.setenv("TERMINAL", "gnome-terminal")
    assert terminal.linux_argv(["opala"]) == ["gnome-terminal", "--", "opala"]


def test_linux_without_a_terminal_says_so(monkeypatch):
    _found(monkeypatch)
    with pytest.raises(terminal.TerminalError, match="TERMINAL"):
        terminal.linux_argv(["opala"])


def test_wsl_runs_without_a_shell_and_keeps_quotes(monkeypatch):
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    monkeypatch.setattr(terminal.wsl, "powershell", lambda: "powershell.exe")
    argv = terminal.wsl_argv(["opala", "--project=it's & $HOME"], "/my dir")
    script = base64.b64decode(argv[-1]).decode("utf-16-le")
    assert '\'-d Ubuntu --cd "/my dir" --exec opala "--project=it\'\'s & $HOME"\'' in script


def test_wsl_finds_the_distribution_without_the_variable(monkeypatch):
    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    monkeypatch.setattr(terminal.subprocess, "run",
                        lambda *a, **k: types.SimpleNamespace(stdout="\\\\wsl.localhost\\Debian\\\n"))
    assert terminal._wsl_distribution() == "Debian"


def test_mac_quotes_for_the_shell_and_for_applescript():
    script = terminal.mac_argv(["opala", 'a "b"'], "/my dir")[2]
    assert script == 'tell application "Terminal" to do script "cd \'/my dir\' && opala \'a \\"b\\"\'"'


def test_the_data_folder_travels_in_the_command(monkeypatch):
    monkeypatch.setenv("OPALABOTCLI_HOME", "/data")
    assert terminal._with_data_folder(["opala"]) == ["env", "OPALABOTCLI_HOME=/data", "opala"]


@pytest.mark.skipif(sys.platform != "linux", reason="the Linux path")
def test_an_emulator_that_fails_is_reported(monkeypatch, tmp_path):
    from opalabotcli.monitors import tray

    monkeypatch.setattr(terminal.wsl, "is_wsl", lambda: False)
    monkeypatch.setattr(tray, "graphical_environment", lambda: {})
    monkeypatch.setattr(terminal, "linux_argv", lambda command: ["/bin/sh", "-c", "exit 3"])
    with pytest.raises(terminal.TerminalError, match="exit code 3"):
        terminal.open_terminal(["opala"], str(tmp_path))
    monkeypatch.setattr(tray, "graphical_environment", lambda: None)
    with pytest.raises(terminal.TerminalError, match="graphical session"):
        terminal.open_terminal(["opala"])


def test_chat_option_opens_that_chat_or_fails(tmp_path, monkeypatch):
    store = ProjectStore(db_path=str(tmp_path / "s.db"))
    store.create(name="p", mode="auto", model="", project_name="P", project_path=str(tmp_path))
    store.create_chat("p", "c1", "One")
    store.create_chat("p", "c2", "Two")
    args = cli.build_parser().parse_args(["--project=p", "--chat=c1"])
    assert asyncio.run(cli.resolve_project(store, args, pick=True)).current_chat_id == "c1"
    args = cli.build_parser().parse_args(["--project=p", "--chat=gone"])
    monkeypatch.setattr(T, "error", lambda msg: None)
    with pytest.raises(T.AppExit):
        asyncio.run(cli.resolve_project(store, args, pick=True))


def test_chat_without_a_project_is_a_usage_error():
    run = subprocess.run([sys.executable, "-m", "opalabotcli.cli", "--chat", "c1"], capture_output=True, text=True)
    assert run.returncode == 2 and "--chat needs --project" in run.stderr
