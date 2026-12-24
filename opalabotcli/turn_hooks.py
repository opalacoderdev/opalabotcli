"""The hooks of a conversation: `UserPromptSubmit`, `Stop` and `SessionEnd`.

`opalabotcli/hooks.py` reads ``hooks.json`` and runs commands; this module says
what each of these events sends and what its result means. The first two run in
the turn engine (`agent_stdin._handle_run`), so every front-end has them; the
last one runs in the terminal, which is where a session has an end.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .hooks import HookConfigError, HookResult, run_hooks

#: How many times `Stop` hooks may send one turn back to work.
MAX_STOP_CONTINUATIONS = 8

#: The project's mode under Claude Code's names. ``edit`` asks before acting,
#: which is what Claude Code calls ``default``.
_PERMISSION_MODES = {"auto": "auto", "edit": "default", "plan": "plan"}

Report = Callable[[str], None]


@dataclass
class HookVerdict:
    """What the hooks of one event asked for."""

    #: Why the event was blocked ('' when it was not).
    blocked: str = ""
    #: Text for the model, each already labelled with its command.
    context: list[str] = field(default_factory=list)


def _payload(project: Any, **fields: Any) -> dict:
    path = getattr(project, "project_path", "") or ""
    chat_id = getattr(project, "current_chat_id", "") or ""
    return {
        "session_id": chat_id,
        "cwd": path,
        "permission_mode": _PERMISSION_MODES.get(str(getattr(project, "mode", "") or ""), "default"),
        "project": getattr(project, "name", "") or "",
        "project_path": path,
        "chat_id": chat_id,
        **fields,
    }


def _report(results: list[HookResult], report: Report) -> None:
    from .i18n import _

    for result in results:
        if result.outcome in ("error", "timeout"):
            report(_("cli_hook_failed", event=result.event, command=result.command, message=result.message))
        if result.system_message:
            report(result.system_message)


def _verdict(results: list[HookResult]) -> HookVerdict:
    verdict = HookVerdict()
    for result in results:
        if result.outcome == "blocked":
            verdict.blocked = f"{result.message} ({result.event} hook: {result.command})"
        if result.output:
            verdict.context.append(
                f"Additional context from a {result.event} hook ({result.command}):\n{result.output}"
            )
    return verdict


async def run_prompt_hooks(project: Any, prompt: str, report: Report, *, resumed: bool = False) -> HookVerdict:
    """`UserPromptSubmit`, before the prompt is stored or reaches the model.

    A broken ``hooks.json`` raises `HookConfigError`: one of the hooks it holds
    may exist to refuse this very prompt.
    """
    results = await run_hooks(
        "UserPromptSubmit", "", _payload(project, prompt=prompt, resumed=resumed),
        cwd=getattr(project, "project_path", "") or "",
    )
    _report(results, report)
    stopped = next((r for r in results if r.stop), None)
    verdict = _verdict(results)
    if stopped is not None and not verdict.blocked:
        reason = stopped.stop_reason or "the hook stopped the turn"
        verdict.blocked = f"{reason} ({stopped.event} hook: {stopped.command})"
    return verdict


async def run_stop_hooks(project: Any, answer: str, report: Report, *, active: bool) -> str:
    """`Stop`, once the answer is complete. What the model must go on with ('' to end)."""
    try:
        results = await run_hooks(
            "Stop", "", _payload(project, stop_hook_active=active, last_assistant_message=answer),
            cwd=getattr(project, "project_path", "") or "",
        )
    except HookConfigError as exc:
        # The answer exists: losing it to a broken file would help nobody.
        report(str(exc))
        return ""
    _report(results, report)
    stopped = next((r for r in results if r.stop), None)
    if stopped is not None:
        if stopped.stop_reason:
            report(stopped.stop_reason)
        return ""
    verdict = _verdict(results)
    return "\n\n".join(part for part in (verdict.blocked, *verdict.context) if part)


async def run_session_end(project: Any, reason: str, report: Report) -> None:
    """`SessionEnd` for the chat *project* has open; nothing when it has none."""
    if not (getattr(project, "current_chat_id", "") or ""):
        return
    try:
        results = await run_hooks(
            "SessionEnd", reason, _payload(project, reason=reason),
            cwd=getattr(project, "project_path", "") or "",
        )
    except HookConfigError as exc:
        report(str(exc))
        return
    _report(results, report)
