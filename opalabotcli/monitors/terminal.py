"""Open a terminal window that runs a command.

The daemon and the tray icon have no terminal, and OpalaBot needs one: a click
on a notification, or the tray's *Open OpalaBot*, starts it in a new window.

- WSL: a Windows console running ``wsl.exe``, since the desktop is Windows'.
- Windows: a new console, which opens in the user's default terminal app.
- macOS: Terminal.
- Linux: ``$TERMINAL``, then the desktop's default, then the known emulators.

A desktop's terminal often is one long-lived process that ignores the
environment of whoever asks it for a window, so the data folder in use is
written into the command itself.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys

from opalabotcli import wsl

#: Emulators and what introduces the command, which follows as separate arguments.
_LINUX_TERMINALS = (
    ("xdg-terminal-exec", ()),
    ("x-terminal-emulator", ("-e",)),
    ("ptyxis", ("--",)),
    ("kgx", ("--",)),
    ("gnome-terminal", ("--",)),
    ("konsole", ("-e",)),
    ("xfce4-terminal", ("-x",)),
    ("mate-terminal", ("-x",)),
    ("kitty", ()),
    ("alacritty", ("-e",)),
    ("foot", ()),
    ("xterm", ("-e",)),
)

#: How long an emulator has to fail. One that is still running opened its window.
_FAILURE_WINDOW = 1.5


class TerminalError(RuntimeError):
    """No terminal window could be opened; the message says why."""


def _with_data_folder(command: list[str]) -> list[str]:
    home = os.environ.get("OPALABOTCLI_HOME")
    return ["env", f"OPALABOTCLI_HOME={home}", *command] if home else list(command)


def _wsl_distribution() -> str:
    """The name of this distribution; a systemd service does not get the variable."""
    name = os.environ.get("WSL_DISTRO_NAME", "")
    if name:
        return name
    try:
        root = subprocess.run(["wslpath", "-w", "/"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise TerminalError(f"Could not find the name of this WSL distribution: {exc}") from None
    parts = [part for part in root.strip().split("\\") if part]  # \\wsl.localhost\<name>\
    if len(parts) < 2:
        raise TerminalError("Could not find the name of this WSL distribution.")
    return parts[1]


def _powershell_string(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def wsl_argv(command: list[str], cwd: str) -> list[str]:
    """PowerShell opening a console that runs *command* in this distribution.

    ``--exec`` runs it without a shell, so nothing in an argument is expanded.
    """
    import base64

    powershell = wsl.powershell()
    if not powershell:
        raise TerminalError("Windows' PowerShell was not found, so no terminal window can be opened from WSL.")
    line = subprocess.list2cmdline(["-d", _wsl_distribution(), "--cd", cwd, "--exec", *command])
    script = ("$ErrorActionPreference = 'Stop'; "
              f"Start-Process -FilePath wsl.exe -ArgumentList {_powershell_string(line)}")
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return [powershell, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


def mac_argv(command: list[str], cwd: str) -> list[str]:
    line = f"cd {shlex.quote(cwd)} && {shlex.join(command)}"
    quoted = line.replace("\\", "\\\\").replace('"', '\\"')
    return ["osascript", "-e", f'tell application "Terminal" to do script "{quoted}"',
            "-e", 'tell application "Terminal" to activate']


def linux_argv(command: list[str]) -> list[str]:
    chosen = os.environ.get("TERMINAL", "")
    if chosen and shutil.which(chosen):
        flags = dict(_LINUX_TERMINALS).get(os.path.basename(chosen), ("-e",))
        return [chosen, *flags, *command]
    for name, flags in _LINUX_TERMINALS:
        if path := shutil.which(name):
            return [path, *flags, *command]
    raise TerminalError("No terminal emulator was found. Set TERMINAL to the one you use.")


def _run_to_the_end(argv: list[str]) -> None:
    """For a launcher that returns as soon as it asked for the window."""
    try:
        result = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise TerminalError(f"The terminal window was not opened: {exc}") from None
    if result.returncode:
        raise TerminalError(f"The terminal window was not opened: {result.stderr.strip()[:500]}")


def open_terminal(command: list[str], cwd: str = "") -> None:
    """Run *command* in a new terminal window; raises `TerminalError`."""
    folder = cwd if cwd and os.path.isdir(cwd) else os.path.expanduser("~")
    if sys.platform == "win32":
        # pythonw.exe, which background processes run on, has no console to show.
        executable = command[0]
        if os.path.basename(executable).lower() == "pythonw.exe":
            executable = os.path.join(os.path.dirname(executable), "python.exe")
        try:
            subprocess.Popen([executable, *command[1:]], cwd=folder,
                             creationflags=subprocess.CREATE_NEW_CONSOLE)
        except OSError as exc:
            raise TerminalError(f"The terminal window was not opened: {exc}") from None
        return
    command = _with_data_folder(command)
    if sys.platform == "darwin":
        _run_to_the_end(mac_argv(command, folder))
        return
    if wsl.is_wsl():
        _run_to_the_end(wsl_argv(command, folder))
        return
    from .tray import graphical_environment

    env = graphical_environment()
    if env is None:
        raise TerminalError("No graphical session was found, so no terminal window can be opened.")
    argv = linux_argv(command)
    try:
        process = subprocess.Popen(argv, cwd=folder, env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        raise TerminalError(f"{argv[0]} did not start: {exc}") from None
    try:
        code = process.wait(timeout=_FAILURE_WINDOW)
    except subprocess.TimeoutExpired:
        return
    if code:
        raise TerminalError(f"{argv[0]} did not open a window (exit code {code}).")
