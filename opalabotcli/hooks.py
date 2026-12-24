"""User hooks: commands OpalaBot runs at fixed moments, configured in ``hooks.json``.

Modelled on Claude Code's hooks. The configuration lives in
``<opalabotcli home>/hooks.json`` and only there: a hook is a command run on this
machine, so it is the user's own setting, never something a project folder (or a
project mirrored from another device) can bring along.

    {
      "hooks": {
        "PreCompact": [
          {"matcher": "auto|manual",
           "hooks": [{"type": "command", "command": "python backup.py", "timeout": 60}]}
        ],
        "PostCompact": [ ... ]
      }
    }

``matcher`` is a regular expression matched in full against the event's subject
(for the compaction events, the trigger: ``manual`` or ``auto``; for
``SessionEnd``, the reason); empty or ``*`` matches everything, and
``UserPromptSubmit`` and ``Stop`` have no subject, so their matcher is not read.
Each command runs in the project folder, with the event as a JSON object on its
standard input and ``OPALABOTCLI_HOOK_EVENT`` / ``OPALABOTCLI_PROJECT_DIR`` /
``CLAUDE_PROJECT_DIR`` in its environment.

Without ``args`` the command is a line for the system shell. With ``args`` (exec
form) ``command`` is a program, started directly with exactly those arguments;
``${CLAUDE_PROJECT_DIR}`` and ``${OPALABOTCLI_PROJECT_DIR}`` are replaced in both.
A Claude Code field that would change when or how a hook runs and is not
supported here (``UNSUPPORTED_FIELDS``) is an error, not ignored.

Exit codes, as in Claude Code:

- ``0``: success; what the command printed is used by the event (see each event).
- ``2``: a blocking error; for an event that can be blocked, it is stopped and
  the command's standard error is the reason. Elsewhere it is reported like any
  other failure.
  A ``Stop`` hook whose script is missing also ends with 2 (``python gone.py``):
  with nothing on standard output and "No such file" or "can't open" on standard
  error it is a non-blocking error, as in Claude Code, and so for any hook of a
  plugin.
- anything else, a timeout, or a command that cannot start: a non-blocking
  error. It is reported to the user and the event goes on.

Output longer than ``MAX_HOOK_OUTPUT_CHARS`` is not used and is reported, rather
than cut to fit.

``UserPromptSubmit`` and ``Stop`` also read a JSON object printed with exit code
0: ``decision: "block"`` with ``reason``, ``hookSpecificOutput.additionalContext``,
``continue: false`` with ``stopReason``, and ``systemMessage``. Other fields are
not used. Output that opens as an object and is not valid JSON is an error.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Any

from .subprocess_utils import kill_process_tree, utf8_text_kwargs

HOOKS_FILE_NAME = "hooks.json"

HOOK_EVENTS = {
    # Before a compaction's summary is requested. Output: extra instructions for
    # the summary. Exit code 2 blocks the compaction.
    "PreCompact": {"blockable": True},
    # After the summary exists, before it replaces the context. Output: extra
    # context placed after the summary in what the agent continues from.
    "PostCompact": {"blockable": False},
    # A message was sent, before it is stored or reaches the model. Output:
    # context added to it. Exit code 2 refuses the message.
    "UserPromptSubmit": {"blockable": True, "json": True, "matcher": False, "timeout": 30},
    # The answer is complete (not after an interruption or a failure). Exit code
    # 2, or context in the JSON output, sends the agent back to work with it.
    "Stop": {"blockable": True, "json": True, "matcher": False},
    # The terminal session leaves a chat. Subject: the reason (`clear`, `resume`,
    # `prompt_input_exit`, `other`). Output is not used.
    "SessionEnd": {"blockable": False, "timeout": 1.5},
}

#: Claude Code fields a hook may not carry here, since ignoring them would run it
#: at another moment, in another shell or with another effect than written.
UNSUPPORTED_FIELDS = ("async", "asyncRewake", "if", "shell")

_PLACEHOLDERS = ("${CLAUDE_PROJECT_DIR}", "${OPALABOTCLI_PROJECT_DIR}")
_MISSING_SCRIPT = re.compile(r"no such file|can't open", re.IGNORECASE)

DEFAULT_HOOK_TIMEOUT = 60
MAX_HOOK_TIMEOUT = 600
MAX_HOOK_OUTPUT_CHARS = 20_000
BLOCKING_EXIT_CODE = 2


class HookConfigError(ValueError):
    """``hooks.json`` cannot be used as written."""


@dataclass
class HookCommand:
    command: str
    timeout: float = DEFAULT_HOOK_TIMEOUT
    #: Exec form: the program's arguments. None runs ``command`` in the shell.
    args: list[str] | None = None
    #: The plugin that brings this hook and its folder; '' for the user's own.
    plugin: str = ""
    plugin_root: str = ""

    def command_line(self) -> str:
        return self.command if self.args is None else " ".join([self.command, *self.args])

    def label(self) -> str:
        return f"plugin {self.plugin}: {self.command_line()}" if self.plugin else self.command_line()


@dataclass
class HookMatcher:
    matcher: str
    hooks: list[HookCommand] = field(default_factory=list)

    def matches(self, subject: str) -> bool:
        pattern = (self.matcher or "").strip()
        if pattern in ("", "*"):
            return True
        return re.fullmatch(pattern, subject or "") is not None


@dataclass
class HookResult:
    """What one command did, as reported to the user."""

    event: str
    command: str
    outcome: str  # "ok", "blocked", "error", "timeout"
    exit_code: int | None = None
    output: str = ""
    message: str = ""
    #: From the JSON output: a message for the user, and ``continue: false``.
    system_message: str = ""
    stop: bool = False
    stop_reason: str = ""

    def to_dict(self) -> dict:
        return {
            "event": self.event,
            "command": self.command,
            "outcome": self.outcome,
            "exit_code": self.exit_code,
            "message": self.message,
        }


def hooks_file_path() -> str:
    from .config import get_opalabot_home

    return os.path.join(get_opalabot_home(), HOOKS_FILE_NAME)


def _parse_command(event: str, index: int, raw: Any) -> HookCommand:
    where = f"hooks.{event}[{index}]"
    if not isinstance(raw, dict):
        raise HookConfigError(f"{where}: each hook must be an object")
    kind = raw.get("type", "command")
    if kind != "command":
        raise HookConfigError(f"{where}: unsupported hook type {kind!r}; only 'command' is supported")
    command = raw.get("command")
    if not isinstance(command, str) or not command.strip():
        raise HookConfigError(f"{where}: 'command' must be a non-empty string")
    args = raw.get("args")
    if args is not None and (not isinstance(args, list) or not all(isinstance(a, str) for a in args)):
        raise HookConfigError(f"{where}: 'args' must be a list of strings")
    for name in UNSUPPORTED_FIELDS:
        if raw.get(name):
            raise HookConfigError(f"{where}: {name!r} is not supported; remove it")
    if raw.get("onFailure") not in (None, "continue"):
        raise HookConfigError(f"{where}: 'onFailure' only supports 'continue'")
    timeout = raw.get("timeout", HOOK_EVENTS[event].get("timeout", DEFAULT_HOOK_TIMEOUT))
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not (0 < timeout <= MAX_HOOK_TIMEOUT):
        raise HookConfigError(f"{where}: 'timeout' must be a number of seconds, more than 0 and at most {MAX_HOOK_TIMEOUT}")
    return HookCommand(command=command, timeout=timeout, args=args)


def parse_hooks_config(data: Any) -> dict[str, list[HookMatcher]]:
    """Validate a decoded ``hooks.json``; raise :class:`HookConfigError` with the place."""
    if not isinstance(data, dict):
        raise HookConfigError("the file must hold a JSON object")
    hooks = data.get("hooks", {})
    if not isinstance(hooks, dict):
        raise HookConfigError("'hooks' must be an object keyed by event name")
    parsed: dict[str, list[HookMatcher]] = {}
    for event, matchers in hooks.items():
        if event not in HOOK_EVENTS:
            known = ", ".join(sorted(HOOK_EVENTS))
            raise HookConfigError(f"unknown hook event {event!r}; known events: {known}")
        if not isinstance(matchers, list):
            raise HookConfigError(f"hooks.{event} must be a list")
        entries: list[HookMatcher] = []
        for index, entry in enumerate(matchers):
            where = f"hooks.{event}[{index}]"
            if not isinstance(entry, dict):
                raise HookConfigError(f"{where} must be an object")
            matcher = entry.get("matcher", "")
            if not isinstance(matcher, str):
                raise HookConfigError(f"{where}.matcher must be a string")
            if matcher.strip() not in ("", "*"):
                try:
                    re.compile(matcher)
                except re.error as exc:
                    raise HookConfigError(f"{where}.matcher is not a valid regular expression: {exc}") from exc
            commands = entry.get("hooks")
            if not isinstance(commands, list) or not commands:
                raise HookConfigError(f"{where}.hooks must be a non-empty list")
            entries.append(HookMatcher(
                matcher=matcher,
                hooks=[_parse_command(event, i, c) for i, c in enumerate(commands)],
            ))
        parsed[event] = entries
    return parsed


def load_hooks(path: str | None = None) -> dict[str, list[HookMatcher]]:
    """Read the configured hooks. No file means no hooks; a broken file is an error."""
    path = path or hooks_file_path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise HookConfigError(f"{path} cannot be read: {exc}") from exc
    try:
        return parse_hooks_config(data)
    except HookConfigError as exc:
        raise HookConfigError(f"{path} is invalid: {exc}") from exc


def active_hooks() -> dict[str, list[HookMatcher]]:
    """The user's hooks followed by those of the plugins in use (`agent_plugins.py`)."""
    from . import agent_plugins as plugins

    merged = {event: list(matchers) for event, matchers in load_hooks().items()}
    for plugin in plugins.active():
        for event, matchers in plugin.hooks.items():
            merged.setdefault(event, []).extend(matchers)
    return merged


def matching_commands(config: dict[str, list[HookMatcher]], event: str, subject: str) -> list[HookCommand]:
    commands: list[HookCommand] = []
    for entry in config.get(event, []):
        if not HOOK_EVENTS[event].get("matcher", True) or entry.matches(subject):
            commands.extend(entry.hooks)
    return commands


def _start(command: HookCommand, cwd: str, env: dict) -> subprocess.Popen:
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        # No console window flashes up from the desktop app.
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        # Its own group, so stopping it also stops what it started.
        kwargs["start_new_session"] = True
    variables: dict[str, str] = {}
    if command.plugin:
        from .agent_plugins import path_variables, resolve_paths

        variables = path_variables(command.plugin, command.plugin_root)
        os.makedirs(variables["CLAUDE_PLUGIN_DATA"], exist_ok=True)
        env = {**env, **variables}
    target: Any = command.command
    if command.args is None and sys.platform == "win32":
        # `sh` expands these itself, inside the quotes the hook wrote; `cmd` does not.
        target = resolve_paths(target, variables) if variables else target
    if command.args is not None:
        target = [command.command, *command.args]
        if variables:
            target = [resolve_paths(part, variables) for part in target]
        for placeholder in _PLACEHOLDERS:
            target = [part.replace(placeholder, cwd) for part in target]
        program = shutil.which(target[0], path=env.get("PATH"))
        if program is None and not os.path.dirname(target[0]):
            raise FileNotFoundError(f"no program named {target[0]!r} on PATH")
        target[0] = program or target[0]
    return subprocess.Popen(
        target, shell=command.args is None, cwd=cwd, env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        **utf8_text_kwargs(), **kwargs,
    )


async def _run_command(command: HookCommand, stdin_text: str, cwd: str, env: dict) -> tuple[int | None, str, str]:
    """Exit code (None: stopped at its timeout), standard output and standard error.

    Cancelling the caller stops the command: an interrupted turn must not wait
    for, or leave behind, a hook that hangs.
    """
    proc = _start(command, cwd, env)
    try:
        out, err = await asyncio.to_thread(proc.communicate, stdin_text, command.timeout)
    except subprocess.TimeoutExpired:
        await asyncio.to_thread(kill_process_tree, proc)
        await asyncio.to_thread(proc.wait)
        return None, "", ""
    except asyncio.CancelledError:
        kill_process_tree(proc)
        raise
    return proc.returncode, out or "", err or ""


def _read_json_output(event: str, output: str, result: HookResult) -> None:
    """Apply the JSON object a hook printed to its *result*; plain text stays as it is."""
    if not (output.startswith("{") and output.endswith("}")):
        return
    result.output = ""
    try:
        data = json.loads(output)
    except ValueError as exc:
        result.outcome, result.message = "error", f"printed invalid JSON: {exc}"
        return
    specific = data.get("hookSpecificOutput") or {}
    texts = {
        "reason": data.get("reason"), "stopReason": data.get("stopReason"),
        "systemMessage": data.get("systemMessage"),
        "additionalContext": specific.get("additionalContext") if isinstance(specific, dict) else specific,
    }
    wrong = next((name for name, value in texts.items() if value is not None and not isinstance(value, str)), None)
    if wrong is None and data.get("decision") not in (None, "block"):
        wrong = "decision"
    if wrong is None and not isinstance(data.get("continue", True), bool):
        wrong = "continue"
    if wrong is not None:
        result.outcome, result.message = "error", f"printed JSON with an invalid {wrong!r}"
        return
    result.output = (texts["additionalContext"] or "").strip()
    result.system_message = (texts["systemMessage"] or "").strip()
    result.stop = data.get("continue", True) is False
    result.stop_reason = (texts["stopReason"] or "").strip()
    if data.get("decision") == "block":
        result.outcome = "blocked"
        result.message = (texts["reason"] or "").strip() or "the hook blocked without giving a reason"


async def run_hooks(
    event: str,
    subject: str,
    payload: dict,
    *,
    cwd: str = "",
    config: dict[str, list[HookMatcher]] | None = None,
) -> list[HookResult]:
    """Run every command configured for *event* whose matcher accepts *subject*.

    Commands run one after the other, in configuration order, off the event
    loop. Raises :class:`HookConfigError` when ``hooks.json`` is broken: running
    some of the user's hooks and silently skipping the rest would be worse.
    """
    if event not in HOOK_EVENTS:
        raise ValueError(f"Unknown hook event: {event}")
    config = active_hooks() if config is None else config
    commands = matching_commands(config, event, subject)
    if not commands:
        return []

    workdir = cwd if cwd and os.path.isdir(cwd) else os.getcwd()
    stdin_text = json.dumps({"hook_event_name": event, **payload}, ensure_ascii=False, default=str)
    env = dict(os.environ)
    env["OPALABOTCLI_HOOK_EVENT"] = event
    env["OPALABOTCLI_PROJECT_DIR"] = workdir
    env["CLAUDE_PROJECT_DIR"] = workdir
    spec = HOOK_EVENTS[event]

    results: list[HookResult] = []
    for command in commands:
        try:
            code, out, err = await _run_command(command, stdin_text, workdir, env)
        except OSError as exc:
            results.append(HookResult(event, command.label(), "error", None, "", f"could not start: {exc}"))
            continue
        err = err.strip()
        if code is None:
            results.append(HookResult(
                event, command.label(), "timeout", None, "",
                f"did not finish within {command.timeout:g} s and was stopped",
            ))
            continue
        if code == 0:
            output = out.strip()
            if len(output) > MAX_HOOK_OUTPUT_CHARS:
                results.append(HookResult(
                    event, command.label(), "error", code, "",
                    f"printed {len(output)} characters; output over {MAX_HOOK_OUTPUT_CHARS} is not used",
                ))
                continue
            result = HookResult(event, command.label(), "ok", code, output, "")
            if spec.get("json"):
                _read_json_output(event, output, result)
            results.append(result)
            if result.outcome == "blocked" or result.stop:
                break
            continue
        missing = (event == "Stop" or command.plugin) and not out.strip() and _MISSING_SCRIPT.search(err)
        if code == BLOCKING_EXIT_CODE and spec["blockable"] and not missing:
            results.append(HookResult(
                event, command.label(), "blocked", code, "",
                err or "the hook exited with code 2 without giving a reason",
            ))
            # Nothing after a block runs: the event is not going to happen.
            break
        results.append(HookResult(
            event, command.label(), "error", code, "",
            err or f"exited with code {code}",
        ))
    return results


def describe_hooks(config: dict[str, list[HookMatcher]]) -> list[str]:
    """One line per configured command, for ``/hooks``."""
    lines: list[str] = []
    for event in sorted(config):
        for entry in config[event]:
            matcher = entry.matcher.strip() or "*"
            for command in entry.hooks:
                lines.append(f"{event} [{matcher}] {command.label()} (timeout {command.timeout:g} s)")
    return lines
