"""`!command` in the terminal front-end: the user's own shell command (PROJECT_DESIGN 2.20.7).

Claude Code's `!` prefix runs a command in the shell without asking the model,
shows its output, and puts the command and its output in the conversation so
the next message can refer to them. This module is that for the OpalaBot REPL.

* The command is the **user's**, not the agent's: it runs on this machine in the
  project folder, never in the agent's Docker sandbox and never behind the
  permission gate, exactly as if typed in the desktop app's integrated
  terminal. It gets the same ``PATH`` as that terminal
  (`external_tools.environment_with_managed_tools`), so the pandoc
  the app installed are found.
* The shell is the one the integrated terminal uses: PowerShell on Windows, and
  the user's login shell (``$SHELL``, else ``/bin/sh``) elsewhere. Each command
  runs in a fresh shell started in the project folder, so ``!cd`` does not
  carry over to the next command.
* Output is streamed to the terminal as it arrives and kept for the agent. The
  keyboard stays with the command, so a prompt it asks reaches the user.
  Ctrl+C reaches the command through the terminal; a command still running
  after a second Ctrl+C is stopped.
* What the agent sees: every command run since the last message of the same
  chat, with its exit code and output (cut at `CONTEXT_OUTPUT_LIMIT`, keeping
  the start and the end), is put before the next message in a
  ``<user-shell-command>`` block and stored with it, since the agent's history
  is rebuilt from the stored chat. Opening another chat drops what was pending
  for the previous one.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass

#: The prefix that turns an input line into a shell command.
SHELL_PREFIX = "!"

#: Characters of one command's output kept for the agent.
CONTEXT_OUTPUT_LIMIT = 20_000
_CONTEXT_HEAD = 6_000

#: Seconds a command has to end after the second Ctrl+C before it is killed.
_KILL_GRACE_SECONDS = 1.0


@dataclass
class ShellRun:
    command: str
    cwd: str
    exit_code: int | None
    output: str
    chat_id: str
    interrupted: bool = False
    error: str = ""


def is_shell_line(line: str) -> bool:
    return line.startswith(SHELL_PREFIX)


def shell_name() -> str:
    """The shell `!` commands run in, as shown to the user."""
    if os.name == "nt":
        return "PowerShell"
    return os.path.basename(_posix_shell())


def _posix_shell() -> str:
    shell = os.environ.get("SHELL", "").strip()
    if shell and os.path.isfile(shell) and os.access(shell, os.X_OK):
        return shell
    return "/bin/sh"


def shell_argv(command: str) -> list[str]:
    """The argument vector that runs *command* in the user's shell."""
    if os.name == "nt":
        powershell = shutil.which("powershell.exe") or "powershell.exe"
        # The output goes to a pipe: without this PowerShell encodes it in the
        # console's OEM code page, and every non-ASCII character is garbled.
        utf8 = "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; $OutputEncoding=[System.Text.Encoding]::UTF8; "
        return [powershell, "-NoLogo", "-NoProfile", "-Command", utf8 + command]
    return [_posix_shell(), "-c", command]


def run_shell_command(command: str, cwd: str, *, write, stop: threading.Event | None = None) -> ShellRun:
    """Run *command*, passing its output to ``write`` as it arrives; blocking.

    ``stop`` set while the command runs stops it (the second Ctrl+C).
    """
    from .external_tools import environment_with_managed_tools

    if os.name == "nt":
        # Ctrl+C must reach the command. A process started in a new process
        # group carries the "ignore Ctrl+C" console flag and passes it on, and
        # the command would then run on through every Ctrl+C -- the integrated
        # terminal clears it for the same reason.
        enable_ctrl_c_for_children()
    with _console_code_page_kept():
        return _run(command, cwd, write=write, stop=stop, env=environment_with_managed_tools())


def enable_ctrl_c_for_children():
    """Make sure the Windows shell we spawn will honour Ctrl+C.

    A process ignores CTRL_C_EVENT when its "ignore Ctrl+C" console flag is set,
    and the flag is inherited from the process that created it. OpalaBot gets
    the flag whenever it was started in a new process group (as any launcher
    may), and the shell then kept running whatever command was in progress.
    Clearing it here restores the default every console program expects.
    Returns True when the flag was cleared.
    """
    if sys.platform != "win32":
        return False
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    if kernel32.SetConsoleCtrlHandler(None, False):
        return True
    print(f"[Terminal] could not enable Ctrl+C for the shell "
          f"(SetConsoleCtrlHandler failed, error {ctypes.get_last_error()})")
    return False


@contextlib.contextmanager
def _console_code_page_kept():
    """Give the console its output code page back after the command.

    `shell_argv` has PowerShell write UTF-8, and setting its output encoding
    sets the code page of the console it shares with this process -- and with
    the user's terminal after OpalaBot exits.
    """
    if os.name != "nt":
        yield
        return
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    saved = kernel32.GetConsoleOutputCP()
    try:
        yield
    finally:
        if saved and kernel32.GetConsoleOutputCP() != saved:
            kernel32.SetConsoleOutputCP(saved)


def _run(command: str, cwd: str, *, write, stop, env) -> ShellRun:
    try:
        process = subprocess.Popen(
            shell_argv(command),
            cwd=cwd or None,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    except OSError as exc:
        return ShellRun(command, cwd, None, "", "", error=str(exc))

    watcher = None
    if stop is not None:
        def _watch() -> None:
            while process.poll() is None:
                if stop.wait(0.1):
                    _stop_process(process)
                    return

        watcher = threading.Thread(target=_watch, daemon=True)
        watcher.start()

    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    chunks: list[str] = []
    stream = process.stdout
    read = getattr(stream, "read1", stream.read)
    while True:
        data = read(4096)
        if not data:
            break
        text = decoder.decode(data).replace("\r\n", "\n")
        if text:
            chunks.append(text)
            write(text)
    tail = decoder.decode(b"", final=True)
    if tail:
        chunks.append(tail)
        write(tail)
    exit_code = process.wait()
    if watcher is not None:
        watcher.join(timeout=1)
    return ShellRun(
        command, cwd, exit_code, "".join(chunks), "",
        interrupted=bool(stop is not None and stop.is_set()),
    )


def _stop_process(process: subprocess.Popen) -> None:
    """Stop the command and whatever it started."""
    deadline = time.monotonic() + _KILL_GRACE_SECONDS
    while process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    if process.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                capture_output=True, stdin=subprocess.DEVNULL, timeout=15,
            )
        else:
            process.kill()
    except (OSError, subprocess.SubprocessError):
        pass


async def run_in_terminal(state, command: str) -> ShellRun:
    """Run a `!` command for the REPL: show it, stream its output, keep it for the agent."""
    from rich.markup import escape

    from . import terminal as T
    from .cli import _install_sigint
    from .i18n import _

    cwd = state.project.project_path or os.getcwd()
    console = T.console
    console.print(f"[bold magenta]![/bold magenta] [bold]{escape(command)}[/bold]")

    at_line_start = [True]

    def write(text: str) -> None:
        target = console.file
        target.write(text)
        target.flush()
        at_line_start[0] = text.endswith("\n")

    stop = threading.Event()
    presses = [0]

    def on_ctrl_c() -> None:
        # The first Ctrl+C reached the command through the terminal, like any
        # program's; one that ignores it is stopped by the second.
        presses[0] += 1
        if presses[0] >= 2:
            stop.set()

    restore = _install_sigint(on_ctrl_c)
    try:
        run = await asyncio.to_thread(run_shell_command, command, cwd, write=write, stop=stop)
    finally:
        restore()
    if not at_line_start[0]:
        console.print()
    run.chat_id = str(getattr(state.project, "current_chat_id", "") or "")
    run.interrupted = run.interrupted or presses[0] > 0
    if run.error:
        T.error(_("cli_shell_failed", err=run.error))
        return run
    status = _("cli_shell_exit_code", code=run.exit_code)
    if run.interrupted:
        status += " · " + _("cli_shell_interrupted")
    style = "green" if run.exit_code == 0 else "red"
    console.print(f"  [{style}]⎿[/{style}] [dim]{escape(status)} · {escape(_('cli_shell_for_agent'))}[/dim]")
    pending = getattr(state, "shell_context", None)
    if pending is not None:
        pending.append(run)
    return run


def _fit_output(text: str) -> str:
    text = text.strip("\n")
    if len(text) <= CONTEXT_OUTPUT_LIMIT:
        return text
    omitted = len(text) - CONTEXT_OUTPUT_LIMIT
    tail = CONTEXT_OUTPUT_LIMIT - _CONTEXT_HEAD
    return text[:_CONTEXT_HEAD] + f"\n... [{omitted} characters omitted] ...\n" + text[-tail:]


def context_block(run: ShellRun) -> str:
    """How one command reaches the agent."""
    status = "interrupted" if run.interrupted else f"exit code {run.exit_code}"
    output = _fit_output(run.output)
    return (
        f'<user-shell-command shell="{shell_name()}" cwd="{run.cwd}" status="{status}">\n'
        f"$ {run.command}\n"
        f"{output if output else '(no output)'}\n"
        "</user-shell-command>"
    )


def take_context(state, message: str) -> str:
    """*message* with the commands run since the last message of this chat put before it.

    Commands run in another chat are dropped: they were context for that one.
    """
    pending = getattr(state, "shell_context", None)
    if not pending:
        return message
    chat_id = str(getattr(state.project, "current_chat_id", "") or "")
    runs = [run for run in pending if run.chat_id == chat_id and not run.error]
    pending.clear()
    if not runs:
        return message
    preface = (
        "The user ran these commands in their own terminal (not through your tools); "
        "the command and its output follow.\n"
    )
    blocks = "\n".join(context_block(run) for run in runs)
    return f"{preface}{blocks}\n\n{message}"


__all__ = [
    "SHELL_PREFIX",
    "ShellRun",
    "context_block",
    "is_shell_line",
    "run_in_terminal",
    "run_shell_command",
    "shell_argv",
    "shell_name",
    "take_context",
]
