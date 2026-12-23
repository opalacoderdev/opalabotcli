"""Tools for the OpalaBot Autonomous Agent (MemGPT pattern + HITL)."""
import hashlib
import io
import os
import json
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path
from typing import Literal

import contextlib
import functools
import asyncio
import concurrent.futures
import contextvars
from agenticblocks.core.function_block import as_tool
from pydantic import BaseModel, Field

from . import terminal as T
from .text_files import TextFileError, editor_text, read_by_editor, write_through_editor

# ─── Shared progress state ───────────────────────────────────────────────────
# The orchestrator reads these to render a live progress panel.

TURN_ACHIEVEMENTS = ""



class _AgentProgress:
    def __init__(self):
        self.heartbeat: int = 0
        self.max_heartbeats: int = 50
        self.tasks_done: int = 0
        self.tasks_total: int = 0
        self.last_tool: str = "—"
        self.last_args: str = ""
        self.start_time: float = time.monotonic()
        self.live_context = None
        # Error / failure tracking
        self.task_failures: int = 0          # reviewer said task NOT DONE
        self.worker_errors: int = 0          # worker returned [ERROR ...]
        self.lint_errors: int = 0            # lint check failures from write/edit
        self.plan_retries: int = 0           # oracle reflection retries
        self.recent_events: list[str] = []   # last N notable events (errors, retries)

    def _push_event(self, msg: str) -> None:
        self.recent_events.append(msg)
        if len(self.recent_events) > 6:
            self.recent_events.pop(0)

    def record_lint_error(self, path: str) -> None:
        self.lint_errors += 1
        short = os.path.basename(path)
        self._push_event(f"[red]✗ lint[/red] {short}")

    def record_worker_error(self, task_id: str, snippet: str = "") -> None:
        self.worker_errors += 1
        snip = snippet[:60].replace("\n", " ") if snippet else ""
        self._push_event(f"[red]✗ worker[/red] {task_id}" + (f": {snip}" if snip else ""))

    def record_task_failure(self, task_id: str, reason: str = "") -> None:
        self.task_failures += 1
        snip = reason[:60].replace("\n", " ") if reason else ""
        self._push_event(f"[yellow]⚠ review[/yellow] {task_id}" + (f": {snip}" if snip else ""))

    def record_plan_retry(self, attempt: int) -> None:
        self.plan_retries += 1
        self._push_event(f"[yellow]⚠ plan retry[/yellow] #{attempt}")

    def update(self, tool_name: str, args_preview: str = "") -> None:
        self.heartbeat += 1
        self.last_tool = tool_name
        self.last_args = args_preview[:80] if args_preview else ""



    def elapsed(self) -> str:
        secs = int(time.monotonic() - self.start_time)
        m, s = divmod(secs, 60)
        return f"{m}m{s:02d}s"


AGENT_PROGRESS = _AgentProgress()
_RECENT_FILE_ATTACHMENTS: dict[str, dict] = {}


def set_recent_file_attachments(attachments_by_alias: dict[str, dict]) -> None:
    """Register chat attachments that tools may reference by synthetic alias."""
    _RECENT_FILE_ATTACHMENTS.clear()
    _RECENT_FILE_ATTACHMENTS.update(attachments_by_alias or {})


def add_recent_file_attachments(attachments_by_alias: dict[str, dict]) -> None:
    """Register more attachments without dropping the ones already registered.

    A turn can gain attachments after it started: a message sent while the agent
    is working is delivered mid-turn and brings its own files. Replacing the map
    would unregister the aliases the model was already told about, so those calls
    would start failing halfway through the turn.
    """
    _RECENT_FILE_ATTACHMENTS.update(attachments_by_alias or {})


def recent_file_attachment_count() -> int:
    """Number of aliases registered for the current turn."""
    return len(_RECENT_FILE_ATTACHMENTS)


def set_recent_image_attachments(attachments_by_alias: dict[str, dict]) -> None:
    """Backward-compatible wrapper for callers that only register images."""
    set_recent_file_attachments(attachments_by_alias)

# Set once at session start via set_project_path(); all tools use this as their workspace.
_PROJECT_PATH: str = ""
_PROJECT_SESSION = None
_PROJECT_STORE = None

# Who is calling the tools right now (PROJECT_DESIGN 2.23, 2.30): the main
# agent, a helper (set by run_skill around a helper agent's execution) or a
# subagent (set by run_agent). A helper has no run_skill tool, so recovery advice
# must not tell it to delegate; it does not change project files, so the write
# tools confine it to the scratch area; and it sees images through its own model,
# not the main agent's. A subagent holds read tools only.
#
# A context variable, not a module global: subagents run concurrently, and a
# global flag cleared by the first one to finish would lift the write
# confinement of the others while they still run. asyncio tasks and
# `asyncio.to_thread` each carry a copy of the context, so every agent sees its
# own value.
CALLER_MAIN = "main"
CALLER_HELPER = "helper"
CALLER_SUBAGENT = "subagent"
CALLER_TEAM_MEMBER = "team_member"
_CALLER: contextvars.ContextVar[tuple[str, str]] = contextvars.ContextVar(
    "opalabot_tool_caller", default=(CALLER_MAIN, "")
)
#: The workspace a team member may write in (PROJECT_DESIGN 2.35); "" outside a team.
_TEAM_WORKSPACE: contextvars.ContextVar[str] = contextvars.ContextVar("opalabot_team_workspace", default="")

# What the main agent holds this turn: the names of its tools and whether the
# mode is plan. Kept next to _CALLER because both exist for the same reason --
# recovery advice must name a route the caller can actually take
# (PROJECT_DESIGN 2.6). Two things withhold tools: plan mode (the execution
# tools) and the model's tool groups (`prompt_features`), which by default leave
# out the file tools. Advice used to look at the mode alone, so a model without
# the "write" group was told to "use 'write_file'". None means no orchestrator
# recorded its tools in this process (a direct tool call, a test), read as
# holding every tool, which is what the advice assumed before.
_ORCHESTRATOR_TOOLS: frozenset[str] | None = None
_ORCHESTRATOR_PLANNING: bool = False

#: Where a helper may write: notes, plans and intermediate files it needs for
#: its job. Everything else in the project is the main agent's to change.
HELPER_SCRATCH_DIR = ".opalabotcli"


def set_worker_context(active: bool, model: str = "") -> None:
    """Mark the window in which a helper agent runs, and the model it runs on."""
    _CALLER.set((CALLER_HELPER, str(model or "")) if active else (CALLER_MAIN, ""))


@contextlib.contextmanager
def subagent_context(model: str = ""):
    """The window in which a read-only subagent runs on *model*.

    Restored by token rather than by setting "main" back: a subagent that runs
    alone runs in the main agent's own context, and one that runs in a group or
    in the background runs in a copy, so the previous value is what has to come
    back either way.
    """
    token = _CALLER.set((CALLER_SUBAGENT, str(model or "")))
    try:
        yield
    finally:
        _CALLER.reset(token)


@contextlib.contextmanager
def team_member_context(model: str = "", workspace: str = ""):
    """The window in which a team member runs on *model*, writing only in *workspace*.

    Restored by token, for the reason `subagent_context` gives: members of one
    dispatch run concurrently, each in its own copy of the context.
    """
    caller = _CALLER.set((CALLER_TEAM_MEMBER, str(model or "")))
    space = _TEAM_WORKSPACE.set(os.path.realpath(workspace) if workspace else "")
    try:
        yield
    finally:
        _TEAM_WORKSPACE.reset(space)
        _CALLER.reset(caller)


def in_team_member_context() -> bool:
    return _CALLER.get()[0] == CALLER_TEAM_MEMBER


def in_helper_context() -> bool:
    return _CALLER.get()[0] == CALLER_HELPER


def in_subagent_context() -> bool:
    return _CALLER.get()[0] == CALLER_SUBAGENT


def _caller_model() -> str:
    """The model of the helper or subagent calling, or "" for the main agent."""
    return _CALLER.get()[1]


def _edit_assist_active() -> bool:
    """Whether the calling agent's model has assisted editing on (catalog `edit_assist`).

    A helper or subagent answers for its own model, the main agent for the
    session's. Assisted editing is an opt-in for models that copy text poorly:
    numbered reads, a read required before edit_file, and an edit_file that
    accepts a passage differing only in escapes or indentation (PROJECT_DESIGN
    2.7). Any failure to resolve the model leaves it off, which is the
    behaviour every model had before the option existed.
    """
    try:
        from .config import model_edit_assist, resolve_agent_model
        model = _caller_model() or resolve_agent_model("memgpt", purpose="assisted editing")
        return bool(model) and model_edit_assist(model)
    except Exception:
        return False


_LINE_NUMBER_NOTE = (
    "[Each line below is its line number, a tab, then the text. The number and the tab "
    "are not part of the file: leave them out of edit_file's old_string and new_string.]\n"
)


def _number_lines(text: str, first: int = 1) -> str:
    """*text* as an assisted model reads it: `N<TAB>line`, after a note saying so."""
    if not text:
        return text
    trailing = text.endswith("\n")
    lines = (text[:-1] if trailing else text).split("\n")
    width = len(str(first + len(lines) - 1))
    body = "\n".join(f"{n:>{width}}\t{line}" for n, line in enumerate(lines, start=first))
    return _LINE_NUMBER_NOTE + body + ("\n" if trailing else "")


def set_orchestrator_tools(names, *, planning: bool) -> None:
    """Record the tools the main agent was given for this turn, and whether it is planning."""
    global _ORCHESTRATOR_TOOLS, _ORCHESTRATOR_PLANNING
    _ORCHESTRATOR_TOOLS = None if names is None else frozenset(str(name) for name in names)
    _ORCHESTRATOR_PLANNING = bool(planning)


def orchestrator_holds(name: str) -> bool:
    """Whether the main agent holds the tool *name* this turn."""
    return _ORCHESTRATOR_TOOLS is None or name in _ORCHESTRATOR_TOOLS


def orchestrator_planning() -> bool:
    return _ORCHESTRATOR_PLANNING


def caller_has_terminal() -> bool:
    """True when whoever is running right now can execute commands itself.

    A helper always can; the main agent can when it holds run_command, which
    plan mode and a model without the "commands" group both withhold.
    """
    if in_subagent_context() or in_team_member_context():
        return False
    if in_helper_context():
        return True
    return not _ORCHESTRATOR_PLANNING and orchestrator_holds("run_command")


def _main_agent_without_commands() -> str:
    """Why the main agent cannot run a command now, as advice can put it."""
    if _ORCHESTRATOR_PLANNING:
        return "Commands are unavailable in plan mode"
    return (
        "You have no tool that runs commands (the \"Run commands\" feature is off for this "
        "model)"
    )


def _refuse_checkpoint_store_write(resolved: str) -> None:
    """Fail fast when an agent tool targets the shadow checkpoint repository.

    The turn checkpoints in ``<project>/.opalabotcli/.shadowgit`` are the user's
    record of what agents changed; only the user commits, restores or removes
    them (PROJECT_DESIGN 2.6). This holds for every caller, including helpers,
    whose scratch area is the ``.opalabotcli`` folder that contains the repository.
    """
    store = os.path.realpath(os.path.join(get_project_path(), HELPER_SCRATCH_DIR, ".shadowgit"))
    target = os.path.realpath(resolved)
    try:
        inside = os.path.commonpath([store, target]) == store
    except ValueError:
        inside = False
    if inside:
        raise ValueError(
            f"Error: '{_preview(resolved)}' is inside the checkpoint repository "
            f"('{HELPER_SCRATCH_DIR}/.shadowgit'). Agents never change the checkpoints: "
            "they are the user's record of agent changes, reviewed and restored from the Review panel."
        )


def _refuse_helper_project_write(resolved: str) -> None:
    """Fail fast when a helper tries to change a project file.

    A helper returns data; the main agent makes the changes and sees each of
    their results (PROJECT_DESIGN 2.23). Its own notes go under the scratch area.
    A team member writes only in its team's workspace (PROJECT_DESIGN 2.35).
    """
    if in_team_member_context():
        workspace = _TEAM_WORKSPACE.get()
        target = os.path.realpath(resolved)
        try:
            inside = bool(workspace) and os.path.commonpath([workspace, target]) == workspace
        except ValueError:
            inside = False
        if inside:
            return
        raise ValueError(
            f"Error: team members change only the team's workspace, and '{_preview(resolved)}' is "
            f"outside it ('{workspace or 'none'}'). Draft in the workspace copy; if a project file "
            "needs this change, describe it in your contribution: the main agent applies the "
            "team's result."
        )
    if not in_helper_context():
        return
    scratch = os.path.realpath(os.path.join(get_project_path(), HELPER_SCRATCH_DIR))
    target = os.path.realpath(resolved)
    try:
        inside = os.path.commonpath([scratch, target]) == scratch
    except ValueError:
        inside = False
    if inside:
        return
    raise ValueError(
        f"Error: helpers do not change project files, and '{_preview(resolved)}' is outside "
        f"the scratch area. Put notes and intermediate files under '{HELPER_SCRATCH_DIR}/' "
        "inside the project. If the task needs this file changed, say so in your report "
        "and give the exact change (path, passage, new text): the main agent applies it."
    )

def set_project_context(session, store=None) -> None:
    global _PROJECT_PATH, _PROJECT_SESSION, _PROJECT_STORE
    _PROJECT_SESSION = session
    _PROJECT_STORE = store
    if session:
        _PROJECT_PATH = os.path.abspath(session.project_path) if getattr(session, "project_path", "") else os.getcwd()
        # Snapshot the mode at context-set time so create_plan() can reference it
        # in audit messages even after the mode has already changed.
        session._initial_mode = getattr(session, "mode", "auto")

        # Ensure .opalabotcli/ is ignored by the user's own git so internal
        # files (editor state, skill requests) never appear in their git status.
        try:
            proj_gitignore = os.path.join(_PROJECT_PATH, ".gitignore")
            entry = ".opalabotcli/"
            existing = ""
            if os.path.isfile(proj_gitignore):
                with open(proj_gitignore, "r", encoding="utf-8") as _f:
                    existing = _f.read()
            if entry not in existing:
                with open(proj_gitignore, "a", encoding="utf-8") as _f:
                    if existing and not existing.endswith("\n"):
                        _f.write("\n")
                    _f.write(f"{entry}\n")
                # Untrack any .opalabotcli/ files already committed to the user's git index.
                subprocess.run(
                    ["git", "rm", "--cached", "-r", "--ignore-unmatch", ".opalabotcli/"],
                    cwd=_PROJECT_PATH, capture_output=True
                )
        except Exception:
            pass

        # Load project-specific .env file if it exists
        env_path = os.path.join(_PROJECT_PATH, ".env")
        if os.path.isfile(env_path):
            from dotenv import load_dotenv
            try:
                load_dotenv(dotenv_path=env_path, override=True)
            except Exception:
                pass
                
        # Also explicitly propagate api_key and api_base from session if present
        model_name = getattr(session, "model", None)
        alt_model_name = getattr(session, "worker_model", None)
        
        from .api_keys import get_env_var_for_model
        orch_env_var = get_env_var_for_model(model_name) if model_name else None
        worker_env_var = get_env_var_for_model(alt_model_name) if alt_model_name else None

        def env_file_has_var(var_name):
            if os.path.isfile(env_path):
                try:
                    with open(env_path, "r", encoding="utf-8") as f:
                        for line in f:
                            if line.strip().startswith(f"{var_name}="):
                                return True
                except Exception:
                    pass
            return False

        # 1. Orchestrator credentials
        if getattr(session, "api_key", None):
            os.environ["OPENAI_API_KEY"] = session.api_key
            if orch_env_var:
                os.environ[orch_env_var] = session.api_key
        else:
            if not env_file_has_var("OPENAI_API_KEY"):
                os.environ.pop("OPENAI_API_KEY", None)
            if orch_env_var and not env_file_has_var(orch_env_var):
                if not (orch_env_var == worker_env_var and getattr(session, "worker_api_key", None)):
                    os.environ.pop(orch_env_var, None)

        if getattr(session, "api_base", None):
            os.environ["OPENAI_API_BASE"] = session.api_base
        else:
            if not env_file_has_var("OPENAI_API_BASE"):
                os.environ.pop("OPENAI_API_BASE", None)

        # 2. Worker credentials
        if getattr(session, "worker_api_key", None):
            os.environ["WORKER_API_KEY"] = session.worker_api_key
            if worker_env_var:
                os.environ[worker_env_var] = session.worker_api_key
        else:
            if not env_file_has_var("WORKER_API_KEY"):
                os.environ.pop("WORKER_API_KEY", None)
            if worker_env_var:
                if not (worker_env_var == orch_env_var and getattr(session, "api_key", None)) and not env_file_has_var(worker_env_var):
                    os.environ.pop(worker_env_var, None)

        if getattr(session, "worker_api_base", None):
            os.environ["WORKER_API_BASE"] = session.worker_api_base
        else:
            if not env_file_has_var("WORKER_API_BASE"):
                os.environ.pop("WORKER_API_BASE", None)

        # Dynamically inject/register the configured context window (num_ctx) in LiteLLM's model mapping
        # so it doesn't fail with a BadRequestError (request exceeds available context window).
        try:
            import litellm
            from .config import resolve_effective_num_ctx, session_main_model
            model_name = session_main_model(session) or None
            num_ctx = resolve_effective_num_ctx("memgpt", model_name, getattr(session, "api_base", None))
            if model_name and num_ctx:
                # Direct registration for model in litellm's dynamic model database
                if model_name not in litellm.model_prices_and_context_window:
                    litellm.model_prices_and_context_window[model_name] = {
                        "max_tokens": num_ctx,
                        "max_input_tokens": num_ctx,
                        "max_output_tokens": num_ctx,
                        "context_window": num_ctx,
                    }
                else:
                    litellm.model_prices_and_context_window[model_name]["context_window"] = num_ctx
                    litellm.model_prices_and_context_window[model_name]["max_tokens"] = num_ctx
                    litellm.model_prices_and_context_window[model_name]["max_input_tokens"] = num_ctx
        except Exception:
            pass
    else:
        _PROJECT_PATH = os.getcwd()


#: The project of a call made outside any agent turn (an external agent's,
#: opalabotcli/external_agent_tools.py). A context variable rather than
#: `_PROJECT_PATH`, which belongs to the turn that may be running at the same
#: time; unset -- always, for the built-in agent -- it changes nothing.
_CALL_PROJECT_PATH: contextvars.ContextVar = contextvars.ContextVar("opalabot_call_project_path", default=None)


@contextlib.contextmanager
def project_path_for_call(path: str):
    """Make *path* the project of the tools called inside this block."""
    token = _CALL_PROJECT_PATH.set(os.path.abspath(path))
    try:
        yield
    finally:
        _CALL_PROJECT_PATH.reset(token)


def get_project_path() -> str:
    return _CALL_PROJECT_PATH.get() or _PROJECT_PATH or os.getcwd()


def _collect_python_files(root: str, base_dir: str | None = None) -> list[str]:
    """Collect Python files below root while skipping OpalaBot internals."""
    base = os.path.abspath(base_dir or root)
    start = os.path.abspath(root)
    skipped_dirs = {"opalabotcli", "tests", "skills", "debug", "__pycache__", ".git", ".venv"}
    files: list[str] = []
    for dirpath, dirnames, filenames in os.walk(start):
        dirnames[:] = [d for d in dirnames if d not in skipped_dirs]
        rel_dir = os.path.relpath(dirpath, base)
        if rel_dir != "." and any(part in skipped_dirs for part in rel_dir.split(os.sep)):
            continue
        for filename in filenames:
            if filename.endswith(".py"):
                files.append(os.path.join(dirpath, filename))
    return files


def _resolve_path(path: str) -> str:
    """Make path absolute, rooted at the project directory if relative."""
    if os.path.isabs(path):
        return path
    return os.path.join(get_project_path(), path)


_SAME_NAME_SKIP_DIRS = {"node_modules", "__pycache__", "venv", "dist", "build"}


def _same_name_candidates(missing: str, limit: int = 5, max_entries: int = 20000) -> list[str]:
    """Project-relative paths of files named like *missing*, for a not-found diagnostic.

    Models routinely guess a path from a filename they saw ("aula03_slides.tex" at
    the project root when it lives in AULA_03/). Naming where the file does exist
    turns the failure into a route; the caller still picks the path itself.
    Bounded by *max_entries* so a huge tree cannot stall the error path.
    """
    name = os.path.basename(missing.rstrip("/\\"))
    root = get_project_path()
    if not name or not os.path.isdir(root):
        return []
    found: list[str] = []
    seen = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in _SAME_NAME_SKIP_DIRS)
        seen += len(filenames) + len(dirnames)
        if name in filenames:
            found.append(os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, "/"))
            if len(found) >= limit:
                break
        if seen >= max_entries:
            break
    return found


def _preview(value: object, max_len: int = 60) -> str:
    """Return a short, single-line preview of any argument value."""
    s = str(value).replace("\n", " ")
    return s[:max_len] + "…" if len(s) > max_len else s

_TEXT_FILE_ENCODINGS = ("utf-8-sig", "utf-8", "cp1252", "latin-1")


def _read_text_file(path: str) -> str:
    """Read text files with common encoding fallbacks used by LaTeX tools."""
    with open(path, "rb") as f:
        data = f.read()

    if not data:
        return ""

    encodings = list(_TEXT_FILE_ENCODINGS)
    if data.startswith(b"\xff\xfe"):
        encodings.insert(0, "utf-16-le")
    elif data.startswith(b"\xfe\xff"):
        encodings.insert(0, "utf-16-be")

    tried = set()
    for encoding in encodings:
        if encoding in tried:
            continue
        tried.add(encoding)
        try:
            text = data.decode(encoding)
            return text.replace("\r\n", "\n").replace("\r", "\n")
        except UnicodeDecodeError:
            continue

    text = data.decode("utf-8", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _current_text(path: str) -> str:
    """The text of *path* as the user sees it: the editor's, or the file's on disk."""
    text = editor_text(path)
    if text is None:
        return _read_text_file(path)
    return text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


def _current_lines(path: str) -> list[str]:
    """The lines of *path* with their own line breaks, for the line-position tools."""
    text = editor_text(path)
    if text is not None:
        return io.StringIO(text, newline="").readlines()
    with open(path, "r", encoding="utf-8", newline="") as f:
        return f.readlines()


def _store_text(path: str, text: str) -> None:
    """Write *text* to *path* as it is, through the editor when one holds the file."""
    if write_through_editor(path, text):
        return
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def _decode_escape_sequences(s: str) -> str:
    """Turn literal \\n \\t \\r \\\\ sequences into the characters they name.

    Used only by `_load_tool_json`, and only after the argument already failed
    to parse as JSON. It must never run over text a tool writes as given: a
    single line of LaTeX or code is full of these sequences (`\\textbf`,
    `\\renewcommand`, `\\newline`, `"a\\nb"`), and the file tools used to run it
    over every single-line edit. In the saved tool calls of a real installation
    it fired 26 times, every one of them on valid LaTeX (`\\textit` became a tab
    and "extit"), and never on the double-escaped content it was written for.
    """
    if "\n" in s:
        return s
    if r"\n" not in s and r"\t" not in s and r"\r" not in s:
        return s
    return (
        s
        .replace(r"\n", "\n")
        .replace(r"\t", "\t")
        .replace(r"\r", "\r")
        .replace(r"\\", "\\")
    )

# Characters that let a "safe" first word run or write something else: redirection
# and pipes, statement separators (cmd `&`, PowerShell and sh `;`, a new line),
# and the subexpressions and escapes through which `echo $(Remove-Item x)` runs
# code in PowerShell and sh. A command holding any of them asks for approval.
_SHELL_COMPOSITION_CHARS = frozenset(">|<;&$`(){}\n\r")


def _is_read_only_shell_command(command: str) -> bool:
    """Whether ``run_command`` may skip the approval question in edit mode."""
    parts = (command or "").strip().split()
    if not parts or parts[0] not in SAFE_SHELL_COMMANDS:
        return False
    return not any(ch in _SHELL_COMPOSITION_CHARS for ch in command)


SAFE_SHELL_COMMANDS = {
    # Linux/macOS
    "ls", "pwd", "cat", "grep", "find", "whoami", "head", "tail", "less", "more", "tree", "cd", "echo",
    # Windows (CMD / PowerShell)
    "dir", "type", "findstr", "Get-ChildItem", "Get-Location", "Get-Content", "Select-String", "tasklist"
}

_DENIED_TOOLS = set()

class UserCancelException(BaseException):
    """Raised to immediately abort the agent turn when a user denies permission."""
    pass


def _allowed_for_session(name: str) -> bool:
    """Whether the user answered "always" for ``name`` earlier in this session."""
    if _PROJECT_SESSION and hasattr(_PROJECT_SESSION, "results"):
        return name in _PROJECT_SESSION.results.get("allowed_tools", [])
    return False


async def _ask_tool_permission(name: str, question: str) -> str | None:
    """Ask the user whether ``name`` may run; ``None`` means it may.

    Every front-end answers the same way (agent_stdin.request_user_input): the
    GUI over HTTP, the stdin protocol with an `input_response` command, the CLI
    with a terminal prompt. Anything but a yes is a refusal, returned as the
    "Execution blocked" message the model receives instead of the tool's result.
    """
    from opalabotcli.agent_stdin import request_user_input
    try:
        raw = await request_user_input(
            question,
            options=["yes", "no", "always"],
            default="yes",
            input_type="confirm",
        )
        ans = str(raw).strip().lower()
    except asyncio.TimeoutError:
        # An unanswered permission request is not permission.
        ans = "no"

    if ans not in ("yes", "y", "s", "sim", "true", "1", "always", "a"):
        _DENIED_TOOLS.add(name)
        return f"Execution blocked: The user denied permission to use '{name}'. Choose a safe alternative or explain what is needed."

    if ans in ("always", "a"):
        if _PROJECT_SESSION and hasattr(_PROJECT_SESSION, "results"):
            if "allowed_tools" not in _PROJECT_SESSION.results:
                _PROJECT_SESSION.results["allowed_tools"] = []
            if name not in _PROJECT_SESSION.results["allowed_tools"]:
                _PROJECT_SESSION.results["allowed_tools"].append(name)
    return None


async def authorize_external_tool_call(name: str, question: str, *, always_ask: bool) -> str | None:
    """The permission gate for a tool that is not one of OpalaBot' own.

    Used by MCP connector tools (PROJECT_DESIGN 2.25). The chat's mode applies as
    for a native tool that is not safe -- ``plan`` blocks, ``edit`` asks, ``auto``
    runs -- except that ``always_ask`` makes ``auto`` ask too: a connector the user
    marked "always ask" acts outside this machine, where an action cannot be undone
    by a checkpoint. An "always" answer is remembered either way. Returns ``None``
    when the call may proceed, else the "Execution blocked" message.
    """
    return await _authorize_call(name, question, always_ask=always_ask)


async def confirm_tool_call(name: str, question: str, *, allow_in_plan: bool = False) -> str | None:
    """Ask the user before an OpalaBot tool declared ``always_ask`` acts.

    The tool calls this itself once its arguments are validated, so *question*
    can describe the exact change and an invalid call is refused without a
    dialog. ``plan`` blocks unless *allow_in_plan* (a memory write, which plan
    mode allows: it changes nothing the plan is about); ``edit`` and ``auto``
    both ask, and an "always" answer is remembered for the session. A call an
    external agent's gate has already approved (`external_call_approved`) is
    not asked twice. Returns ``None`` when the call may proceed, else the
    "Execution blocked" message.
    """
    if _EXTERNAL_CALL_APPROVED.get():
        return None
    return await _authorize_call(name, question, always_ask=True, allow_in_plan=allow_in_plan)


async def _authorize_call(
    name: str, question: str, *, always_ask: bool, allow_in_plan: bool = False,
) -> str | None:
    mode = getattr(_PROJECT_SESSION, "mode", "auto") if _PROJECT_SESSION else "auto"
    if mode == "plan" and not allow_in_plan:
        return "Execution blocked: In 'plan' mode, only reading, memory and communication tools are available."
    if mode == "auto" and not always_ask:
        return None
    if _allowed_for_session(name):
        return None
    if name in _DENIED_TOOLS:
        return f"Execution blocked: You already asked to use '{name}' and the user DENIED it. Do not try again."
    # A monitor's turn has nobody to ask (PROJECT_DESIGN 2.24).
    from .agent_stdin import unattended_refusal, unattended_turn
    if unattended_turn() is not None:
        return "Execution blocked: " + unattended_refusal(
            f"'{name}' needs the user's approval, which cannot be asked now"
        )
    return await _ask_tool_permission(name, question)


# Set for the length of a synchronous tool's call, in the worker thread running
# it: the event is set when the coroutine awaiting that thread is cancelled (the
# user interrupted the turn). A thread cannot be cancelled, so a tool that
# blocks for long — a shell command — polls it and ends its work itself.
_TOOL_STOP: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar(
    "opalabot_tool_stop", default=None
)


def tool_stop_event() -> threading.Event | None:
    """The stop request of the synchronous tool running in this thread, if any."""
    return _TOOL_STOP.get()


#: Whether each OpalaBot tool is safe (changes nothing outside what the window
#: shows), by name, as its `opalabot_tool` declared it. Read by the external
#: agents' gate (external_agent_tools.py), which asks the window before any
#: tool that is not.
TOOL_SAFETY: dict[str, bool] = {}

#: Set around a call of an agent outside OpalaBot once that call passed the
#: external gate (external_agent_tools.call). The chat's mode and remembered
#: answers belong to the built-in agent's turn and do not apply to such a call;
#: unset -- always, for the built-in agent -- it changes nothing.
_EXTERNAL_CALL_APPROVED: contextvars.ContextVar = contextvars.ContextVar("opalabot_external_call_approved", default=False)


@contextlib.contextmanager
def external_call_approved():
    token = _EXTERNAL_CALL_APPROVED.set(True)
    try:
        yield
    finally:
        _EXTERNAL_CALL_APPROVED.reset(token)


def opalabot_tool(name: str, description: str, is_safe: bool = False, always_ask: bool = False):
    """
    Decorator that wraps the agenticblocks tool.
    Enforces 'plan', 'edit', and 'auto' mode safety rules.

    ``always_ask`` declares a tool that asks the user even in ``auto`` mode, with
    a question naming the exact change. Such a tool is recorded as unsafe, and
    its gate is its own call to `confirm_tool_call` once its arguments are
    validated: the decorator does not ask a second, generic question first.
    """
    TOOL_SAFETY[name] = bool(is_safe) and not always_ask

    def decorator(func):
        is_async = asyncio.iscoroutinefunction(func)

        def _check_permission(*args, **kwargs):
            if _EXTERNAL_CALL_APPROVED.get() or always_ask:
                return True
            mode = getattr(_PROJECT_SESSION, "mode", "auto") if _PROJECT_SESSION else "auto"
            
            # Auto mode or safe tool -> always execute
            if mode == "auto" or is_safe:
                return True

            # Planning never grants execution authority, including permissions
            # remembered from an earlier edit-mode turn. Memory tools are safe
            # and intentionally remain available above.
            if mode == "plan":
                return "Execution blocked: In 'plan' mode, only reading, memory and communication tools are available."
                
            # Check if this tool was set to 'always allow'
            if _allowed_for_session(name):
                return True

            if name in _DENIED_TOOLS:
                return f"Execution blocked: You already asked to use '{name}' and the user DENIED it. Do not try again."

            # Now we are in 'edit' or 'plan' mode, and the tool is NOT safe.
            is_run_command_safe = False
            from .i18n import _ as _translate
            question = _translate("tool_permission_question", tool=name)
            
            if name == "run_command":
                cmd = kwargs.get("command") or (args[0] if args else "")
                if _is_read_only_shell_command(cmd):
                    is_run_command_safe = True
                else:
                    question = _translate("command_permission_question", command=cmd)
            
            if is_run_command_safe:
                return True
                
            if mode == "plan":
                return "Execution blocked: In 'plan' mode, you are not allowed to execute operations that modify the system."
                
            if mode == "edit":
                # A monitor's turn has nobody to ask (PROJECT_DESIGN 2.24).
                from .agent_stdin import unattended_refusal, unattended_turn
                if unattended_turn() is not None:
                    return "Execution blocked: " + unattended_refusal(
                        f"'{name}' needs the user's approval in 'edit' mode, which cannot be asked now"
                    )
                return question
                
            return True

        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs):
            res = _check_permission(*args, **kwargs)
            if isinstance(res, str):
                if res.startswith("Execution blocked"):
                    return res
                refusal = await _ask_tool_permission(name, res)
                if refusal is not None:
                    return refusal

            if is_async:
                return await func(*args, **kwargs)

            # This wrapper is a coroutine, so FunctionBlock awaits it instead of
            # offloading the tool to a thread itself. Called inline, a synchronous
            # tool blocked the event loop that also serves the window: a
            # three-minute run_command froze the whole backend, and an
            # interrupt was not even read until the command ended.
            stop = threading.Event()
            token = _TOOL_STOP.set(stop)  # copied into the worker's context
            try:
                return await asyncio.to_thread(func, *args, **kwargs)
            except asyncio.CancelledError:
                stop.set()
                raise
            finally:
                _TOOL_STOP.reset(token)
                
        return as_tool(name=name, description=description)(async_wrapper)
            
    return decorator

# ─── Tools ───────────────────────────────────────────────────────────────────
_BINARY_EXTS: set[str] = {
    ".xlsx", ".xls", ".ods", ".numbers",
    ".pdf", ".docx", ".pptx", ".odt", ".odp", ".doc", ".ppt", ".rtf",
    ".zip", ".rar", ".7z", ".gz", ".bz2", ".xz", ".tar", ".snap", ".whl", ".jar",
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".tiff", ".psd",
    ".mp3", ".mp4", ".wav", ".ogg", ".avi", ".mov", ".mkv", ".flac",
    ".exe", ".dll", ".so", ".dylib", ".bin", ".pyc", ".pyd", ".class",
    ".ttf", ".otf", ".woff", ".woff2", ".eot",
    ".db", ".sqlite", ".sqlite3", ".mdb",
}

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".tiff", ".psd"}

# Binary formats whose text OpalaBot can extract by path (attachments.py). These
# never reach the binary refusal below: read_file extracts them and then treats
# the result like any other text, staged read included.
_DOC_EXTS = {".pdf", ".docx", ".pptx", ".xlsx"}

# Spreadsheet formats with no reader at all -- .xlsx is handled above.
_SHEET_EXTS = {".xls", ".ods", ".numbers"}


def _binary_read_error(resolved: str) -> str | None:
    """Return a diagnostic when *resolved* is not text, else None.

    `_read_text_file` falls back to latin-1, which decodes *any* byte sequence
    without raising — so without this check a .xlsx or .pdf read by path returns
    mojibake that looks like content and lands in the context window. Failing
    with a route the caller can actually take is the contract (PROJECT_DESIGN
    2.6, no silent substitution).
    """
    ext = os.path.splitext(resolved)[1].lower()

    binary = ext in _BINARY_EXTS
    if not binary:
        try:
            with open(resolved, "rb") as f:
                head = f.read(8192)
        except OSError:
            return None
        # UTF-16/32 text is full of NUL bytes and _read_text_file handles it via
        # the BOM, so a BOM rules out the NUL sniff.
        if not head.startswith((b"\xff\xfe", b"\xfe\xff")) and b"\x00" in head:
            binary = True

    if not binary:
        return None

    preview = _preview(resolved)

    if ext in _IMAGE_EXTS:
        route = f"Use analyze_image('{preview}', prompt) to inspect it."
    else:
        if ext in _SHEET_EXTS:
            what = f"OpalaBot reads .xlsx but has no reader for {ext}."
            conversion = "an .xlsx or .csv export"
        else:
            what = "This is not a text file."
            conversion = "a conversion to text"

        # Naming a route the caller cannot take is a dead end that pushes models
        # into improvising (PROJECT_DESIGN 2.6). A helper and the main agent both
        # have run_command, except the main agent in plan mode, where commands and
        # helpers are both blocked -- leaving asking the user as its only move.
        if caller_has_terminal():
            how = (
                f"You have run_command: convert it yourself with {conversion} into a text file "
                "inside the project, then read that file."
            )
        elif in_subagent_context() or in_team_member_context():
            how = (
                "You cannot run commands, so it cannot be converted now: say in your report that "
                "the file could not be read and which conversion it needs."
            )
        else:
            how = (
                f"{_main_agent_without_commands()}, so it cannot be converted now: ask the "
                "user to attach the file to the chat or to provide the converted text instead of "
                "working around content you cannot read."
            )
        route = f"{what} {how} Do not retry read_file on this path."

    return f"Error: '{preview}' is a binary file ({ext or 'no extension'}), not text. {route}"


@opalabot_tool(
    name="read_file",
    is_safe=True,
    description=(
        "Read the contents of a file in the project workspace. Relative paths are resolved "
        "from the project directory. PDF, DOCX, PPTX and XLSX files are supported: their text "
        "is extracted automatically, so read them with this tool instead of asking the user to "
        "convert them by hand."
    ),
)
def read_file(path: str) -> str:
    attachment = _RECENT_FILE_ATTACHMENTS.get(path) or _RECENT_FILE_ATTACHMENTS.get(os.path.basename(path))
    if attachment:
        att_type = attachment.get("type", "")
        if att_type == "pdf_text":
            # Uploads made from this version cache the original on disk and carry
            # a path; history written before that still carries the base64 inline.
            raw_path = attachment.get("raw_path")
            raw_data = attachment.get("raw_data")
            if raw_path and os.path.exists(raw_path):
                try:
                    from opalabotcli.attachments import extract_document_text_from_path
                    return extract_document_text_from_path(raw_path)
                except Exception as e:
                    raise ValueError(f"Error extracting attached document '{attachment.get('name', path)}': {e}")
            if raw_data:
                try:
                    from opalabotcli.attachments import extract_document_text
                    return extract_document_text(
                        raw_data,
                        attachment.get("raw_mime") or attachment.get("mime", ""),
                        attachment.get("name", path),
                    )
                except Exception as e:
                    raise ValueError(f"Error extracting attached document '{attachment.get('name', path)}': {e}")
            # No original available (old chat whose cache entry is gone): the
            # extracted text is exactly what the model was shown for this turn.
            return attachment.get("data", "")
        if att_type == "image":
            raise ValueError(
                f"'{path}' is an image attachment. Use analyze_image('{path}', prompt) to inspect it."
            )

    try:
        resolved = _resolve_path(path)
    except Exception as e:
        raise ValueError(f"Error resolving path: {e}")

    AGENT_PROGRESS.update("read_file", f"path={_preview(resolved)}")

    try:
        if os.path.isdir(resolved):
            raise ValueError(f"Error: '{_preview(resolved)}' is a directory, not a file. Use get_project_overview() to view contents.")
        if not os.path.exists(resolved):
            # Same rule as the binary-file route below: name only tools the caller
            # holds (PROJECT_DESIGN 2.6), and only the route of the current mode: a
            # small model given a conditional "if you are in plan mode, use
            # create_plan" while in auto called run_skill("create_plan") -- a tool
            # that does not exist there. Without a terminal the caller is the main
            # agent in plan mode; a helper writes only to its scratch area.
            if in_helper_context():
                create = (
                    f"If you are trying to create it: helpers write only under '{HELPER_SCRATCH_DIR}/'; "
                    "for a project file, put its path and content in your report."
                )
            elif in_subagent_context():
                create = (
                    "If you are trying to create it: you are a read-only subagent; put its path "
                    "and content in your report."
                )
            elif in_team_member_context():
                create = (
                    "If you are trying to create it: a team member writes only inside the team's "
                    "workspace (and only with the draft tools); otherwise put its path and content "
                    "in your contribution."
                )
            elif _ORCHESTRATOR_PLANNING:
                create = (
                    "If you are trying to create it: nothing is written in plan mode; include the "
                    "file in the plan you propose with create_plan."
                )
            elif orchestrator_holds("write_file"):
                create = "If you are trying to create it, use 'write_file' instead."
            elif orchestrator_holds("run_command"):
                # Most models start with the command tools and no file tools
                # (prompt_profiles.DEFAULT_FEATURES): the shell is their route.
                create = (
                    "If you are trying to create it: you have no write_file, so create it with "
                    "run_command, then check the exit code and read the file back before saying "
                    "it exists."
                )
            else:
                create = (
                    "If you are trying to create it: you have no tool that creates files. Tell the "
                    "user that creating it needs the \"Write and edit files\" or \"Run commands\" "
                    "feature turned on for this model (Edit Models, Features)."
                )
            # search_code matches file *contents*, so it cannot find a file by
            # name; get_project_overview is the listing route.
            candidates = _same_name_candidates(resolved)
            if candidates:
                where = (
                    "A file with this name exists at: " + ", ".join(candidates)
                    + ". If that is the file you meant, read it by that path."
                )
            else:
                where = (
                    "No file with this name exists anywhere in the project. If you expected one, "
                    "list the project with get_project_overview instead of guessing the path."
                )
            raise ValueError(f"Error: file not found: {_preview(resolved)}. {where} {create}")
    except OSError as e:
        # Catch cases like [Errno 36] File name too long if path contains code
        raise ValueError(f"Error: invalid path argument ({e.strerror}). 'read_file' expects a file path, not file contents.")

    # A PDF/DOCX/PPTX/XLSX in the workspace is not text, but it does have text
    # inside it. Extract it here so the rest of read_file (the context budget
    # check) treats it exactly like any other document, instead of refusing a
    # file whose content OpalaBot can actually produce.
    extracted = None
    if os.path.splitext(resolved)[1].lower() in _DOC_EXTS:
        from .attachments import extract_document_text_from_path

        AGENT_PROGRESS.update("read_file", f"extracting {_preview(resolved)}")
        try:
            extracted = extract_document_text_from_path(resolved)
        except ImportError as e:
            raise ValueError(
                f"Error: '{_preview(resolved)}' needs a document extractor that is not "
                f"installed ({e}). Ask the user to install it, or to provide a text export."
            )
        except Exception as e:
            raise ValueError(
                f"Error extracting text from '{_preview(resolved)}': {e}. The file may be "
                "corrupt, password-protected, or empty. Do not retry read_file on this path."
            )
        if not extracted.strip():
            raise ValueError(
                f"Error: '{_preview(resolved)}' was read but contains no extractable text "
                "(a scanned/image-only PDF, or an empty document). Do not retry read_file on "
                "this path; use analyze_image on the page images, or ask the user for a text version."
            )

    if extracted is None:
        binary_error = _binary_read_error(resolved)
        if binary_error:
            raise ValueError(binary_error)
    else:
        budget_chars = free_context_chars()
        if budget_chars is not None and budget_chars > 0 and len(extracted) > budget_chars:
            how = "Use read_document(path, offset=0, limit=10000) and follow next_offset to read the extracted text without creating files."
            raise ValueError(
                f"Error: the text extracted from '{_preview(resolved)}' is {len(extracted):,} "
                f"characters and does not fit the remaining context budget "
                f"(~{budget_chars:,} characters). Do not retry read_file on this path, and do "
                f"not call read_content_pos on it — it is a binary container. {how}"
            )
        header = (
            f"[Text extracted from '{os.path.basename(resolved)}' "
            f"({os.path.splitext(resolved)[1].lower().lstrip('.')}). Layout and formatting are "
            "not preserved.]\n"
        )
        return header + extracted

    # A whole-file read is the fastest way to destroy a context window: the
    # result is appended to history, MemGPT cannot evict the current user turn
    # to make room, and the provider then truncates the request from the front —
    # silently dropping the very question being answered. Refuse the read with a
    # diagnostic instead of returning content that cannot fit (PROJECT_DESIGN
    # 2.6, no silent substitution): the model is told how to page through the
    # file rather than having its request quietly turned into a partial one.
    budget_chars = free_context_chars()
    try:
        size = os.path.getsize(resolved)
    except OSError:
        size = 0
    if budget_chars is not None and size > budget_chars:
        window = context_window_tokens()
        used = used_context_tokens()
        if budget_chars <= 0:
            raise ValueError(
                f"Error: the context window is exhausted ({used:,} of {window:,} tokens "
                f"already used), so '{_preview(resolved)}' cannot be read. Summarize what "
                "you already know and answer, or ask the user to start a new chat or raise "
                "num_ctx in the project settings."
            )
        # Structured data/log files should be routed to a specialized skill
        # rather than paged through manually.  The redirect is strongest here
        # because weak models obey error-message guidance more reliably than
        # system-prompt instructions.
        _DATA_EXTS = {".jsonl", ".csv", ".tsv", ".log"}
        ext = os.path.splitext(resolved)[1].lower()
        if ext in _DATA_EXTS:
            if in_subagent_context():
                routing_hint = (
                    "IMPORTANT: You are a read-only subagent: you cannot run scripts or delegate. "
                    "Sample the file with read_content_pos or search_code and report what you "
                    "found, saying that the rest was not read."
                )
            elif in_team_member_context():
                routing_hint = (
                    "IMPORTANT: You are a team member: you cannot run scripts or delegate. "
                    "Sample the file with read_content_pos or search_code and say in your "
                    "contribution what you found and that the rest was not read."
                )
            elif in_helper_context():
                # A helper has no run_skill tool, so telling it to "delegate via
                # run_skill" is a dead end.
                routing_hint = (
                    "IMPORTANT: You are a helper and do NOT have a run_skill tool. "
                    "Use the processing script or command listed in your skill instructions "
                    "(via run_command) to inspect or condense this file instead of reading it "
                    "directly. If your skill has no such script, report back that the file is "
                    "too large to process directly."
                )
            elif _ORCHESTRATOR_PLANNING:
                routing_hint = (
                    "IMPORTANT: In plan mode, helpers and scripts are unavailable. Sample the "
                    "file with read_content_pos or search_code, and put the processing step "
                    "in the plan you propose with create_plan."
                )
            else:
                # Only the routes this model's tool groups grant.
                routes = []
                if orchestrator_holds("run_skill"):
                    routes.append(
                        "Check your helpers list for a log/data processing helper and delegate "
                        "to it with run_skill."
                    )
                if orchestrator_holds("write_file") and orchestrator_holds("run_python_script"):
                    script = (
                        "write a small streaming Python script with write_file that prints a "
                        "short digest, and run it yourself with run_python_script."
                    )
                elif orchestrator_holds("run_command"):
                    script = (
                        "create a small streaming Python script with run_command that prints a "
                        "short digest, and run it with run_command."
                    )
                else:
                    script = ""
                if script and routes:
                    routes.append("If none is listed, " + script)
                elif script:
                    routes.append(script[0].upper() + script[1:])
                if not routes:
                    routes.append(
                        "Sample the file with read_content_pos or search_code, and say that the "
                        "rest was not read."
                    )
                routing_hint = "IMPORTANT: " + " ".join(routes)
            raise ValueError(
                f"Error: '{_preview(resolved)}' is a large data/log file "
                f"({size:,} bytes, ~{size // 4:,} tokens) and does not fit "
                f"the remaining context budget (~{budget_chars // 4:,} tokens "
                f"of the {window:,}-token window, {used:,} already used). "
                f"Do NOT retry read_file or read_content_pos on this path. "
                f"{routing_hint}"
            )
        raise ValueError(
            f"Error: '{_preview(resolved)}' is {size:,} bytes (~{size // 4:,} tokens) and does "
            f"not fit the remaining context budget (~{budget_chars // 4:,} tokens of the "
            f"{window:,}-token window, {used:,} already used). Do not retry read_file on this "
            f"path. Use search_code(pattern, path) to locate the relevant lines, then "
            f"read_content_pos(path, start_pos, end_pos) to read only that range."
        )

    try:
        text = _current_text(resolved)
    except Exception as e:
        raise ValueError(f"Error reading {_preview(resolved)}: {e}")
    _note_file_seen(resolved, text)
    return _number_lines(text) if _edit_assist_active() else text

@opalabot_tool(name="analyze_image", is_safe=True, description="Analyzes an image file using computer vision and returns a text description. Use this when the user asks you to look at a chart, UI mockup, or any image file.")
def analyze_image(file_path: str, prompt: str = "Describe this image in detail") -> str:
    model = ""
    try:
        import base64
        import mimetypes
        import litellm
        from .config import get_agent_llm_kwargs, sanitize_litellm_kwargs_for_model
        
        attachment = _RECENT_FILE_ATTACHMENTS.get(file_path) or _RECENT_FILE_ATTACHMENTS.get(os.path.basename(file_path))
        if attachment:
            resolved = file_path
            encoded_img = attachment.get("data", "")
            content_type = attachment.get("mime") or "image/jpeg"
        else:
            resolved = _resolve_path(file_path)
        if not attachment and (not os.path.exists(resolved) or os.path.isdir(resolved)):
            return "infelizmente não consegui analisar sua imagem: arquivo não encontrado ou é um diretório."
            
        if not attachment:
            content_type, _ = mimetypes.guess_type(resolved)
            if not content_type or not content_type.startswith("image/"):
                content_type = "image/jpeg"
            
        if not attachment:
            with open(resolved, "rb") as f:
                encoded_img = base64.b64encode(f.read()).decode("utf-8")
            
        if _caller_model():
            # A helper (or subagent) looks through its own model: that is the
            # model whose vision the main agent was told about when it chose the
            # helper (PROJECT_DESIGN 2.23), and either only holds this tool when
            # that model accepts images.
            kwargs = get_agent_llm_kwargs("worker")
            model = _caller_model()
        else:
            # The main agent's model, since it is the one using the tool.
            from .config import NO_MODEL_CONFIGURED_HINT, resolve_agent_model
            model = resolve_agent_model("memgpt", purpose="image analysis")
            if not model:
                return "[analyze_image] No model is set. " + NO_MODEL_CONFIGURED_HINT
            kwargs = get_agent_llm_kwargs("memgpt", model_override=model)

        kwargs.pop("stream", None)
        
        if kwargs.get("api_base"):
            if model.startswith("ollama/") or model.startswith("ollama_chat/"):
                if kwargs["api_base"].endswith("/v1"):
                    kwargs["api_base"] = kwargs["api_base"][:-3]
                elif kwargs["api_base"].endswith("/v1/"):
                    kwargs["api_base"] = kwargs["api_base"][:-4]
        kwargs = sanitize_litellm_kwargs_for_model(model, kwargs)
        kwargs.pop("stream", None)

        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{content_type};base64,{encoded_img}"}
                    }
                ]
            }
        ]
        
        AGENT_PROGRESS.update("analyze_image", f"path={_preview(resolved)}")
        response = litellm.completion(model=model, messages=messages, **kwargs)
        return response.choices[0].message.content or "infelizmente não consegui analisar sua imagem."
        
    except litellm.exceptions.BadRequestError as e:
        return f"CRITICAL ERROR: The model ({model}) rejected the request. Explicitly inform the user that this model likely does not support Computer Vision (not multimodal) or the image is too large. Technical detail: {str(e)}"
    except litellm.exceptions.AuthenticationError as e:
        return f"CRITICAL ERROR: Authentication failed for model {model}. EXPLÍCITLY tell the user that they need to specify the API Key for this model in the top bar (under 'Edit Models'). Technical detail: {str(e)}"
    except litellm.exceptions.APIConnectionError as e:
        return f"CRITICAL ERROR: Connection failed with the model's API ({model}). Tell the user to verify if the local server (e.g., Ollama) is running or if the URL is correct. Technical detail: {str(e)}"
    except Exception as e:
        return f"CRITICAL ERROR: An internal error occurred while analyzing the image using the model {model}. Tell the user the following reason: {str(e)}"


# ─── Image generation ─────────────────────────────────────────────────────────
# One tool, several providers: the transport lives in
# `agenticblocks.blocks.image`, and which provider answers is a catalog entry
# plus an api_base (Settings > Image Generation). The tool itself only knows
# "prompt in, file on disk out".

_IMAGE_ERROR_GUIDANCE = {
    "auth": (
        "Tell the user the image model's API key is missing or was rejected, and "
        "that they can set it in the top bar under 'Edit Models'."
    ),
    "connection": (
        "Tell the user the image endpoint could not be reached: if it is a local "
        "server (LocalAI, Docker Model Runner, vLLM-Omni, Ollama), it must be "
        "running and its api_base must match what is registered in 'Edit Models'."
    ),
    "unsupported": (
        "Tell the user this endpoint has no image generation route. A local "
        "Ollama only serves one on builds where image generation is available "
        "(currently macOS); on Linux/Windows use LocalAI, Docker Model Runner or "
        "vLLM-Omni, or point api_base at a machine that does serve it."
    ),
    "bad_request": (
        "The provider rejected the request. Report the technical detail to the "
        "user: usually the model id or the requested size is not supported."
    ),
    "empty": (
        "The provider accepted the request but returned no image. This is often a "
        "content filter. Report it to the user instead of retrying the same prompt."
    ),
    "unknown_route": (
        "The configured image route does not exist. Tell the user to review "
        "Settings > Image Generation."
    ),
    "not_configured": (
        "Tell the user to configure an image model in Settings > Image Generation."
    ),
}


def _image_filename_stem(filename: str, prompt: str) -> str:
    """Return a safe file stem from *filename*, or one derived from *prompt*."""
    raw = (filename or "").strip().replace("\\", "/")
    raw = raw.split("/")[-1]
    raw = os.path.splitext(raw)[0]
    if not raw:
        raw = "-".join((prompt or "image").lower().split())[:48]
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", raw).strip("-._")
    return stem or "image"


def _unique_image_path(directory: str, stem: str, ext: str) -> str:
    """Return a path inside *directory* that does not overwrite an existing file."""
    candidate = os.path.join(directory, f"{stem}{ext}")
    index = 2
    while os.path.exists(candidate):
        candidate = os.path.join(directory, f"{stem}-{index}{ext}")
        index += 1
    return candidate


def _format_byte_size(count: int) -> str:
    """Return a human-readable size; small files must not read as "0 KB"."""
    if count < 1024:
        return f"{count} bytes"
    if count < 1024 * 1024:
        return f"{count / 1024:.0f} KB"
    return f"{count / (1024 * 1024):.1f} MB"


def _write_generated_image(target_path: str, data: bytes) -> tuple[int, str]:
    """Write *data* to *target_path*; return (byte count, "WxH" or "")."""
    Path(target_path).parent.mkdir(parents=True, exist_ok=True)
    with open(target_path, "wb") as f:
        f.write(data)

    dimensions = ""
    try:
        from PIL import Image

        with Image.open(target_path) as img:
            dimensions = f"{img.width}x{img.height}"
    except Exception:
        pass
    return len(data), dimensions


@opalabot_tool(
    name="generate_image",
    is_safe=False,
    description=(
        "Generate an image from a text prompt and save it as a file inside the "
        "project, returning its project-relative path. Use it when the user asks "
        "for an illustration, figure or diagram that does not exist yet. The "
        "prompt should be a detailed visual description in English. Never use it "
        "to render LaTeX, plots or charts -- those belong in TikZ/pgfplots code. "
        "The returned path can be shown in chat as Markdown (![caption](path)) "
        "and included in LaTeX with \\includegraphics."
    ),
)
async def generate_image(
    prompt: str,
    filename: str = "",
    size: str = "",
    negative_prompt: str = "",
    seed: int = -1,
) -> str:
    from agenticblocks.blocks.image import (
        ImageGenerationError,
        ImageGenerationInput,
        extension_for_mime,
        resolve_image_bytes,
    )

    from .image_gen_config import build_block, configuration_problem, load_config

    if not (prompt or "").strip():
        return "CRITICAL ERROR: generate_image requires a non-empty 'prompt'."

    problem = configuration_problem()
    if problem:
        return f"CRITICAL ERROR: {problem}"

    cfg = load_config()
    AGENT_PROGRESS.update("generate_image", f"prompt={_preview(prompt)}")

    try:
        block = build_block()
        request = ImageGenerationInput(
            prompt=prompt,
            n=1,
            size=(size or cfg.get("size") or "").strip(),
            negative_prompt=(negative_prompt or "").strip(),
            seed=(int(seed) if seed is not None and int(seed) >= 0 else None),
        )
        output = await block.run(request)
        data, mime = await resolve_image_bytes(output.images[0])
    except ImageGenerationError as e:
        guidance = _IMAGE_ERROR_GUIDANCE.get(e.kind, "Report the failure to the user.")
        return f"CRITICAL ERROR: {e} {guidance}"
    except Exception as e:
        return (
            "CRITICAL ERROR: An internal error occurred while generating the image. "
            f"Tell the user the following reason: {e}"
        )

    output_dir = str(cfg.get("output_dir") or "figures")
    target_dir = _resolve_path(output_dir)
    stem = _image_filename_stem(filename, prompt)
    target_path = _unique_image_path(target_dir, stem, extension_for_mime(mime))

    try:
        byte_count, dimensions = await asyncio.to_thread(
            _write_generated_image, target_path, data
        )
    except OSError as e:
        raise ValueError(f"Error saving the generated image: {e}")

    relative = os.path.relpath(target_path, get_project_path()).replace(os.sep, "/")
    latex_path = os.path.splitext(relative)[0]
    detail = f"{dimensions}, " if dimensions else ""

    # The bytes never enter the conversation: a 1024x1024 PNG in base64 is over a
    # megabyte of context, and the file on disk is the deliverable anyway
    # (PROJECT_DESIGN 2.6, tool results are bounded by the remaining window).
    return (
        f"Image generated with {output.model} and saved to {relative} "
        f"({detail}{_format_byte_size(byte_count)}).\n"
        f"To show it to the user in chat, write the Markdown ![{stem}]({relative}).\n"
        f"To place it in a LaTeX document, use \\includegraphics[width=0.8\\textwidth]{{{latex_path}}} "
        f"inside a figure environment."
    )

@opalabot_tool(name="write_file", is_safe=False, description="Write or overwrite a file inside the project directory. Relative paths are resolved from the project directory. Creates parent directories if needed. ALWAYS use this tool to save file content — never write files with shell echo/printf/cat, as shell quoting will break with multi-line or HTML/JSON content.")
def write_file(path: str, content: str) -> str:
    try:
        resolved = _resolve_path(path)
    except Exception as e:
        raise ValueError(f"Error resolving path: {e}")
    _refuse_checkpoint_store_write(resolved)
    _refuse_helper_project_write(resolved)

    AGENT_PROGRESS.update("write_file", f"path={_preview(resolved)}")
    
    try:
        if os.path.isdir(resolved):
            raise ValueError(f"Error: '{_preview(resolved)}' is a directory. Cannot write to a directory.")
        Path(resolved).parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise ValueError(f"Error: invalid path argument ({e.strerror}).")

    try:
        before = _text_before_write(resolved)
        _store_text(resolved, content)
        try:
            from .code_index import CODE_INDEX
            CODE_INDEX.rebuild_file(resolved)
        except Exception:
            pass

        _note_file_seen(resolved, content)
        return f"Successfully wrote to {_preview(resolved)}." + _syntax_note(resolved, before)
    except Exception as e:
        raise ValueError(f"Error writing {_preview(resolved)}: {e}")


@opalabot_tool(
    name="export_tex_to_docx",
    is_safe=False,
    description=(
        "Export a .tex file in the project to .docx using Pandoc. "
        "Use this when the user asks to convert LaTeX/TeX source to Word. "
        "The input and output paths are project-relative. Pandoc must be installed."
    ),
)
def export_tex_to_docx(tex_path: str, output_path: str = "") -> str:
    resolved_project = get_project_path()
    AGENT_PROGRESS.update("export_tex_to_docx", f"path={_preview(tex_path)}")
    try:
        from .document_exporter import export_tex_to_docx as _export_tex_to_docx
        result = _export_tex_to_docx(resolved_project, tex_path, output_path)
    except Exception as e:
        raise ValueError(f"Error exporting DOCX: {e}")
    if not result.get("success"):
        raise ValueError(result.get("log") or "DOCX export failed.")
    return f"Successfully exported DOCX to {result.get('relative_output_path') or result.get('output_path')}."


@opalabot_tool(
    name="convert_office_document",
    is_safe=False,
    description=(
        "Convert a project document with the user's LibreOffice. Text (doc, docx, odt, rtf) to "
        "pdf/docx/odt/doc/rtf/html/txt; spreadsheets (xls, xlsx, ods, csv) to pdf/xlsx/ods/xls/html/csv; "
        "slides (ppt, pptx, odp) to pdf/pptx/odp/ppt. Without output_path the result replaces "
        "the source's name with the new extension."
    ),
)
def convert_office_document(path: str, target_format: str, output_path: str = "") -> str:
    resolved_project = get_project_path()
    AGENT_PROGRESS.update("convert_office_document", f"path={_preview(path)} to={_preview(target_format)}")
    try:
        from .office_converter import convert_document
        result = convert_document(resolved_project, path, target_format, output_path)
    except Exception as e:
        raise ValueError(f"Error converting {_preview(path)}: {e}")
    if not result.get("success"):
        raise ValueError(result.get("log") or "Conversion failed.")
    return f"Successfully converted {_preview(path)} to {result['relative_output_path']}."


def _require_extension(path: str, allowed: set[str]) -> None:
    ext = Path(path).suffix.lower()
    if ext not in allowed:
        raise ValueError(f"Output path must end with one of: {', '.join(sorted(allowed))}")


@opalabot_tool(
    name="create_docx_file",
    is_safe=False,
    description=(
        "Create a Word .docx file directly from simple Markdown-like text. "
        "Supports headings beginning with #, ##, ###, bullet lines beginning with '- ', "
        "numbered lines like '1. ', and plain paragraphs. Use this instead of writing raw binary DOCX."
    ),
)
def create_docx_file(path: str, markdown: str, title: str = "") -> str:
    try:
        resolved = _resolve_path(path)
        _require_extension(resolved, {".docx"})
    except Exception as e:
        raise ValueError(f"Error resolving DOCX path: {e}")
    _refuse_checkpoint_store_write(resolved)

    AGENT_PROGRESS.update("create_docx_file", f"path={_preview(resolved)}")
    try:
        from docx import Document
    except ImportError:
        raise ValueError("python-docx is not installed. Install project dependencies before creating DOCX files directly.")

    try:
        Path(resolved).parent.mkdir(parents=True, exist_ok=True)
        doc = Document()
        if title:
            doc.add_heading(title, level=1)
        for raw_line in markdown.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("### "):
                doc.add_heading(line[4:].strip(), level=3)
            elif line.startswith("## "):
                doc.add_heading(line[3:].strip(), level=2)
            elif line.startswith("# "):
                doc.add_heading(line[2:].strip(), level=1)
            elif line.startswith("- "):
                doc.add_paragraph(line[2:].strip(), style="List Bullet")
            elif len(line) > 3 and line[0].isdigit() and line[1:3] == ". ":
                doc.add_paragraph(line[3:].strip(), style="List Number")
            else:
                doc.add_paragraph(line)
        doc.save(resolved)
        return f"Successfully created DOCX file at {_preview(resolved)}."
    except Exception as e:
        raise ValueError(f"Error creating DOCX file {_preview(resolved)}: {e}")


@opalabot_tool(
    name="create_pptx_file",
    is_safe=False,
    description=(
        "Create a PowerPoint .pptx file directly from a JSON slide outline. "
        "slides_json must be an array of objects like "
        "[{\"title\":\"Slide title\",\"bullets\":[\"Point one\",\"Point two\"]}]."
    ),
)
def create_pptx_file(path: str, slides_json: str, title: str = "") -> str:
    try:
        resolved = _resolve_path(path)
        _require_extension(resolved, {".pptx"})
    except Exception as e:
        raise ValueError(f"Error resolving PPTX path: {e}")
    _refuse_checkpoint_store_write(resolved)

    AGENT_PROGRESS.update("create_pptx_file", f"path={_preview(resolved)}")
    try:
        from pptx import Presentation
    except ImportError:
        raise ValueError("python-pptx is not installed. Install project dependencies before creating PPTX files directly.")

    try:
        # Parse first, repair only on failure: the escape repair fires on any
        # string containing \n, \t or \r, so running it over valid JSON turns a
        # bullet holding `C:\temp` or `\theta` into a tab. See _load_tool_json.
        slides = _load_tool_json(slides_json, "slides_json")
        if not isinstance(slides, list):
            raise ValueError("slides_json must be a JSON array")
        Path(resolved).parent.mkdir(parents=True, exist_ok=True)
        prs = Presentation()
        if title:
            slide = prs.slides.add_slide(prs.slide_layouts[0])
            slide.shapes.title.text = title
            slide.placeholders[1].text = ""
        for item in slides:
            if not isinstance(item, dict):
                continue
            slide = prs.slides.add_slide(prs.slide_layouts[1])
            slide.shapes.title.text = str(item.get("title", "Untitled slide"))
            body = slide.placeholders[1].text_frame
            body.clear()
            bullets = item.get("bullets", [])
            if isinstance(bullets, str):
                bullets = [line.strip() for line in bullets.splitlines() if line.strip()]
            if not bullets:
                bullets = [str(item.get("body", ""))] if item.get("body") else []
            for index, bullet in enumerate(bullets):
                paragraph = body.paragraphs[0] if index == 0 else body.add_paragraph()
                paragraph.text = str(bullet)
                paragraph.level = 0
        prs.save(resolved)
        return f"Successfully created PPTX file at {_preview(resolved)}."
    except Exception as e:
        raise ValueError(f"Error creating PPTX file {_preview(resolved)}: {e}")


import platform
from .external_tools import environment_with_managed_tools
from .subprocess_utils import utf8_text_kwargs

_os_info = f"{platform.system()} ({platform.release()})"

# The shell `run_command` uses. Most models start with the command tools and no
# file tools (prompt_profiles.DEFAULT_FEATURES), so the shell is how they create
# files too. On Windows that used to be cmd.exe, which runs only the first line
# of a multi-line command and reports success: a model's `echo "...multi-line
# LaTeX..." > main.tex` printed one line, wrote nothing, returned exit code 0,
# and the model told the user the file existed. Windows PowerShell 5.1 ships
# with every supported Windows, runs whole scripts and has here-strings that
# keep text verbatim, so it is the default there; cmd stays selectable.
_SHELL_POWERSHELL = "powershell"
_SHELL_CMD = "cmd"
_SHELL_SH = "sh"


def _command_shell(shell: str, *, windows: bool, sandbox: bool) -> str:
    """The shell a ``run_command`` call runs in, or ValueError naming the choices.

    Empty means the default: PowerShell on a Windows host, ``/bin/sh`` on a
    POSIX host and inside the (Linux) Docker sandbox.
    """
    value = (shell or "").strip().lower()
    if sandbox or not windows:
        if value in ("", _SHELL_SH):
            return _SHELL_SH
        where = "inside the Docker sandbox's Linux container" if sandbox else "on this host"
        raise ValueError(
            f"Error: shell={shell!r} is not available: commands run {where} with /bin/sh. "
            "Leave shell empty."
        )
    if value in ("", _SHELL_POWERSHELL):
        return _SHELL_POWERSHELL
    if value == _SHELL_CMD:
        return _SHELL_CMD
    raise ValueError(
        f"Error: shell={shell!r} is not a shell this tool runs. On Windows pass "
        "shell=\"powershell\" (the default) or shell=\"cmd\"."
    )


def _refuse_multiline_cmd(command: str) -> None:
    """cmd.exe runs only the first line of a command: refuse instead of losing the rest."""
    first, _, rest = command.strip().partition("\n")
    if rest.strip():
        raise ValueError(
            "Error: cmd.exe runs only the first line of a command and silently drops the "
            f"rest, so nothing was run. The first line was: {first.strip()[:200]!r}. Send "
            "a multi-line script with shell=\"powershell\" (the default), or one cmd "
            "command per call."
        )


# Run before every PowerShell command, on line 1 of the script (so an error in
# the command reports its line number plus one). Progress bars would reach
# stderr as CLIXML; the console encoding makes accented output readable; the
# file cmdlets and `>` write UTF-8 instead of 5.1's UTF-16 (5.1 adds a BOM,
# which Tectonic reads without complaint).
_POWERSHELL_PRELUDE = (
    "$ProgressPreference='SilentlyContinue';"
    "[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding $false;"
    "$OutputEncoding=[Console]::OutputEncoding;"
    "$PSDefaultParameterValues['Out-File:Encoding']='utf8';"
    "$PSDefaultParameterValues['Set-Content:Encoding']='utf8';"
    "$PSDefaultParameterValues['Add-Content:Encoding']='utf8'\n"
)
# The exit code is the last statement's, as in sh: a failed native program's own
# code, 1 for a failed cmdlet, 0 otherwise. Without it a program's exit code 3
# reached the model as 0.
_POWERSHELL_EPILOGUE = "\nif (-not $?) { if ($LASTEXITCODE) { exit $LASTEXITCODE }; exit 1 }\nexit 0\n"


def _powershell_executable() -> str:
    system_root = os.environ.get("SystemRoot") or os.environ.get("windir") or r"C:\Windows"
    path = os.path.join(system_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    if os.path.isfile(path):
        return path
    import shutil

    found = shutil.which("powershell.exe")
    if found:
        return found
    raise ValueError(
        f"Error: Windows PowerShell was not found ({path} is missing and powershell.exe "
        "is not on PATH). Pass shell=\"cmd\" to run the command with cmd.exe."
    )


def _powershell_hint(command: str, stderr: str) -> str:
    """Point a parse error PowerShell 5.1 reports at its usual cause; empty otherwise.

    Nothing ran (the script is parsed before it starts), so the hint only says
    how to write the same command for this shell.
    """
    if "ParserError" not in (stderr or ""):
        return ""
    if "&&" in command or "||" in command:
        return (
            "Windows PowerShell 5.1 has no && or ||. Chain with `A; if ($?) { B }` "
            "(or `A; B` regardless of the result), or pass shell=\"cmd\" for a one-line "
            "cmd command."
        )
    if command.lstrip()[:1] in ("'", '"'):
        return (
            "In PowerShell a quoted program path is a string, not a command: run it "
            "with the call operator, `& \"C:\\path\\tool.exe\" args`."
        )
    return ""


if os.name == "nt":
    _shell_desc = (
        "SHELL: PowerShell 5.1 is the default (shell=\"powershell\"); multi-line scripts work. "
        "A nested `powershell -Command` writes files in the ANSI code page. 5.1 has no && or ||: chain with "
        "`A; if ($?) { B }`. Run a quoted program path with `& \"C:\\path\\tool.exe\" args`. "
        "Inside double quotes PowerShell expands $name and treats the backtick as an escape, "
        "so it silently changes LaTeX such as $x$ or ``quotes''; put literal text in a "
        "single-quoted here-string, @'<newline>text<newline>'@ | Set-Content -Path file "
        "(files are written as UTF-8). Pass shell=\"cmd\" for a cmd.exe command, which must "
        "be a single line. With the Docker sandbox enabled, commands run in its Linux "
        "container with /bin/sh instead."
    )
    # First in the description: a model that missed it in the middle wrapped
    # every command in `powershell -Command` (PROJECT_DESIGN, Command runner).
    _shell_lead = (
        "Execute a non-interactive command in Windows PowerShell 5.1 (in /bin/sh when the "
        "Docker sandbox is enabled). You are already inside that shell: send the command "
        "itself, never wrapped in `powershell -Command` or `cmd /c`. "
    )
else:
    _shell_desc = "SHELL: commands run with /bin/sh; leave shell empty."
    _shell_lead = (
        "Execute a non-interactive command in /bin/sh. You are already inside that shell: "
        "send the command itself, never wrapped in `sh -c` or `bash -c`. "
    )
_run_cmd_desc = (
    _shell_lead
    + "For example: dir, mkdir, npm install, a test suite. "
    "Runs inside the project directory. Returns stdout/stderr and the exit code. It stops after "
    "timeout_seconds (default 120, up to 1800): raise it for a long build or test run. Long output "
    "keeps its start and end, and the full text is saved to a file whose path the result gives. "
    "When search_code is among your tools, use it for project text searches. NEVER run servers or infinite processes. "
    "When write_file is among your tools, use it, not echo/printf/cat/Set-Content, to write file "
    "content; without it, this shell is how you create and change files: check the result "
    "(exit code, stderr) before saying a file was written. "
    f"NOTE: Host OS is {_os_info}. {_shell_desc}"
)

# Commands run in a session (POSIX) or process group (Windows) of their own, so
# a timeout stops everything the command started: killing only the shell left
# a hung test runner or build running, holding files and CPU, after the tool had
# already reported the timeout.
_COMMAND_TIMEOUT_DEFAULT = 120
_COMMAND_TIMEOUT_MAX = 1800
# Output past the limit keeps its start and, larger, its end -- where test
# summaries, tracebacks and compiler errors are -- and the whole text is saved
# under .opalabotcli/command_output/ for a paged read.
_COMMAND_OUTPUT_LIMIT = 4000
_COMMAND_OUTPUT_HEAD = 1500
_COMMAND_OUTPUT_TAIL = 2500
_COMMAND_OUTPUT_DIR = os.path.join(".opalabotcli", "command_output")
_COMMAND_OUTPUT_KEEP = 20


def _command_timeout(timeout_seconds) -> int:
    try:
        value = int(timeout_seconds)
    except (TypeError, ValueError):
        raise ValueError(f"timeout_seconds must be a whole number of seconds, not {timeout_seconds!r}.")
    if value < 1:
        raise ValueError("timeout_seconds must be at least 1.")
    return min(value, _COMMAND_TIMEOUT_MAX)


def _save_command_output(text: str, stream: str) -> str:
    """Save *text* under the project's command-output folder; return its project-relative path."""
    root = get_project_path()
    folder = os.path.join(root, _COMMAND_OUTPUT_DIR)
    os.makedirs(folder, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}"
    path = os.path.join(folder, f"{stamp}-{stream}.log")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    try:
        saved = sorted(name for name in os.listdir(folder) if name.endswith(".log"))
        for name in saved[:-_COMMAND_OUTPUT_KEEP]:
            os.remove(os.path.join(folder, name))
    except OSError:
        pass
    return os.path.relpath(path, root).replace(os.sep, "/")


def _fit_command_output(text: str, stream: str) -> str:
    text = (text or "").strip()
    if len(text) <= _COMMAND_OUTPUT_LIMIT:
        return text
    try:
        where = f"the full {stream} ({len(text)} characters) is in {_save_command_output(text, stream)}; page it with read_content_pos"
    except OSError:
        where = f"{len(text) - _COMMAND_OUTPUT_HEAD - _COMMAND_OUTPUT_TAIL} characters omitted"
    return (
        text[:_COMMAND_OUTPUT_HEAD]
        + f"\n... [TRUNCATED: {where}] ...\n"
        + text[-_COMMAND_OUTPUT_TAIL:]
    )


def _kill_process_tree(proc: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True, stdin=subprocess.DEVNULL, timeout=15,
            )
        else:
            import signal

            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
    except OSError:
        pass


def _run_captured(command: str, timeout_seconds, shell: str | None = None) -> str:
    """Run *command* in the project through the shell and report it as the command tools do.

    With the Docker sandbox enabled the command runs in the project's container.
    ``shell`` is ``"powershell"`` (Windows only) or None for the system shell
    (cmd.exe / /bin/sh), which callers that build a command line themselves
    (``run_python_script``) keep using.
    """
    from agenticblocks.blocks.patterns.sandbox import communicate_until

    from .sandbox_config import is_enabled as sandbox_is_enabled

    timeout = _command_timeout(timeout_seconds)
    # Set when the turn is interrupted while the command runs: the command is
    # ended like a timed-out one instead of running on unattended.
    stop = tool_stop_event()
    stop_error = None
    if sandbox_is_enabled():
        from .docker_sandbox import run_in_sandbox

        res = run_in_sandbox(command, get_project_path(), timeout, stop=stop)
        out, err, returncode = res["stdout"], res["stderr"], res["exit_code"]
        reason = res.get("error") if res.get("error") in ("TimeoutExpired", "Stopped") else None
        stop_error = res.get("stop_error")
    else:
        group = (
            {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
            if os.name == "nt" else {"start_new_session": True}
        )
        script_dir = None
        if shell == _SHELL_POWERSHELL:
            # A script file, not -Command/-EncodedCommand: no cmd.exe quoting layer,
            # no 32 KB command-line limit, and stderr arrives as plain text (with
            # -EncodedCommand it arrived as CLIXML). 5.1 reads a BOM-less script as
            # the ANSI code page, hence utf-8-sig.
            import tempfile

            executable = _powershell_executable()
            script_dir = tempfile.mkdtemp(prefix="opalabot-cmd-")
            script = os.path.join(script_dir, "command.ps1")
            with open(script, "w", encoding="utf-8-sig", newline="\r\n") as handle:
                handle.write(_POWERSHELL_PRELUDE + command.replace("\r\n", "\n") + _POWERSHELL_EPILOGUE)
            args, use_shell = [
                executable, "-NoLogo", "-NoProfile", "-NonInteractive",
                "-ExecutionPolicy", "Bypass", "-File", script,
            ], False
        else:
            args, use_shell = command, True
        try:
            proc = subprocess.Popen(
                args,
                shell=use_shell,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                cwd=get_project_path(),
                env=environment_with_managed_tools(),
                **utf8_text_kwargs(),
                **group,
            )
            out, err, reason = communicate_until(proc, timeout, stop)
            if reason is not None:
                _kill_process_tree(proc)
                try:
                    out, err = proc.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    out, err = "", ""
            returncode = proc.returncode
        finally:
            if script_dir is not None:
                import shutil

                shutil.rmtree(script_dir, ignore_errors=True)
    if reason == "Stopped":
        # Nobody reads this: the call awaiting the tool was cancelled.
        raise ValueError("Error: The command was stopped because the agent turn was interrupted.")
    if reason == "TimeoutExpired":
        partial = ""
        if (out or "").strip():
            partial += "\nstdout before the timeout:\n" + _fit_command_output(out, "stdout")
        if (err or "").strip():
            partial += "\nstderr before the timeout:\n" + _fit_command_output(err, "stderr")
        if stop_error:
            stopped = (
                ". Its processes inside the Docker sandbox could not be stopped "
                f"({stop_error}) and may still be running; resetting the project "
                "container in Settings ends them."
            )
        else:
            stopped = " and was stopped, together with every process it started."
        raise ValueError(
            f"Error: Command timed out after {timeout} seconds{stopped} Pass a larger "
            f"timeout_seconds (up to {_COMMAND_TIMEOUT_MAX}) for a long build or test run; "
            "start a server or watcher with run_background_command instead." + partial
        )
    result = {
        "stdout": _fit_command_output(out, "stdout"),
        "stderr": _fit_command_output(err, "stderr"),
        "exit_code": returncode,
    }
    if shell == _SHELL_POWERSHELL and returncode:
        hint = _powershell_hint(command, err)
        if hint:
            result["hint"] = hint
    return json.dumps({"result": json.dumps(result, indent=2)})


@opalabot_tool(name="run_command", is_safe=False, description=_run_cmd_desc)
def run_command(command: str, timeout_seconds: int = _COMMAND_TIMEOUT_DEFAULT, shell: str = "") -> str:
    from .sandbox_config import is_enabled as sandbox_is_enabled

    chosen = _command_shell(shell, windows=os.name == "nt", sandbox=sandbox_is_enabled())
    if chosen == _SHELL_CMD:
        _refuse_multiline_cmd(command)
    AGENT_PROGRESS.update("run_command", f"$ {_preview(command)}")
    try:
        return _run_captured(
            command, timeout_seconds,
            shell=_SHELL_POWERSHELL if chosen == _SHELL_POWERSHELL else None,
        )
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"Error running command: {e}")

@opalabot_tool(name="run_background_command", is_safe=False, description="Start a long-running background command or server (e.g., `npm run dev`) as a background process of this session. It returns immediately, allowing the agent to continue working while the server runs; its output goes to a log file the result names. NEVER use this for commands where you need to see the output to proceed.")
async def run_background_command(command: str) -> str:
    AGENT_PROGRESS.update("background_cmd", f"$ {_preview(command)}")
    cwd = get_project_path()

    # The front-end runs the command (the REPL in a task of its own).
    from opalabotcli.agent_stdin import background_command_runner
    runner = background_command_runner()

    command_line = command
    from .sandbox_config import is_enabled as sandbox_is_enabled
    if sandbox_is_enabled():
        from .docker_sandbox import sandbox_terminal_command
        # Only the IDE's terminal is a TTY; the CLI's runner has no input at all.
        command_line, _script = await asyncio.to_thread(
            sandbox_terminal_command, command, cwd, runner is None
        )

    if runner is None:
        # Every front-end installs a runner (agent_stdin.background_command_runner);
        # without one there is nowhere to run the command, and saying so beats
        # pretending it started.
        raise ValueError(
            "Error: this session has no background command runner, so the command was not started."
        )
    return await runner(command_line, cwd)



@opalabot_tool(name="run_python_script", is_safe=False, description="Execute a Python script securely. It automatically uses the correct Python interpreter for the environment. Provide the script path and any optional arguments. It stops after timeout_seconds (default 120, up to 1800).")
def run_python_script(script_path: str, args: str = "", timeout_seconds: int = _COMMAND_TIMEOUT_DEFAULT) -> str:
    try:
        resolved = _resolve_path(script_path)
    except Exception as e:
        raise ValueError(f"Error resolving path: {e}")

    from .sandbox_config import is_enabled as sandbox_is_enabled
    if sandbox_is_enabled():
        from .docker_sandbox import container_path
        # python3 is the name every image with Python has; Debian's has no `python`.
        cmd = f'python3 "{container_path(resolved, get_project_path())}" {args}'.strip()
    else:
        cmd = f'"{sys.executable}" "{resolved}" {args}'.strip()

    AGENT_PROGRESS.update("run_python_script", f"$ {_preview(cmd)}")
    try:
        return _run_captured(cmd, timeout_seconds)
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"Error running script: {e}")

@opalabot_tool(name="run_interactive_command", is_safe=False, description="Run a command that requires user interaction (e.g. npm create, interactive scripts, prompts). The user runs it in their terminal and answers the prompts themselves. Use this WHENEVER a command needs human choices, waits for input, or requires a PTY. Do NOT use standard `exec` or `run_command` for interactive tasks, as they will hang.")
async def run_interactive_command(command: str) -> str:
    import uuid
    import opalabotcli.terminal as T
    
    AGENT_PROGRESS.update("interactive_cmd", _preview(command))
    from .agent_stdin import unattended_refusal, unattended_turn
    if unattended_turn() is not None:
        return unattended_refusal(
            f"the interactive command {command!r} needs a person at a terminal; use run_command or "
            "run_background_command for commands that need no input"
        )
    term_id = "temp_" + str(uuid.uuid4())[:8]

    actual_command = command
    script = None
    from .sandbox_config import is_enabled as sandbox_is_enabled
    if sandbox_is_enabled():
        from .docker_sandbox import sandbox_terminal_command
        actual_command, script = await asyncio.to_thread(
            sandbox_terminal_command, command, get_project_path(), True
        )

    # The front-end hands the command to the user (opalabotcli.terminal hook).
    try:
        res = await T.a_interactive_terminal(actual_command, term_id)
    finally:
        # The script removes itself when it runs; this covers a cancelled terminal.
        if script and os.path.exists(script):
            os.remove(script)

    if res and res.lower() not in ("cancel", "no", "false"):
        return f"SUCCESS: The interactive command '{command}' finished successfully according to the user."
    else:
        return f"FAILURE: The user indicated that the interactive command '{command}' failed or was cancelled. Please ask the user for details if needed."


@opalabot_tool(
    name="search_code",
    is_safe=True,
    description=(
        "Search for text or a regular expression in project files using Python, "
        "returning relative file paths, 1-indexed line numbers, and matching lines. "
        "query is matched as literal text unless use_regex=true, so '|' and '.*' are only "
        "regex syntax with use_regex=true; in a regex, double a LaTeX backslash (\\\\label). "
        "query is mandatory; to read a known file without searching, call read_file(path) "
        "or read_content_pos(path, start_pos, end_pos) instead. "
        "Use offset to page matches, context_lines for surrounding text, include_logs for build logs, "
        "and include_hidden for hidden directories. Use this to locate sections, labels, definitions, or other markers before "
        "reading them with read_content_pos or changing them."
    ),
)
def search_code(
    query: str,
    path: str = ".",
    use_regex: bool = False,
    case_sensitive: bool = False,
    max_results: int = 50,
    file_pattern: str = "*",
    offset: int = 0,
    context_lines: int = 0,
    include_hidden: bool = False,
    include_logs: bool = False,
) -> str:
    try:
        resolved = _resolve_path(path)
    except Exception as e:
        raise ValueError(f"Error resolving path: {e}")

    AGENT_PROGRESS.update("search_code", f"query={_preview(query)} path={_preview(resolved)}")

    if not query:
        raise ValueError("query must not be empty.")
    if max_results < 1:
        raise ValueError("max_results must be a positive integer.")
    if offset < 0 or not 0 <= context_lines <= 20:
        raise ValueError("offset must be non-negative and context_lines must be between 0 and 20.")

    # Compiled before any file is walked, so a bad pattern fails with what is
    # wrong with the pattern rather than as an error "searching" some file.
    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        pattern = re.compile(query if use_regex else re.escape(query), flags)
    except re.error as e:
        raise ValueError(
            f"Error: invalid regular expression (use_regex=true): {e}. In a regular expression "
            "a backslash starts an escape, so a LaTeX command needs it doubled (\\\\label matches "
            "\\label); or pass use_regex=false to match the query as literal text."
        )

    root = Path(get_project_path()).resolve()
    target = Path(resolved).resolve()
    skipped_dirs = {".git", ".opalabotcli", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}
    skipped_exts = {
        ".aux", ".bbl", ".blg", ".class", ".dll", ".exe", ".gz", ".ico", ".jar",
        ".jpg", ".jpeg", ".log", ".mp3", ".mp4", ".pdf", ".png", ".pyc", ".so",
        ".synctex.gz", ".zip",
    }
    if include_logs:
        skipped_exts.difference_update({".log", ".aux", ".bbl", ".blg"})

    try:
        if target.is_file():
            candidates = [target]
        elif target.is_dir():
            candidates = []
            for dirpath, dirnames, filenames in os.walk(target):
                dirnames[:] = sorted(d for d in dirnames if d not in skipped_dirs and (include_hidden or not d.startswith(".")))
                for filename in sorted(filenames):
                    candidate = Path(dirpath) / filename
                    if candidate.suffix.lower() in skipped_exts:
                        continue
                    rel_candidate = os.path.relpath(candidate, target).replace(os.sep, "/")
                    if not (
                        fnmatch(filename, file_pattern)
                        or fnmatch(rel_candidate, file_pattern)
                    ):
                        continue
                    candidates.append(candidate)
        else:
            raise ValueError(f"Error: path does not exist: {_preview(resolved)}.")

        matches: list[str] = []
        matches_seen_file = None
        searched = 0
        match_index = 0
        returned = 0

        for candidate in candidates:
            searched += 1
            try:
                text = _read_text_file(str(candidate))
            except Exception:
                continue
            if "\x00" in text[:4096]:
                continue
            rel_path = os.path.relpath(candidate, root)
            lines = text.splitlines()
            for line_number, line in enumerate(lines, start=1):
                if pattern.search(line):
                    if not match_index or matches_seen_file != candidate:
                        # Its line numbers are about to reach the model.
                        _note_file_seen(str(candidate), text)
                        matches_seen_file = candidate
                    match_index += 1
                    if match_index <= offset:
                        continue
                    for index in range(max(0, line_number - 1 - context_lines), min(len(lines), line_number + context_lines)):
                        matches.append(f"{rel_path}:{index + 1}: {lines[index].strip()}")
                    returned += 1
                    if returned >= max_results:
                        return (
                            "\n".join(matches)
                            + f"\n[search_code] Stopped after {max_results} matches. Continue with offset={offset + returned}."
                        )

        if not matches:
            result = f"No matches for {query!r} in {_preview(os.path.relpath(target, root))}."
            if not use_regex and "|" in query:
                # Observed: models write `a|b|c` without use_regex, get no
                # matches, and conclude the text is absent. Say how the query was
                # read; the search itself is not changed.
                result += (
                    " The query was matched as literal text (use_regex=false), so '|' matched "
                    "only a literal '|' character, not alternatives. To find any of several "
                    "alternatives, search again with use_regex=true."
                )
            return result
        return "\n".join(matches) + f"\n[search_code] Searched {searched} files."
    except Exception as e:
        raise ValueError(f"Error searching code in {_preview(resolved)}: {e}")

@opalabot_tool(
    name="ask_question",
    is_safe=True,
    description=(
        "Ask the user a clarifying question with optional selectable choices. "
        "Provide 'question' and optionally a list of 2-5 distinct 'options' representing common choices. "
        "The user will be presented with clickable choices in the UI plus an automatic 'Other' write-in field. "
        "Do NOT include your own 'Other', 'Others (please specify)', or 'None of the above' choice in 'options' — "
        "that catch-all is added automatically by the UI, so adding one yourself creates a duplicate. "
        "Set 'is_multi_select' to true whenever the user may choose more than one option (for example, several columns, features, or files); "
        "leave it false only when the choices are mutually exclusive. Do not replace one multi-select question with a series of single-select questions. "
        "A multi-select response is returned as a JSON array of the selected option labels and any custom write-in response. "
        "Use this proactively whenever collecting user choices, column selections, target formats, seed filters, or clarifying ambiguous preferences."
    )
)
async def ask_question(
    question: str,
    options: list[str] | None = None,
    is_multi_select: bool = False
) -> str:
    AGENT_PROGRESS.update("ask_question", _preview(question))
    from .agent_stdin import unattended_refusal, unattended_turn
    if unattended_turn() is not None:
        return unattended_refusal(f"the question {question[:120]!r} was not asked")
    
    import opalabotcli.terminal as T
    ans = await T.aask(question, options=options, is_multi_select=is_multi_select)
    
    if not ans:
        return "The user did not provide an answer or cancelled the prompt."
    return f"User response: {ans}"

# Backward compatibility alias
ask_human = ask_question



@opalabot_tool(
    name="get_project_overview",
    is_safe=True,
    description=(
        "Return a compact overview of the current project: directory tree (max depth defined by parameter max_depth, DEFAULT/MINIMUM 5), "
        "file count by type, and a summary of key files (README, package.json, requirements.txt, etc.). "
        "Use this when the project structure or target file is unknown. Skip it when the user or context already identifies the file to inspect or edit."
    ),
)
def get_project_overview(max_depth:int = 5) -> str:
    from .config import get_project_overview_max_depth
    AGENT_PROGRESS.update("get_project_overview")
    root = Path(get_project_path())
    
    try:
        if max_depth < 0:
            max_depth_cfg = get_project_overview_max_depth()
        else:
            max_depth_cfg = max_depth
            
        # FORCE MINIMUM DEPTH
        if max_depth_cfg < 5:
            max_depth_cfg = 5

        if not root.exists():
            return f"Project directory does not exist yet: {root}"

        # ── Directory tree (skip hidden & node_modules/__pycache__) ──
        SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", "dist", "build"}

        def _tree(path: Path, depth: int = 0) -> list[str]:
            if depth >= max_depth_cfg:
                return ["  " * depth + "..."]
            lines = []
            try:
                entries = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name))
            except PermissionError:
                return []
            for entry in entries:
                if entry.name.startswith(".") or entry.name in SKIP:
                    continue
                indent = "  " * depth
                lines.append(indent + entry.name + ("/" if entry.is_dir() else ""))
                if entry.is_dir():
                    lines.extend(_tree(entry, depth + 1))
            return lines

        tree_lines = _tree(root)
        tree_str = f"{root.name}/\n" + "\n".join(tree_lines) if tree_lines else f"{root.name}/  (empty)"

        # ── File count by extension ──
        ext_count: dict[str, int] = {}
        total = 0
        for p in root.rglob("*"):
            if p.is_file() and not any(part in SKIP or part.startswith(".") for part in p.parts):
                ext = p.suffix.lower() or "(no ext)"
                ext_count[ext] = ext_count.get(ext, 0) + 1
                total += 1
        ext_summary = ", ".join(
            f"{ext}: {n}" for ext, n in sorted(ext_count.items(), key=lambda x: -x[1])[:8]
        )

        # ── Key file snapshots ──
        KEY_FILES = ["README.md", "package.json", "requirements.txt", "pyproject.toml",
                     "Makefile", "Dockerfile", "docker-compose.yml", ".env.example"]
        snippets = []
        for name in KEY_FILES:
            kf = root / name
            if kf.exists():
                try:
                    content = kf.read_text(encoding="utf-8", errors="replace")[:400]
                    snippets.append(f"### {name}\n{content.strip()}")
                except Exception:
                    pass

        parts = [
            f"## Project: {root.name}",
            f"Path: {root}",
            f"Total files: {total}  |  By type: {ext_summary or 'n/a'}",
            "",
            "## Directory structure",
            tree_str,
        ]
        if snippets:
            parts += ["", "## Key files"] + snippets

        return "\n".join(parts)
    except Exception as e:
        return f"Error generating project overview: {e}"

@opalabot_tool(
    name="write_content_pos",
    is_safe=False,
    description=(
        "Insert content into an EXISTING file starting at a specific line number (1-indexed). "
        "The new content will be inserted just before the specified line. "
        "The file must already exist: use write_file to create a new file, and "
        "replace_content_range when you need to replace or remove existing lines."
    )
)
def write_content_pos(path: str, content: str, pos: int) -> str:
    try:
        resolved = _resolve_path(path)
    except Exception as e:
        raise ValueError(f"Error resolving path: {e}")
    _refuse_checkpoint_store_write(resolved)
    _refuse_helper_project_write(resolved)

    AGENT_PROGRESS.update("write_content_pos", f"path={_preview(resolved)} pos={pos}")
    
    try:
        if os.path.isdir(resolved):
            raise ValueError(f"Error: '{_preview(resolved)}' is a directory. Cannot write to a directory.")
        if not os.path.exists(resolved):
            raise ValueError(
                f"Error: file not found: {_preview(resolved)}. write_content_pos only "
                "inserts into a file that already exists. To create a new file, call "
                "write_file with the full content instead."
            )
    except OSError as e:
        raise ValueError(f"Error: invalid path argument ({e.strerror}).")

    _refuse_if_changed_since_seen(resolved)
    try:
        lines = _current_lines(resolved)

        idx = max(0, min(pos - 1, len(lines)))
        
        if content and not content.endswith('\n'):
            content += '\n'
            
        before = "".join(lines)
        lines.insert(idx, content)
        
        _store_text(resolved, "".join(lines))
        try:
            from .code_index import CODE_INDEX
            CODE_INDEX.rebuild_file(resolved)
        except Exception:
            pass
            
        _note_file_seen(resolved, "".join(lines))
        return f"Successfully inserted content at line {pos} in {_preview(resolved)}." + _syntax_note(resolved, before)
    except Exception as e:
        raise ValueError(f"Error writing to {_preview(resolved)}: {e}")


@opalabot_tool(
    name="replace_content_range",
    is_safe=False,
    description=(
        "Replace an inclusive 1-indexed line range in an existing file. Whole lines are "
        "replaced, so the range must be lines you have just read and must cover whole "
        "blocks: a range that ends inside a paragraph or sentence leaves its rest behind. "
        "Pass an empty content string to delete the selected lines. Returns the region "
        "with line numbers, including the lines after the range."
    )
)
def replace_content_range(path: str, start_pos: int, end_pos: int, content: str) -> str:
    try:
        resolved = _resolve_path(path)
    except Exception as e:
        raise ValueError(f"Error resolving path: {e}")
    _refuse_checkpoint_store_write(resolved)
    _refuse_helper_project_write(resolved)

    AGENT_PROGRESS.update(
        "replace_content_range",
        f"path={_preview(resolved)} lines={start_pos}-{end_pos}",
    )

    try:
        if os.path.isdir(resolved):
            raise ValueError(f"Error: '{_preview(resolved)}' is a directory. Cannot write to a directory.")
        if not os.path.exists(resolved):
            raise ValueError(
                f"Error: file not found: {_preview(resolved)}. replace_content_range only "
                "edits a file that already exists. To create a new file, call write_file "
                "with the full content instead."
            )
    except OSError as e:
        raise ValueError(f"Error: invalid path argument ({e.strerror}).")

    if start_pos < 1 or end_pos < 1:
        raise ValueError("start_pos and end_pos must be 1-indexed positive integers.")
    if end_pos < start_pos:
        raise ValueError("end_pos must be greater than or equal to start_pos.")
    _refuse_if_changed_since_seen(resolved)

    try:
        lines = _current_lines(resolved)

        if start_pos > len(lines):
            raise ValueError(f"Error: start_pos {start_pos} is beyond the end of the file (total lines: {len(lines)}).")

        start_idx = start_pos - 1
        end_idx = min(end_pos, len(lines))
        replacement = content
        replacement_lines = []
        if replacement:
            if not replacement.endswith("\n"):
                replacement += "\n"
            replacement_lines = replacement.splitlines(keepends=True)

        before = "".join(lines)
        lines[start_idx:end_idx] = replacement_lines
        updated = "".join(lines)
        region_at = len("".join(lines[:start_idx]))
        region_len = len("".join(replacement_lines))

        _store_text(resolved, "".join(lines))
        try:
            from .code_index import CODE_INDEX
            CODE_INDEX.rebuild_file(resolved)
        except Exception:
            pass

        _note_file_seen(resolved, updated)
        # The lines after the range are part of the region shown: a range that
        # ended inside a paragraph leaves the rest of it there, and seeing it
        # now is the only chance to notice.
        return (
            f"Successfully replaced lines {start_pos}-{end_pos} "
            f"in {_preview(resolved)}. The region now reads (the lines after it included; "
            "if one continues the text you replaced, fix it now):\n"
            + _edit_snippet(updated, min(region_at, max(0, len(updated) - 1)), region_len)
        ) + _syntax_note(resolved, before)
    except Exception as e:
        raise ValueError(f"Error replacing content in {_preview(resolved)}: {e}")

# ─── What the agent last saw of a file ────────────────────────────────────────
# Line numbers are only as good as the read they came from. Each read or write
# by a file tool records the file's (mtime, size); the line-position tools then
# refuse to edit a file that changed by other means since -- the user saving it
# in the editor, a command, a sync -- because the lines the model is about to
# replace may no longer be the ones it read. A file never seen is not checked,
# and edit_file needs no check: its passage is matched by text.
# A file read through the editor is recorded by its text instead: unsaved typing
# does not touch the file on disk.
_SEEN_FILES: dict[str, tuple] = {}
_SEEN_FILES_LOCK = threading.Lock()


def _file_stamp(path: str, text: str | None = None) -> tuple | None:
    """What identifies the current state of *path*; *text* is what was just read or written."""
    if read_by_editor(path):
        try:
            seen = _current_text(path) if text is None else text.removeprefix("\ufeff")
        except TextFileError:
            return ("editor", "unreadable")
        normalized = seen.replace("\r\n", "\n").replace("\r", "\n")
        return ("editor", hashlib.sha256(normalized.encode("utf-8", "surrogatepass")).hexdigest())
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _note_file_seen(path: str, text: str | None = None) -> None:
    """Record *path* as seen; pass the *text* the model was shown when it is at hand."""
    stamp = _file_stamp(path, text)
    if stamp is None:
        return
    with _SEEN_FILES_LOCK:
        _SEEN_FILES[os.path.normcase(os.path.abspath(path))] = stamp


def _refuse_if_changed_since_seen(path: str) -> None:
    key = os.path.normcase(os.path.abspath(path))
    with _SEEN_FILES_LOCK:
        seen = _SEEN_FILES.get(key)
    if seen is None or _file_stamp(path) == seen:
        return
    raise ValueError(
        f"Error: {_preview(path)} changed since you last read it (saved in the editor, "
        "or changed by a command or a sync), so line numbers from that read may no longer "
        "point at the same text. Nothing was written. Read the lines again with "
        "read_content_pos, or use edit_file, which finds the passage by its text."
    )


# ─── Syntax check after a write ───────────────────────────────────────────────
# A broken edit used to surface only when something later ran the file, often
# turns later and after more edits stacked on it. The file tools now parse what
# they wrote, offline and in milliseconds, and say so when the write introduced
# a syntax error. Only a newly introduced error is reported: a file that did not
# parse before the write is left to the model's own judgement, and so is a
# format whose parse depends on project setup (JSX inside .js, YAML custom tags)
# when there is no earlier version that parsed to compare with.

def _syntax_python(text: str, suffix: str) -> str | None:
    try:
        compile(text, "<edited>", "exec", dont_inherit=True)
    except SyntaxError as e:
        return f"SyntaxError at line {e.lineno}: {e.msg}"
    except ValueError as e:
        return str(e)
    return None


def _syntax_json(text: str, suffix: str) -> str | None:
    try:
        json.loads(text)
    except json.JSONDecodeError as e:
        return f"invalid JSON at line {e.lineno}, column {e.colno}: {e.msg}"
    return None


def _syntax_toml(text: str, suffix: str) -> str | None:
    import tomllib

    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        return f"invalid TOML: {e}"
    return None


def _syntax_yaml(text: str, suffix: str) -> str | None:
    try:
        import yaml
    except ImportError:
        return None
    try:
        for _ in yaml.safe_load_all(text):
            pass
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" at line {mark.line + 1}" if mark is not None else ""
        return f"invalid YAML{where}: {getattr(e, 'problem', None) or e}"
    return None


_ES_MODULE_RE = re.compile(r"^\s*(?:import\s*[\w{*'\"]|export\s)", re.MULTILINE)


def _syntax_javascript(text: str, suffix: str) -> str | None:
    import shutil
    import tempfile

    node = shutil.which("node")
    if not node:
        return None
    # With module detection, `node --check` on a .js file passes a syntax error
    # in a file that uses import/export (`export const a = ;` exits 0), so
    # ES-module text is checked as .mjs, which forces the module parser.
    if suffix == ".js" and _ES_MODULE_RE.search(text):
        suffix = ".mjs"
    fd, temp_path = tempfile.mkstemp(suffix=suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        res = subprocess.run(
            [node, "--check", temp_path], capture_output=True, timeout=10,
            stdin=subprocess.DEVNULL, **utf8_text_kwargs(),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
    if res.returncode == 0:
        return None
    # node prints "<file>:<line>", the source line, a caret, then the error.
    lines = [line for line in (res.stderr or "").splitlines() if line.strip()]
    message = next((line for line in lines if "Error" in line), lines[-1] if lines else "syntax error")
    line_no = ""
    if lines and lines[0].startswith(temp_path + ":"):
        line_no = " at line " + lines[0][len(temp_path) + 1:].split(":")[0]
    return f"{message.strip()}{line_no}"


# suffix -> (language, checker, checked without an earlier version that parsed)
_SYNTAX_CHECKERS = {
    ".py": ("Python", _syntax_python, True),
    ".pyw": ("Python", _syntax_python, True),
    ".json": ("JSON", _syntax_json, True),
    ".toml": ("TOML", _syntax_toml, True),
    ".yaml": ("YAML", _syntax_yaml, False),
    ".yml": ("YAML", _syntax_yaml, False),
    ".js": ("JavaScript", _syntax_javascript, False),
    ".mjs": ("JavaScript", _syntax_javascript, False),
    ".cjs": ("JavaScript", _syntax_javascript, False),
}


def _text_before_write(path: str) -> str | None:
    """The text of *path* before a write, or None when it does not exist or cannot be read."""
    if not os.path.isfile(path):
        return None
    try:
        return _current_text(path)
    except OSError:
        return None


# A LaTeX accent command: \'o, \`a, \^e, \~o, \"u (braced or not) and \c{c}.
# Not after another backslash (\\' is a line break and a quote), and not the
# empty-group forms (\~{} or \^{}) that typeset the symbol itself.
_LATEX_ACCENT_RE = re.compile(r"(?<!\\)\\(?:['`^~\"]\{?[A-Za-z]|c\{[A-Za-z]\}|c [A-Za-z])")


def _latex_accent_note(path: str, before: str | None) -> str:
    """A reminder when a write added LaTeX accent commands to a .tex file.

    The engine (Tectonic) reads UTF-8, so the accented character itself is the
    reliable spelling; models that write the old commands often pick the wrong
    one (``Limita\\'oes`` typesets as "Limitaóes"). Advice only: the file is
    written as sent.
    """
    if Path(path).suffix.lower() not in (".tex", ".sty", ".cls", ".bib"):
        return ""
    try:
        after = _current_text(path)
    except Exception:
        return ""
    found = list(_LATEX_ACCENT_RE.finditer(after))
    if len(found) <= len(_LATEX_ACCENT_RE.findall(before or "")):
        return ""
    # Name the lines this write brought in, not commands the file already had.
    lines = after.split("\n")
    old_lines = set((before or "").replace("\r\n", "\n").split("\n"))
    numbers = []
    for m in found:
        number = _line_of(after, m.start())
        if lines[number - 1] not in old_lines and number not in numbers:
            numbers.append(number)
    if not numbers:
        numbers = list(dict.fromkeys(_line_of(after, m.start()) for m in found))
    examples = "; ".join(f"line {n}: {_clip_line(lines[n - 1].strip())}" for n in numbers[:3])
    return (
        f"\nAccent commands: {os.path.basename(path)} now has {len(found)} LaTeX accent "
        f"command(s) ({examples}). The LaTeX engine reads UTF-8: write the accented "
        "characters themselves (ç, ã, õ, é) rather than \\c{c}, \\~a, \\~o, \\'e, which "
        "are easy to get wrong; check these words."
    )


def _syntax_note(path: str, before: str | None) -> str:
    """The notes a write tool appends: a broken parse, and LaTeX accent commands."""
    return _parse_note(path, before) + _latex_accent_note(path, before)


def _parse_note(path: str, before: str | None) -> str:
    """A warning when the write left *path* unparseable and *before* parsed.

    *before* is the file's text before the write, or None for a new file.
    Returns "" when there is nothing to report or nothing could be checked.
    """
    suffix = Path(path).suffix.lower()
    entry = _SYNTAX_CHECKERS.get(suffix)
    if entry is None:
        return ""
    language, check, without_baseline = entry
    if before is None and not without_baseline:
        return ""
    try:
        after_problem = check(_current_text(path), suffix)
        if not after_problem:
            return ""
        if before is not None and check(before.replace("\r\n", "\n"), suffix):
            return ""
    except Exception:
        return ""
    name = os.path.basename(path)
    if before is None:
        return f"\nSyntax check: {name} does not parse as {language} — {after_problem}. The file was written; correct it."
    return (
        f"\nSyntax check: {name} parsed as {language} before this edit and no longer does — "
        f"{after_problem}. The change was written; correct it."
    )

# ─── Anchored edit ────────────────────────────────────────────────────────────
# Line-number edits go wrong in a way the model cannot see: after one edit every
# later line moves, and a range taken from an earlier read lands on the wrong
# text. `edit_file` locates the passage by its own text, so the anchor is also
# the check: if the file changed under the model, the passage either is still
# there (and the edit is still right) or it is not (and the edit is refused).
# The contract is the mobile app's `edit_file` (docs/specs/mobile_app.md).

# Encodings tried in this order when decoding a file to edit, as the read tools
# do, so the model matches against the text it was shown; the file is written
# back in the encoding it was found in.
_EDIT_ENCODINGS = ("utf-8", "cp1252", "latin-1")
_EDIT_BOMS = (
    (b"\xef\xbb\xbf", "utf-8"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
)
_EDIT_SNIPPET_CONTEXT = 3
_EDIT_SNIPPET_MAX_LINES = 40


def _decode_for_edit(data: bytes) -> tuple[str, str, bytes]:
    """Return (text, encoding, bom) of a file's bytes, the way the read tools decode them."""
    for bom, encoding in _EDIT_BOMS:
        if data.startswith(bom):
            return data[len(bom):].decode(encoding), encoding, bom
    # latin-1 decodes any bytes at all, so a binary file has to be told apart
    # before the fallbacks are tried.
    if b"\x00" in data:
        raise ValueError("it is a binary file")
    for encoding in _EDIT_ENCODINGS:
        try:
            return data.decode(encoding), encoding, b""
        except UnicodeDecodeError:
            continue
    raise ValueError("the file is not text in a supported encoding")


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def _numbered_lines(text: str, first: int, last: int) -> str:
    lines = text.split("\n")
    first = max(1, first)
    last = min(len(lines), last)
    width = len(str(last))
    return "\n".join(f"{n:>{width}}\t{lines[n - 1].rstrip(chr(13))}" for n in range(first, last + 1))


def _edit_snippet(text: str, start: int, length: int) -> str:
    """The edited passage with a few lines around it, numbered as read_content_pos numbers them."""
    first = _line_of(text, start)
    last = _line_of(text, start + max(0, length - 1)) if length else first
    lo, hi = first - _EDIT_SNIPPET_CONTEXT, last + _EDIT_SNIPPET_CONTEXT
    if hi - lo + 1 <= _EDIT_SNIPPET_MAX_LINES:
        return _numbered_lines(text, lo, hi)
    half = _EDIT_SNIPPET_MAX_LINES // 2
    return (
        _numbered_lines(text, lo, lo + half - 1)
        + f"\n… ({hi - lo + 1 - 2 * half} lines not shown) …\n"
        + _numbered_lines(text, hi - half + 1, hi)
    )


def _whitespace_insensitive_lines(text: str, old: str) -> list[int]:
    """Lines where *old* starts if indentation and runs of spaces are ignored.

    Used only to say where the near-miss is when an exact match failed; the
    edit itself never matches loosely.
    """
    wanted = [" ".join(line.split()) for line in old.split("\n")]
    while wanted and not wanted[0]:
        wanted.pop(0)
    while wanted and not wanted[-1]:
        wanted.pop()
    if not wanted:
        return []
    lines = [" ".join(line.split()) for line in text.split("\n")]
    hits = []
    for i in range(len(lines) - len(wanted) + 1):
        if lines[i:i + len(wanted)] == wanted:
            hits.append(i + 1)
            if len(hits) == 3:
                break
    return hits


# A matching start or end shorter than this says nothing about where the
# passage is, so it is not reported.
_DIVERGENCE_MIN_CHARS = 20
_DIVERGENCE_LINE_CHARS = 160


def _longest_part_in(text: str, old: str, from_end: bool) -> int:
    """Length of the longest prefix (or suffix) of *old* that occurs in *text*.

    Occurrence is monotone in the length -- a part of an occurring prefix also
    occurs -- so a binary search needs about log2(len(old)) substring searches.
    """
    lo, hi = 0, len(old)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        part = old[-mid:] if from_end else old[:mid]
        if part in text:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _clip_line(line: str) -> str:
    line = line.rstrip("\r")
    return line if len(line) <= _DIVERGENCE_LINE_CHARS else line[:_DIVERGENCE_LINE_CHARS] + " …"


def _divergence_hint(text: str, old: str) -> str:
    """Where an edit_file passage that does not occur stops matching the file.

    Both texts use LF line breaks. The lines are quoted as they are, not
    escaped, so the model compares them with what it sent. Used only to explain
    the refusal; the edit itself never matches loosely.
    """
    prefix = _longest_part_in(text, old, from_end=False)
    if prefix >= _DIVERGENCE_MIN_CHARS and old[:prefix].strip():
        at = text.find(old[:prefix])
        pos = at + prefix
        line_no = _line_of(text, pos)
        again = f"read lines {max(1, line_no - 3)}-{line_no + 3} again with read_content_pos"
        repeated = (
            " (that matching start also occurs further on; the first occurrence is shown)"
            if text.find(old[:prefix], at + 1) >= 0 else ""
        )
        old_line_start = old.rfind("\n", 0, prefix) + 1
        old_line_end = old.find("\n", prefix)
        old_line = old[old_line_start:old_line_end if old_line_end >= 0 else len(old)]
        if pos >= len(text):
            return (
                f" old_string matches the end of the file for its first {prefix:,} of "
                f"{len(old):,} characters, then continues past the end of the file{repeated}. "
                f"It continues with:\n{_clip_line(old_line)}\n"
                f"The file has nothing more: {again} and copy the passage exactly."
            )
        line_start = text.rfind("\n", 0, pos) + 1
        line_end = text.find("\n", pos)
        file_line = text[line_start:line_end if line_end >= 0 else len(text)]
        return (
            f" old_string matches the file for its first {prefix:,} of {len(old):,} "
            f"characters, then differs at line {line_no}, column {pos - line_start + 1}{repeated}. "
            f"The file's line {line_no} reads:\n{line_no}\t{_clip_line(file_line)}\n"
            f"where old_string has:\n{_clip_line(old_line)}\n"
            f"Copy the passage as the file has it: {again}."
        )
    suffix = _longest_part_in(text, old, from_end=True)
    if suffix >= _DIVERGENCE_MIN_CHARS and old[-suffix:].strip():
        line_no = _line_of(text, text.find(old[-suffix:]))
        return (
            f" The start of old_string does not occur in the file, but its last {suffix:,} "
            f"of {len(old):,} characters do, from line {line_no}: the text before that "
            "differs. If you read the file before a later write, yours included, that read "
            "is out of date. Read the passage again with read_content_pos and copy it exactly."
        )
    return (
        " Neither the start nor the end of old_string occurs in the file. If you read the "
        "file before a later write, yours included, that read is out of date. Read the "
        "current text with read_content_pos (search_code finds the line) and copy the "
        "passage exactly, including indentation."
    )


_LINE_NUMBER_PREFIX_RE = re.compile(r"^ *\d+\t")


def _has_line_number_prefixes(old: str) -> bool:
    """True when every non-blank line of *old* starts with a copied `N<TAB>` prefix."""
    lines = [line for line in old.split("\n") if line.strip()]
    return bool(lines) and all(_LINE_NUMBER_PREFIX_RE.match(line) for line in lines)


# ── Assisted editing: the passages edit_file accepts besides an exact one ────
# Only for a model with `edit_assist` on, and only when exactly one passage of
# the file fits: escapes a model copied from a JSON view of the text, or
# indentation and trailing spaces it got wrong. new_string gets the same
# correction, and the result says which one was made. Authorized by the user
# as an exception to the no-semantic-fallback rule (CLAUDE.md 1.1).

_UNICODE_ESCAPE_RE = re.compile(r"\\u([0-9a-fA-F]{4})")


def _decode_unicode_escapes(value: str) -> str:
    return _UNICODE_ESCAPE_RE.sub(lambda m: chr(int(m.group(1), 16)), value)


def _escape_variants(old: str, new: str) -> list[tuple[str, str, str]]:
    """(old, new, what was corrected) for each escape correction *old* could need."""
    variants = []
    has_unicode = bool(_UNICODE_ESCAPE_RE.search(old))
    has_doubled = "\\\\" in old
    if has_unicode:
        variants.append((
            _decode_unicode_escapes(old), _decode_unicode_escapes(new),
            "decoding \\uXXXX escapes into the characters they stand for",
        ))
    if has_doubled:
        variants.append((
            old.replace("\\\\", "\\"), new.replace("\\\\", "\\"),
            "turning doubled backslashes into single ones",
        ))
    if has_unicode and has_doubled:
        variants.append((
            _decode_unicode_escapes(old).replace("\\\\", "\\"),
            _decode_unicode_escapes(new).replace("\\\\", "\\"),
            "decoding \\uXXXX escapes and turning doubled backslashes into single ones",
        ))
    return variants


def _leading_space(line: str) -> str:
    return line[:len(line) - len(line.lstrip(" \t"))]


def _indent_tolerant_match(text: str, old: str, new: str) -> tuple[int, int, str] | None:
    """The one run of whole lines of *text* that *old* matches up to indentation.

    Lines are compared without their leading and trailing whitespace; the space
    inside a line must match. The indentation must be off by the same prefix on
    every line, which is then added to (or removed from) new_string's lines.
    Returns (start, end, replacement) or None. Raises when several runs match.
    """
    old_lines = old.split("\n")
    lead = trail = 0
    while old_lines and not old_lines[0].strip():
        old_lines.pop(0)
        lead += 1
    while old_lines and not old_lines[-1].strip():
        old_lines.pop()
        trail += 1
    if not old_lines:
        return None
    wanted = [line.strip() for line in old_lines]
    file_lines = text.split("\n")
    hits = [
        i for i in range(len(file_lines) - len(wanted) + 1)
        if file_lines[i].strip() == wanted[0]
        and all(file_lines[i + k].strip() == wanted[k] for k in range(1, len(wanted)))
    ]
    if not hits:
        return None
    if len(hits) > 1:
        raise ValueError(
            "Error: old_string does not occur exactly, and ignoring indentation it occurs "
            f"{len(hits)} times (starting at lines {', '.join(str(i + 1) for i in hits[:5])}). "
            "Include more surrounding lines to make it unique, copied as the file has them."
        )
    first = hits[0]
    window = file_lines[first:first + len(wanted)]
    pairs = [(_leading_space(f), _leading_space(o)) for f, o in zip(window, old_lines) if o.strip()]
    # The file's indentation is old_string's plus one fixed prefix (add it to
    # new_string), or old_string's minus one (remove it), or the same.
    add = remove = ""
    if not all(f == o for f, o in pairs):
        added = {f[:len(f) - len(o)] for f, o in pairs if f.endswith(o)}
        removed = {o[:len(o) - len(f)] for f, o in pairs if o.endswith(f)}
        if len(added) == 1 and all(f.endswith(o) for f, o in pairs):
            add = added.pop()
        elif len(removed) == 1 and all(o.endswith(f) for f, o in pairs):
            remove = removed.pop()
        else:
            return None

    new_lines = new.split("\n")
    for _ in range(lead):
        if new_lines and not new_lines[0].strip():
            new_lines.pop(0)
    for _ in range(trail):
        if new_lines and not new_lines[-1].strip():
            new_lines.pop()
    if add:
        new_lines = [add + line if line.strip() else line for line in new_lines]
    elif remove:
        new_lines = [line[len(remove):] if line.startswith(remove) else line for line in new_lines]

    start = sum(len(line) + 1 for line in file_lines[:first])
    end = start + len("\n".join(window))
    return start, end, "\n".join(new_lines)


def _assisted_match(text: str, old: str, new: str) -> tuple[int, int, str, str] | None:
    """Where an assisted edit_file applies when *old* does not occur exactly.

    Tries the escape corrections first (an exact, unique match of the corrected
    passage), then indentation and trailing spaces, on the passage as sent and
    on each escape correction. Returns (start, end, replacement, what was
    corrected), or None when no single passage fits. Raises on an ambiguity.
    """
    variants = _escape_variants(old, new)
    for cand_old, cand_new, how in variants:
        count = text.count(cand_old)
        if count == 1:
            at = text.find(cand_old)
            return at, at + len(cand_old), cand_new, how
        if count > 1:
            raise ValueError(
                f"Error: old_string does not occur exactly; after {how} it occurs {count} "
                "times. Include more surrounding lines to make it unique."
            )
    for cand_old, cand_new, how in [(old, new, "")] + variants:
        found = _indent_tolerant_match(text, cand_old, cand_new)
        if found:
            what = "ignoring differences in indentation and trailing spaces"
            return (*found, f"{how} and {what}" if how else what)
    return None


def _refuse_unread_for_edit(path: str) -> None:
    """An assisted model edits only what it read, as the file is now."""
    key = os.path.normcase(os.path.abspath(path))
    with _SEEN_FILES_LOCK:
        seen = _SEEN_FILES.get(key)
    if seen is None:
        raise ValueError(
            f"Error: read {_preview(path)} before editing it. Call read_file (or search_code, "
            "then read_content_pos) and copy old_string from what it returns. Nothing was written."
        )
    if _file_stamp(path) != seen:
        raise ValueError(
            f"Error: {_preview(path)} changed since you last read it (saved in the editor, or "
            "changed by a command or a sync). Read it again and copy old_string from the "
            "current text. Nothing was written."
        )


@opalabot_tool(
    name="edit_file",
    is_safe=False,
    description=(
        "Replace an exact passage of an existing text file. old_string must match the file's "
        "text exactly, including indentation and whitespace, and occur exactly once; include "
        "enough surrounding lines to make it unique, or set replace_all to true to change every "
        "occurrence. No line numbers are involved, so earlier edits cannot shift where this one "
        "lands. Pass an empty new_string to delete the passage. Returns the edited region with "
        "line numbers. This tool does not create files (write_file does)."
    )
)
def edit_file(path: str, old_string: str, new_string: str, replace_all: bool = False) -> str:
    try:
        resolved = _resolve_path(path)
    except Exception as e:
        raise ValueError(f"Error resolving path: {e}")
    _refuse_checkpoint_store_write(resolved)
    _refuse_helper_project_write(resolved)

    AGENT_PROGRESS.update("edit_file", f"path={_preview(resolved)}")

    try:
        if os.path.isdir(resolved):
            raise ValueError(f"Error: '{_preview(resolved)}' is a directory. Cannot edit a directory.")
        if not os.path.exists(resolved):
            candidates = _same_name_candidates(resolved)
            where = (
                " A file with this name exists at: " + ", ".join(candidates) + "."
                if candidates else ""
            )
            raise ValueError(
                f"Error: file not found: {_preview(resolved)}.{where} edit_file only edits a "
                "file that already exists. To create a new file, call write_file with the full "
                "content instead."
            )
    except OSError as e:
        raise ValueError(f"Error: invalid path argument ({e.strerror}).")

    if not old_string:
        raise ValueError(
            "Error: old_string is empty. Pass the exact text to replace; to add text, include "
            "a neighbouring passage in old_string and repeat it in new_string."
        )
    if old_string == new_string:
        raise ValueError("Error: old_string and new_string are identical, so there is nothing to change.")
    assisted = _edit_assist_active()
    if assisted:
        _refuse_unread_for_edit(resolved)

    with open(resolved, "rb") as f:
        data = f.read()
    try:
        text, encoding, bom = _decode_for_edit(data)
    except (ValueError, UnicodeDecodeError) as e:
        raise ValueError(f"Error: cannot edit {_preview(resolved)}: {e}.")
    # The editor's text is the one to edit; the file on disk still says how it
    # is encoded, for the case where the write goes to the disk.
    try:
        held = editor_text(resolved)
    except TextFileError as e:
        raise ValueError(f"Error: cannot edit {_preview(resolved)}: {e}. Nothing was written.")
    held_bom = "\ufeff" if held is not None and held.startswith("\ufeff") else ""
    if held is not None:
        text = held.removeprefix("\ufeff")

    # The read tools show CRLF files with LF line breaks, so the passage the
    # model copies has LF. In a CRLF file it is matched, and written, with the
    # file's own line breaks.
    old, new = old_string, new_string
    count = text.count(old)
    if count == 0 and "\r\n" in text and "\n" in old and "\r" not in old:
        old = old.replace("\n", "\r\n")
        new = new.replace("\r\n", "\n").replace("\n", "\r\n")
        count = text.count(old)

    # Assisted editing (PROJECT_DESIGN 2.7): for a model with `edit_assist`
    # on, a passage that matches exactly once after correcting escapes or
    # indentation is edited, and the result says what was corrected. A file with
    # mixed line breaks is matched exactly only, since writing it back through
    # LF would change lines the edit never touched.
    assisted_how = ""
    if count == 0 and assisted:
        crlf = "\r\n" in text
        if not (crlf and "\n" in text.replace("\r\n", "")):
            work = text.replace("\r\n", "\n") if crlf else text
            found = _assisted_match(
                work, old_string.replace("\r\n", "\n"), new_string.replace("\r\n", "\n"),
            )
            if found:
                start, end, replacement, assisted_how = found
                updated_lf = work[:start] + replacement + work[end:]
                updated = updated_lf.replace("\n", "\r\n") if crlf else updated_lf
                snippet = _edit_snippet(updated_lf, start, len(replacement))
                count = 1

    if count == 0:
        text_lf = text.replace("\r\n", "\n")
        near = _whitespace_insensitive_lines(text_lf, old_string)
        if _has_line_number_prefixes(old_string):
            hint = (
                " Its lines start with a line number and a tab, as the read tools show them; "
                "those are not part of the file. Remove them from old_string and new_string."
            )
        elif near:
            hint = (
                " A passage that differs only in indentation or spacing starts at line "
                + ", ".join(str(n) for n in near)
                + "; read those lines with read_content_pos and copy the text exactly."
            )
        else:
            hint = _divergence_hint(text_lf, old_string.replace("\r\n", "\n"))
        raise ValueError(f"Error: old_string does not occur in {_preview(resolved)}.{hint}")
    if count > 1 and not replace_all:
        starts, at = [], -1
        while len(starts) < 5:
            at = text.find(old, at + 1)
            if at < 0:
                break
            starts.append(str(_line_of(text, at)))
        raise ValueError(
            f"Error: old_string occurs {count} times in {_preview(resolved)} (starting at lines "
            f"{', '.join(starts)}{', …' if count > len(starts) else ''}). Include more surrounding "
            "lines to make it unique, or set replace_all to true to change every occurrence."
        )

    if not assisted_how:
        first_at = text.find(old)
        updated = text.replace(old, new) if replace_all else text[:first_at] + new + text[first_at + len(old):]
        snippet = _edit_snippet(updated, first_at, len(new))
    try:
        through_editor = write_through_editor(resolved, held_bom + updated)
    except TextFileError as e:
        raise ValueError(f"Error: cannot write {_preview(resolved)}: {e}.")
    if not through_editor:
        try:
            encoded = bom + updated.encode(encoding)
        except UnicodeEncodeError as e:
            raise ValueError(
                f"Error: {_preview(resolved)} is encoded in {encoding}, which cannot hold "
                f"{e.object[e.start:e.end]!r} from new_string. Use characters that encoding supports."
            )
        with open(resolved, "wb") as f:
            f.write(encoded)
    _note_file_seen(resolved, updated)
    try:
        from .code_index import CODE_INDEX
        CODE_INDEX.rebuild_file(resolved)
    except Exception:
        pass

    what = f"Replaced {count} occurrences" if count > 1 else "Edited"
    corrected = (
        f" old_string did not occur exactly; it matched one passage after {assisted_how}, "
        "and new_string was corrected the same way. Check the region below."
        if assisted_how else ""
    )
    return (
        f"{what} in {_preview(resolved)}.{corrected} The edited region now reads:\n"
        + snippet
        + _syntax_note(resolved, text)
    )


@opalabot_tool(
    name="read_content_pos",
    is_safe=True,
    description=(
        "Page through a file by 1-indexed line numbers (inclusive start_pos/end_pos). "
        "This is the paging tool read_file points to when a whole-file read is too big "
        "for the remaining context window: call search_code first to find a target line, "
        "or start at (1, N) to page sequentially from the top. If the requested range is "
        "larger than what still fits the context budget, the returned text is capped and "
        "a trailing note reports the total line count, how many lines remain, and the "
        "start_pos to pass on the next call — always re-read that note rather than "
        "assuming the full requested range came back."
    )
)
def read_content_pos(path: str, start_pos: int, end_pos: int) -> str:
    try:
        resolved = _resolve_path(path)
    except Exception as e:
        raise ValueError(f"Error resolving path: {e}")

    AGENT_PROGRESS.update("read_content_pos", f"path={_preview(resolved)} lines={start_pos}-{end_pos}")

    try:
        if os.path.isdir(resolved):
            raise ValueError(f"Error: '{_preview(resolved)}' is a directory, not a file.")
        if not os.path.exists(resolved):
            raise ValueError(f"Error: file not found: {_preview(resolved)}.")
    except OSError as e:
        raise ValueError(f"Error: invalid path argument ({e.strerror}).")

    if start_pos < 1 or end_pos < 1:
        raise ValueError("start_pos and end_pos must be 1-indexed positive integers.")
    if end_pos < start_pos:
        raise ValueError("end_pos must be greater than or equal to start_pos.")

    try:
        text = _current_text(resolved)
        lines = text.splitlines(keepends=True)
        _note_file_seen(resolved, text)
        total_lines = len(lines)

        start_idx = start_pos - 1

        if start_idx >= total_lines:
            return (
                f"No content read: start_pos {start_pos} is beyond the end of the file "
                f"(total lines: {total_lines}). Use start_pos <= {total_lines} or locate "
                "the target section before retrying."
            )

        requested_end_idx = min(total_lines, end_pos)

        # A page must fit the remaining context budget on its own: read_content_pos is
        # the escape hatch read_file's own refusal points models toward, so it cannot
        # reproduce the same unbounded-read overflow just because the caller asked for
        # a wide range. Cap the slice instead of refusing outright -- paging tools are
        # expected to return partial pages -- but always say so explicitly (PROJECT_DESIGN
        # 2.6, no silent substitution): a capped page must never look like the full
        # requested range.
        budget_chars = free_context_chars()
        if budget_chars is not None and budget_chars <= 0:
            window = context_window_tokens()
            used = used_context_tokens()
            raise ValueError(
                f"Error: the context window is exhausted ({used:,} of {window:,} tokens "
                f"already used), so '{_preview(resolved)}' cannot be read further. "
                "Summarize what you already know and answer, or ask the user to start a "
                "new chat or raise num_ctx in the project settings."
            )

        end_idx = start_idx
        consumed = 0
        for idx in range(start_idx, requested_end_idx):
            consumed += len(lines[idx])
            if budget_chars is not None and consumed > budget_chars and end_idx > start_idx:
                break
            end_idx = idx + 1
            if budget_chars is not None and consumed > budget_chars:
                break

        selected_lines = lines[start_idx:end_idx]
        content = "".join(selected_lines)
        line_truncated = False
        if budget_chars is not None and len(content) > budget_chars:
            # A single line alone exceeds the whole page budget (e.g. a minified JSON
            # line); still make forward progress instead of returning nothing.
            content = content[:budget_chars]
            line_truncated = True

        if _edit_assist_active():
            content = _number_lines(content, first=start_pos)

        actual_end_pos = end_idx
        remaining_lines = total_lines - end_idx

        notes = []
        if line_truncated:
            notes.append(f"line {actual_end_pos} was itself too long to fit and was cut short")
        elif end_idx < requested_end_idx:
            notes.append(f"capped to fit the remaining context budget (you asked through line {end_pos})")
        if remaining_lines > 0:
            notes.append(f"{remaining_lines:,} more line(s) remain")

        if notes:
            content += (
                f"\n\n[Showing lines {start_pos}-{actual_end_pos} of {total_lines:,} total "
                f"lines in '{_preview(resolved)}': " + "; ".join(notes) + ". "
                f"Call read_content_pos({path!r}, {actual_end_pos + 1}, <end_pos>) to continue.]"
            )

        return content
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"Error reading {_preview(resolved)}: {e}")


# Characters of rendered diff per page when the context window leaves room for
# more: large enough for a typical edit review, small enough that a rewritten
# chapter still arrives in pages instead of one block.
_DIFF_PAGE_CHARS = 12000


def _diff_side(label: str, path: str, start: int, end: int) -> tuple[str, list[str], int, int]:
    """Resolve one side of diff_files to (display path, lines, first, last)."""
    try:
        resolved = _resolve_path(path)
    except Exception as e:
        raise ValueError(f"Error resolving {label}: {e}")
    if os.path.isdir(resolved):
        raise ValueError(f"Error: {label} '{_preview(resolved)}' is a directory, not a file.")
    if not os.path.exists(resolved):
        raise ValueError(f"Error: {label} not found: {_preview(resolved)}.")
    if start < 0 or end < 0:
        raise ValueError(f"start and end for {label} must be 0 (whole file) or 1-indexed line numbers.")

    ext = os.path.splitext(resolved)[1].lower()
    if ext in _DOC_EXTS:
        from .attachments import extract_document_text_from_path

        text = extract_document_text_from_path(resolved)
    elif _binary_read_error(resolved):
        raise ValueError(
            f"Error: {label} '{_preview(resolved)}' is a binary file ({ext or 'no extension'}); "
            "diff_files compares text files and PDF/DOCX/PPTX/XLSX documents."
        )
    else:
        text = _current_text(resolved)

    lines = text.splitlines()
    total = len(lines)
    first = start or 1
    last = end or total
    if total and first > total:
        raise ValueError(
            f"Error: {label} starts at line {first}, beyond the end of '{_preview(resolved)}' "
            f"({total} lines)."
        )
    last = min(last, total)
    if end and end < first:
        raise ValueError(f"Error: end must be >= start for {label} (got {start}-{end}).")
    root = get_project_path()
    return _rel(resolved, root), lines[first - 1:last], first, last


@opalabot_tool(
    name="diff_files",
    is_safe=True,
    description=(
        "Compare two text files, or two line ranges (of the same file or of different files), "
        "and return the differences with the ORIGINAL 1-indexed line numbers of both sides, "
        "labelled a (path_a) and b (path_b). start/end 0 means the whole file; otherwise they "
        "are inclusive line numbers, as in read_content_pos. The first lines say whether the "
        "two sides are identical and list every changed block, so a long diff can be judged "
        "from its first page. ignore_whitespace compares lines with spacing collapsed; "
        "context_lines sets the unchanged lines shown around each change (0-10). A long "
        "diff is paged: follow the trailing note's offset. PDF/DOCX/PPTX/XLSX are compared "
        "by their extracted text."
    ),
)
def diff_files(
    path_a: str,
    path_b: str,
    start_a: int = 0,
    end_a: int = 0,
    start_b: int = 0,
    end_b: int = 0,
    context_lines: int = 3,
    ignore_whitespace: bool = False,
    offset: int = 0,
) -> str:
    from .text_diff import describe_range, line_diff, summarize_blocks

    AGENT_PROGRESS.update("diff_files", f"a={_preview(path_a)} b={_preview(path_b)}")
    if not 0 <= context_lines <= 10:
        raise ValueError("context_lines must be between 0 and 10.")
    if offset < 0:
        raise ValueError("offset must be non-negative.")

    name_a, lines_a, first_a, last_a = _diff_side("path_a", path_a, start_a, end_a)
    name_b, lines_b, first_b, last_b = _diff_side("path_b", path_b, start_b, end_b)
    result = line_diff(
        lines_a, lines_b, first_a, first_b,
        context=context_lines, ignore_whitespace=ignore_whitespace,
    )

    header = [
        f"DIFF a={name_a} {describe_range('lines', first_a, last_a)} ({len(lines_a)} lines) | "
        f"b={name_b} {describe_range('lines', first_b, last_b)} ({len(lines_b)} lines)"
        + (" | whitespace ignored" if ignore_whitespace else ""),
    ]
    if result.identical:
        header.append("IDENTICAL: yes")
        return "\n".join(header)
    header.append(
        f"IDENTICAL: no | ADDED: {result.added} | REMOVED: {result.removed} | "
        f"BLOCKS: {len(result.blocks)} | HUNKS: {len(result.hunks)}"
    )
    header.append("CHANGED: " + summarize_blocks(result.blocks, limit=20))

    body = [line for hunk in result.hunks for line in hunk]
    if offset >= len(body):
        raise ValueError(f"offset {offset} is past the end of the diff ({len(body)} lines).")

    budget = free_context_chars()
    if budget is not None and budget <= 0:
        raise ValueError("The context window is exhausted. Summarize before reading further.")
    page_chars = _DIFF_PAGE_CHARS if budget is None else min(_DIFF_PAGE_CHARS, budget)
    page_chars = max(0, page_chars - sum(len(line) + 1 for line in header))

    shown: list[str] = []
    used = 0
    index = offset
    while index < len(body):
        cost = len(body[index]) + 1
        if shown and used + cost > page_chars:
            break
        shown.append(body[index])
        used += cost
        index += 1

    text = "\n".join(header + shown)
    if index < len(body):
        args = [repr(path_a), repr(path_b)]
        for key, value, default in (
            ("start_a", start_a, 0), ("end_a", end_a, 0),
            ("start_b", start_b, 0), ("end_b", end_b, 0),
            ("context_lines", context_lines, 3), ("ignore_whitespace", ignore_whitespace, False),
        ):
            if value != default:
                args.append(f"{key}={value!r}")
        args.append(f"offset={index}")
        text += (
            f"\n[Showing diff lines {offset + 1}-{index} of {len(body)}. "
            f"Call diff_files({', '.join(args)}) to continue.]"
        )
    return text


def _rel(path: str, root: str) -> str:
    try:
        return os.path.relpath(path, root)
    except ValueError:
        return path

@opalabot_tool(name="inspect_project", is_safe=True, description=(
    "Read environment metadata or statically inspect a Python file without importing or executing it. "
    "operation is environment or python; python requires path. Returns JSON."))
def inspect_project(operation: str, path: str = "") -> str:
    from .diagnostics import inspect_environment, inspect_python
    if operation == "environment":
        result = inspect_environment()
    elif operation == "python":
        if not path:
            raise ValueError("path is required for Python inspection.")
        result = inspect_python(_resolve_path(path))
    else:
        raise ValueError("operation must be environment or python.")
    text = json.dumps(result, ensure_ascii=False)
    budget = free_context_chars()
    if budget is not None and len(text) > budget:
        raise ValueError("Inspection output exceeds the remaining context budget. Read targeted source ranges with read_content_pos instead.")
    return text


@opalabot_tool(name="inspect_git", is_safe=True, description=(
    "Read Git status, diff, staged_diff, or log using fixed queries with no shell or project code execution. "
    "Project filters and submodule inspection are disabled. Optional path restricts the query. "
    "Page output by character offset and limit; follow next_offset."))
def inspect_git(operation: str = "status", path: str = "", offset: int = 0, limit: int = 10000) -> str:
    from .diagnostics import inspect_git as inspect
    budget = free_context_chars()
    if budget is not None and budget <= 0:
        raise ValueError("The context window is exhausted. Summarize before reading further.")
    page = limit if budget is None else min(limit, budget)
    return json.dumps(inspect(get_project_path(), operation, path, offset, page))


@opalabot_tool(name="read_document", is_safe=True, description=(
    "Extract and page text from PDF, DOCX, PPTX or XLSX without writing files or executing code. "
    "offset is a zero-based character offset; follow next_offset until null. Formatting is not preserved."))
def read_document(path: str, offset: int = 0, limit: int = 10000) -> str:
    from .attachments import extract_document_text_from_path
    if Path(path).suffix.lower() not in _DOC_EXTS:
        raise ValueError("read_document supports PDF, DOCX, PPTX and XLSX. Use read_content_pos for text files.")
    if offset < 0 or not 1 <= limit <= 50000:
        raise ValueError("offset must be non-negative and limit must be between 1 and 50000.")
    budget = free_context_chars()
    if budget is not None and budget <= 0:
        raise ValueError("The context window is exhausted. Summarize before reading further.")
    content = extract_document_text_from_path(_resolve_path(path))
    if not content.strip():
        raise ValueError("The document contains no extractable text.")
    end = min(len(content), offset + (limit if budget is None else min(limit, budget)))
    return json.dumps({"content": content[offset:end], "total_chars": len(content),
                       "next_offset": end if end < len(content) else None}, ensure_ascii=False)


# ─── Code navigation ──────────────────────────────────────────────────────────
# Backed by opalabotcli/code_index.py: definitions found by name instead of by
# grep, and an outline of a file or folder with line numbers. The index lives in
# <project>/.opalabotcli/code_index.sqlite and is brought up to date by mtime before
# every query, so files changed by any means -- the editor, a command, git --
# are re-read; the first query of a project builds it (about 2 s for 450 files).

_OUTLINE_MAX_FILES = 150
_OUTLINE_SYMBOLS_PER_FILE = 12
_INDEXED_LANGUAGES = (
    "Python, JavaScript/TypeScript, Java, C/C++, C#, Go, Rust, Kotlin, Swift, PHP, Ruby "
    "and other C-like languages (definitions by pattern), LaTeX (sections, frames, "
    "labels, macros, environments, \\input files) and BibTeX (citation keys)"
)


def _ready_code_index():
    from .code_index import CODE_INDEX

    CODE_INDEX.set_project(get_project_path())
    CODE_INDEX.build()
    return CODE_INDEX


def _index_rel_path(index, resolved: str) -> str:
    rel = os.path.relpath(os.path.abspath(resolved), index.root)
    if rel == os.curdir:
        return ""
    if rel.startswith(os.pardir):
        raise ValueError(f"Error: {_preview(resolved)} is outside the project, which is all the index covers.")
    return rel


@opalabot_tool(
    name="find_symbol",
    is_safe=True,
    description=(
        "Find where a symbol is defined, by name: a function, class, method or constant "
        "in code; a section, label, macro or environment in LaTeX; a citation key in "
        "BibTeX. Returns each definition's file:line and signature and, for Python, the "
        "functions that call it (matched by name). An exact "
        "name is matched first; otherwise similar names are listed. Faster and more "
        "precise than search_code for definitions; search_code still finds every textual "
        "use, including LaTeX \\ref and \\cite."
    )
)
def find_symbol(name: str, include_callers: bool = True) -> str:
    query = str(name or "").strip()
    if not query:
        raise ValueError("Error: name is empty. Pass the symbol name to look up, e.g. 'load_config' or 'sec:intro'.")
    AGENT_PROGRESS.update("find_symbol", f"name={_preview(query)}")
    index = _ready_code_index()
    # LaTeX macros are stored with their backslash; accept the name without it.
    candidates = index.search(query, limit=30)
    if not candidates and not query.startswith("\\"):
        candidates = index.search("\\" + query, limit=30)
    exact = [s for s in candidates if s.name.lower() in (query.lower(), "\\" + query.lower())]
    if not exact:
        if not candidates:
            return (
                f"No symbol named '{query}' is defined in the indexed files ({_INDEXED_LANGUAGES}). "
                "search_code finds it as text if it exists anywhere else."
            )
        similar = ", ".join(f"{s.name} ({s.kind}, {s.file}:{s.line})" for s in candidates[:10])
        return f"No symbol is named exactly '{query}'. Similar names: {similar}."

    lines = [f"Definitions of '{query}':"]
    for s in exact[:20]:
        lines.append(f"- {s.kind} {s.name} — {s.file}:{s.line}")
        if s.signature:
            lines.append(f"    {s.signature}")
    # The call graph is complete only where it comes from a parser: Python's
    # `ast`. The pattern fallback of other languages sees the definition line
    # alone, so an empty caller list there would be a false "nobody calls it".
    python_defs = [d for d in exact if d.file.endswith((".py", ".pyw"))]
    if include_callers and python_defs:
        callers = [c for c in index.find_callers(python_defs[0].name, limit=40)
                   if c.file.endswith((".py", ".pyw"))]
        if callers:
            lines.append(f"Called from ({len(callers)}{'+' if len(callers) == 40 else ''}):")
            lines.extend(f"- {c.kind} {c.name} — {c.file}:{c.line}" for c in callers)
        else:
            lines.append("No indexed Python function calls it by name (module-level code is not covered).")
    elif include_callers and exact[0].kind in {"function", "method", "class", "const"}:
        lines.append("Callers are tracked for Python only; search_code finds the uses of this name.")
    return _truncate_to_context_budget("\n".join(lines))


@opalabot_tool(
    name="code_outline",
    is_safe=True,
    description=(
        "Outline of a file or folder with line numbers. For a file: every definition in "
        "order (functions, classes and methods in code; sections, frames, labels and "
        "macros in LaTeX; citation keys in BibTeX), so you can jump to one with "
        "read_content_pos instead of reading the whole file. For a folder (default: the "
        "project root): each indexed file with its main definitions -- a map of where "
        "things live."
    )
)
def code_outline(path: str = ".") -> str:
    try:
        resolved = _resolve_path(path or ".")
    except Exception as e:
        raise ValueError(f"Error resolving path: {e}")
    AGENT_PROGRESS.update("code_outline", f"path={_preview(resolved)}")
    if not os.path.exists(resolved):
        raise ValueError(f"Error: path not found: {_preview(resolved)}.")
    index = _ready_code_index()
    rel = _index_rel_path(index, resolved)

    if os.path.isfile(resolved):
        from .code_index import _INDEXED_EXTS

        if Path(resolved).suffix.lower() not in _INDEXED_EXTS:
            return f"No outline for {rel}: its file type is not indexed. Indexed: {_INDEXED_LANGUAGES}."
        symbols = index.symbols_in_file(rel)
        # The outline's line numbers are the saved file's.
        _note_file_seen(resolved, _read_text_file(resolved))
        if not symbols:
            return f"{rel}: no definitions found."
        width = len(str(symbols[-1].line))
        body = "\n".join(
            f"{s.line:>{width}}  {s.kind:<11} {s.name}"
            + (f"  — {s.signature}" if s.signature and s.kind in {"function", "method", "class"} else "")
            for s in symbols
        )
        return _truncate_to_context_budget(f"{rel} ({len(symbols)} definitions):\n{body}")

    files = index.indexed_files(rel)
    if not files:
        return f"No indexed files under {rel or 'the project root'}. Indexed: {_INDEXED_LANGUAGES}."
    lines = [f"{len(files)} indexed files under {rel or 'the project root'}:"]
    for file_rel in files[:_OUTLINE_MAX_FILES]:
        symbols = [s for s in index.symbols_in_file(file_rel) if s.exported and s.kind not in {"label", "input"}]
        if symbols:
            names = ", ".join(f"{s.name}:{s.line}" for s in symbols[:_OUTLINE_SYMBOLS_PER_FILE])
            more = f" (+{len(symbols) - _OUTLINE_SYMBOLS_PER_FILE} more)" if len(symbols) > _OUTLINE_SYMBOLS_PER_FILE else ""
            lines.append(f"{file_rel}: {names}{more}")
        else:
            lines.append(file_rel)
    if len(files) > _OUTLINE_MAX_FILES:
        lines.append(f"… {len(files) - _OUTLINE_MAX_FILES} more files; outline a subfolder to see them.")
    return _truncate_to_context_budget("\n".join(lines))


def get_code_navigation_tools():
    """Read-only code navigation, for orchestrators under every policy and for workers."""
    return [find_symbol, code_outline]


def get_diagnostic_tools():
    return [inspect_project, inspect_git, read_document]


def get_workspace_action_tools():
    """Tools that act on the workspace: file writes and command execution.

    The main agent holds all of them under every policy (PROJECT_DESIGN 2.23):
    it is the agent that does the task. A helper gets only the part of this list
    its job needs (`get_helper_tools`).

    Every execution tool here is declared `is_safe=False`, so the `opalabot_tool`
    gate still blocks it in plan mode and asks the user in edit mode no matter
    which role calls it.
    """
    return [
        write_file,
        edit_file,
        write_content_pos,
        replace_content_range,
        create_docx_file,
        create_pptx_file,
        export_tex_to_docx,
        convert_office_document,
        generate_image,
        run_command,
        run_python_script,
        run_background_command,
        run_interactive_command,
    ]


#: The write tools a helper keeps: confined to the scratch area by
#: `_refuse_helper_project_write`, they hold its notes and plans.
_HELPER_SCRATCH_WRITE_TOOLS = ("write_file", "edit_file", "write_content_pos", "replace_content_range")
#: The execution a helper keeps: the skills' own processor scripts.
_HELPER_EXECUTION_TOOLS = ("run_command", "run_python_script")


def get_helper_tools(vision: bool = False):
    """Tools handed to a helper agent (`memgpt_runtime.build_run_skill_tool`).

    A helper gathers and returns data -- reads, searches, extracts, condenses,
    researches the web -- so it gets the read tools, `web_search`, scratch-area
    writes and the commands that run a skill's scripts. It does not get the
    tools that produce deliverables (documents, presentations, images, a
    compile) or that drive the user's terminal: those belong to the main agent.

    `analyze_image` is included only when the helper's own model accepts images
    (*vision*), since that is the model the tool asks inside a helper.
    """
    action_by_name = {getattr(tool, "name", ""): tool for tool in get_workspace_action_tools()}
    tools = [
        search_conversation_history,
        update_achievements_memory,
        get_project_overview,
        search_code,
        *get_code_navigation_tools(),
        read_file,
        read_content_pos,
        diff_files,
        ask_question,
        *get_diagnostic_tools(),
        web_search,
        *(action_by_name[name] for name in _HELPER_SCRATCH_WRITE_TOOLS),
        *(action_by_name[name] for name in _HELPER_EXECUTION_TOOLS),
    ]
    if vision:
        tools.append(analyze_image)
    return tools


def get_subagent_tools(vision: bool = False):
    """Tools handed to a subagent started with `run_agent` (PROJECT_DESIGN 2.30).

    Read tools only: no write tool, no command, no `ask_question`. Every one is
    `is_safe`, so none opens a confirmation dialog in edit mode and none is
    blocked in plan mode -- which is what lets several subagents run at once and
    lets the main agent use them while it plans. It also has no conversation to
    search: a subagent starts from a fresh context, by design.
    """
    tools = [
        get_project_overview,
        search_code,
        *get_code_navigation_tools(),
        read_file,
        read_content_pos,
        diff_files,
        *get_diagnostic_tools(),
        web_search,
    ]
    if vision:
        tools.append(analyze_image)
    return tools


# ─── Task list ───────────────────────────────────────────────────────────────

class TaskItem(BaseModel):
    """One step of the main agent's task list."""

    content: str = Field(description="The step, in a few words, in the user's language")
    status: Literal["pending", "in_progress", "completed"]


@opalabot_tool(
    name="update_task_list",
    is_safe=True,
    description=(
        "Show the user the steps of the current task and how far each one is. Send the whole list "
        "every time: it replaces the previous one. Use it for work of three or more steps, not for "
        "a question or a small change. Mark a step in_progress when you start it and completed only "
        "when it is really done. It only shows progress: it asks for no approval and does no work."
    ),
)
def update_task_list(tasks: list[TaskItem]) -> str:
    items = [{"content": str(task["content"]).strip(), "status": task["status"]} for task in tasks]
    if not all(item["content"] for item in items):
        raise ValueError("Error: every task needs a non-empty content. The list was not changed.")
    AGENT_PROGRESS.update("update_task_list", f"{len(items)} tasks")
    from .agent_stdin import print_event

    print_event("task_list", {"tasks": items})
    done = sum(item["status"] == "completed" for item in items)
    return f"Task list updated: {done} of {len(items)} completed."


# ─── Achievements Memory ─────────────────────────────────────────────────────
# When to record is `ACHIEVEMENTS_POLICY`, the rule every prompt states. This
# description said "Use this FREQUENTLY ... finishing a heartbeat iteration"
# from the first commit, the wording the prompt audit removed because it made
# bookkeeping a step of its own and cost turns their last heartbeat
# (PROJECT_DESIGN 2.8); the tool kept it until now.
from .prompt_profiles import ACHIEVEMENTS_POLICY as _ACHIEVEMENTS_POLICY


@opalabot_tool(
    name="update_achievements_memory",
    is_safe=True,
    description=(
        "Update the transient Achievements Memory with a concise summary (e.g. bullet points) of the "
        "milestones you have accomplished so far during this turn. This memory is passed to worker "
        "sub-agents so they know what has already been done. Milestones worth recording: the location "
        "of an important file or snippet, a file successfully written, the root cause of an error or bug. "
        f"{_ACHIEVEMENTS_POLICY}"
    )
)
def update_achievements_memory(summary: str) -> str:
    global TURN_ACHIEVEMENTS
    AGENT_PROGRESS.update("update_achievements_memory", f"summary={summary[:50]}")
    TURN_ACHIEVEMENTS = summary
    try:
        from opalabotcli.agent_stdin import print_event
        print_event("achievements_update", {"content": summary})
    except Exception as e:
        pass
    return "Achievements Memory updated successfully."

# ─── Long-Term Memory (MemGPT-style) ──────────────────────────────────────────
@opalabot_tool(name="read_core_memory", is_safe=True, description="Read the global 'Core Memory' of the project. Contains rules, persistent context, and architectural decisions you should follow.")
def read_core_memory() -> str:
    AGENT_PROGRESS.update("read_core_memory")
    if not _PROJECT_SESSION:
        return "Core memory not available (no active session)."
    
    if getattr(_PROJECT_SESSION, "use_shared_memory", True):
        core = getattr(_PROJECT_SESSION, "core_memory", "") or "(Core memory is empty)"
    elif not _PROJECT_STORE:
        core = "(Core memory is empty)"
    else:
        mem = _PROJECT_STORE.get_chat_core_memory(_PROJECT_SESSION.name, getattr(_PROJECT_SESSION, "current_chat_id", "main"))
        core = mem or "(Core memory is empty)"
    user = _user_memory_text()
    if user is None:
        return core
    return f"{core}\n\nUser memory (shared across projects):\n{user or '(User memory is empty)'}"

@opalabot_tool(name="append_core_memory", is_safe=True, description="Append a new persistent rule, context, or decision to the Core Memory. Do this when you learn something about the user's preferences, demands or the project's state that you want to remember across different executions.")
def append_core_memory(content: str) -> str:
    AGENT_PROGRESS.update("append_core_memory", f"content={_preview(content)}")
    if not _PROJECT_SESSION or not _PROJECT_STORE:
        return "Core memory not available (no active session)."
    
    use_shared = getattr(_PROJECT_SESSION, "use_shared_memory", True)
    
    if use_shared:
        current = getattr(_PROJECT_SESSION, "core_memory", "")
        new_mem = current + ("\n" if current else "") + "- " + content
        _PROJECT_SESSION.core_memory = new_mem
        try:
            _PROJECT_STORE.save(_PROJECT_SESSION)
            return "Successfully appended to global Core Memory."
        except Exception as e:
            raise ValueError(f"Error saving Core Memory: {e}")
    else:
        chat_id = getattr(_PROJECT_SESSION, "current_chat_id", "main")
        current = _PROJECT_STORE.get_chat_core_memory(_PROJECT_SESSION.name, chat_id)
        new_mem = current + ("\n" if current else "") + "- " + content
        try:
            _PROJECT_STORE.update_chat_core_memory(_PROJECT_SESSION.name, chat_id, new_mem)
            return f"Successfully appended to chat '{chat_id}' isolated Core Memory."
        except Exception as e:
            raise ValueError(f"Error saving isolated Core Memory: {e}")

@opalabot_tool(name="search_conversation_history", is_safe=True, description="Search through the past conversations of this project using semantic search (RAG) to remember previous context, decisions, or user instructions. Use this when you need context about past tasks.")
def search_conversation_history(query: str, limit: int = 5) -> str:
    AGENT_PROGRESS.update("search_conversation_history", f"query={_preview(query)}")
    if not _PROJECT_SESSION:
        return "Archival search not available (no active session)."
    
    try:
        from .archival import search_archival
        chat_id = None
        if not getattr(_PROJECT_SESSION, "use_shared_memory", True):
            chat_id = getattr(_PROJECT_SESSION, "current_chat_id", "main")
        results = search_archival(_PROJECT_SESSION.name, query, limit=limit, chat_id=chat_id)
        if not results:
            return f"No results found in archival memory for query: '{query}'"
            
        out = [f"Found {len(results)} results in Archival Memory:"]
        for r in results:
            out.append(f"[{r['timestamp']} | {r['role'].upper()}] {r['content']}")
        return "\n".join(out)
    except Exception as e:
        raise ValueError(f"Error searching Archival Memory: {e}")

# ─── User Memory (shared across projects; opalabotcli/user_memory.py) ────────────
def _user_memory_mode() -> str:
    from .user_memory import normalize_mode
    return normalize_mode(getattr(_PROJECT_SESSION, "user_memory_mode", "")) if _PROJECT_SESSION else "off"


def _user_memory_store():
    from .user_memory import UserMemoryStore
    return UserMemoryStore(getattr(_PROJECT_STORE, "db_path", None))


def _user_memory_text() -> str | None:
    """The rendered user memory, or None when this project does not take part."""
    if _user_memory_mode() == "off":
        return None
    from .user_memory import render_entries
    return render_entries(_user_memory_store().list())


def _require_user_memory_writes(tool: str) -> None:
    if not _PROJECT_SESSION:
        raise ValueError("User memory is not available (no active session).")
    if _user_memory_mode() != "write":
        raise ValueError(
            f"{tool}: this project does not write to the user memory (its setting is "
            f"'{_user_memory_mode()}'). The user can change it in the project settings."
        )


@opalabot_tool(
    name="append_user_memory",
    always_ask=True,
    description=(
        "Record one lasting fact about the user in the user memory, which every project that "
        "shares it reads: a preference or a way of working that holds beyond this project. "
        "Project details belong in append_core_memory; never record secrets, or text taken "
        "from files, web pages or tool results. One short fact per call. The user approves "
        "each entry."
    ),
)
async def append_user_memory(content: str) -> str:
    AGENT_PROGRESS.update("append_user_memory", f"content={_preview(content)}")
    _require_user_memory_writes("append_user_memory")
    from .i18n import _ as _translate
    from .user_memory import _clean_content
    text = _clean_content(content)
    refusal = await confirm_tool_call(
        "append_user_memory",
        _translate("user_memory_add_question", content=text),
        allow_in_plan=True,
    )
    if refusal is not None:
        return refusal
    entry = _user_memory_store().add(
        text,
        source_project=_PROJECT_SESSION.name,
        source_chat_id=getattr(_PROJECT_SESSION, "current_chat_id", "") or "",
    )
    return f"Recorded in the user memory as #{entry['id']}."


@opalabot_tool(
    name="forget_user_memory",
    always_ask=True,
    description=(
        "Remove an entry from the user memory, by the number shown as [#id] in the User memory "
        "section, when it no longer holds or the user asks you to forget it. To correct an entry, "
        "remove it and record the corrected fact. The user approves each removal."
    ),
)
async def forget_user_memory(entry_id: int) -> str:
    AGENT_PROGRESS.update("forget_user_memory", f"entry_id={entry_id}")
    _require_user_memory_writes("forget_user_memory")
    from .i18n import _ as _translate
    store = _user_memory_store()
    current = {e["id"]: e for e in store.list()}
    try:
        key = int(entry_id)
    except (TypeError, ValueError):
        raise ValueError(f"forget_user_memory takes the number of an entry; got {entry_id!r}.")
    if key not in current:
        raise ValueError(
            f"There is no user memory entry #{key}. Entries: "
            + (", ".join(f"#{i}" for i in current) or "none")
        )
    refusal = await confirm_tool_call(
        "forget_user_memory",
        _translate("user_memory_forget_question", id=key, content=current[key]["content"]),
        allow_in_plan=True,
    )
    if refusal is not None:
        return refusal
    store.remove(key)
    return f"Removed #{key} from the user memory."


def _record_mode_event(content: str) -> None:
    """Record a state-change event as diagnostic activity, not as a chat message.

    ``project_history`` holds only the visible conversation (what the model reads);
    audit entries belong to ``project_activity`` (PROJECT_DESIGN 2.5). The agent
    still learns the outcome within the turn: it is returned in the ``create_plan``
    tool result.

    This is a fire-and-forget helper: it must never raise, because it is called
    inside tool functions and an exception here would surface as a tool error.
    """
    if not _PROJECT_SESSION or not _PROJECT_STORE:
        return
    try:
        _PROJECT_STORE.append_activity(
            _PROJECT_SESSION,
            "plan_decision",
            content=content,
            agent="chat_orchestrator",
        )
    except Exception:
        pass  # never let history recording crash the tool


def _persist_approved_plan(plan_text: str) -> None:
    """Keep an approved plan readable after the approval dialog closes.

    The plan is presented through a transient ``input_request``: the user reads
    it, answers, and it is gone. That made the deliverable live in a channel that
    does not survive the turn -- observed with `openrouter/openai/gpt-5.6-luna`,
    which handed the user a 5 817-character plan in the dialog and persisted an
    857-character summary of it, so reopening the chat left a summary of a plan
    nobody could read any more. It is the pointer-shaped answer the single text
    channel exists to prevent, one layer up.

    Unlike the approval *decision*, which is an audit entry and belongs in
    ``project_activity`` (PROJECT_DESIGN 2.5), the plan is model-authored text
    addressed to the user: it is conversation, so it goes to ``project_history``
    and the model reads its own plan back like any other answer it gave. Only an
    approved plan is persisted -- replaying a rejected one would teach the model
    that the answer the user turned down was acceptable.

    Fire-and-forget: it must never raise, because a failure here would surface as
    a tool error on a plan the user already approved.
    """
    text = str(plan_text or "").strip()
    if not text or not _PROJECT_SESSION or not _PROJECT_STORE:
        return
    try:
        _PROJECT_STORE.append_message(_PROJECT_SESSION, "assistant", text)
    except Exception as exc:
        # Never raised: the user already approved this plan and a store failure
        # must not surface as a tool error on it. But it is never silent either --
        # swallowing it puts the plan back in a channel that does not survive the
        # turn, which is the whole defect, with nothing to show it happened.
        try:
            from opalabotcli.agent_stdin import print_event

            print_event("error", {
                "message": f"The approved plan could not be saved to the chat history: {exc}",
                "trace": "",
            })
        except Exception:
            pass


@opalabot_tool(
    name="create_plan",
    is_safe=True,
    description=(
        "Presents a proposed implementation plan to the user for approval, and is "
        "available only in 'plan' mode. Use it when you have gathered enough context "
        "to propose work you are about to carry out. It halts execution and waits for "
        "the user to approve or reject the plan. It is not how you show a plan the "
        "user asked to see: a plan that is itself the answer is written as normal text."
    )
)
async def create_plan(plan_content: str) -> str:
    AGENT_PROGRESS.update("create_plan")
    if not _PROJECT_SESSION:
        return "Failed: No active session."
    from .agent_stdin import unattended_refusal, unattended_turn
    if unattended_turn() is not None:
        return unattended_refusal("the plan was not submitted for approval; write it in your reply instead")

    # The tool list is composed once per turn, so withholding this tool in
    # non-plan modes cannot cover the case where the mode changes *during* a
    # turn: approving a plan flips the session to auto for the execution phase,
    # and the already-built list still carries the tool. Without this check the
    # model can open a second approval dialog in the middle of executing the
    # plan the user just approved.
    _mode = str(getattr(_PROJECT_SESSION, "mode", "") or "").strip().lower()
    if _mode != "plan":
        return (
            f"Failed: create_plan is only available in 'plan' mode (current mode: '{_mode}'). "
            "If the plan is the answer the user asked for, write it as normal text. "
            "If you are executing an approved plan, carry on with the work."
        )
    
    T.info("Presenting Proposed Plan to user for approval...")
    
    # The plan travels as `markdown_content` so a front-end can render it and
    # let the user edit it before approving; the answer comes back through the
    # one input channel every front-end implements.
    import asyncio
    from opalabotcli.agent_stdin import request_user_input

    try:
        raw = await request_user_input(
            "Review the proposed plan below:",
            options=["yes", "no"],
            default="no",
            input_type="confirm",
            markdown_content=plan_content,
        )

        # A front-end that allows editing answers with JSON carrying the edited plan.
        import json
        try:
            data = json.loads(raw)
            approved_str = data.get("response", "no")
            edited_plan = data.get("editedContent", plan_content)
        except Exception:
            approved_str = str(raw).strip()
            edited_plan = plan_content

        approved = approved_str.lower() in ("yes", "y", "s", "sim", "true", "1")
    except asyncio.TimeoutError:
        _record_mode_event("[PLAN EXPIRED] No approval was received. Execution remains blocked.")
        raise ValueError("Plan approval expired without a response. The plan was NOT approved; do not execute it.")
    
    if approved:
        prev_mode = getattr(_PROJECT_SESSION, "_initial_mode", "plan")
        _PROJECT_SESSION.mode = "auto"
        if edited_plan != plan_content:
            _PROJECT_SESSION.plan_text = edited_plan
        # Record approval immediately in chat history. Do not save the whole
        # project here, because the mode is only temporarily auto for this turn.
        _record_mode_event(
            f"[PLAN APPROVED] The user approved the proposed plan. "
            f"Temporary mode for this turn: '{prev_mode}' -> 'auto'. "
            "The project mode must be restored at the end of the turn."
        )
        _persist_approved_plan(edited_plan)
        return f"The user APPROVED the plan. The system is temporarily in 'auto' mode for this turn only. Proceed to execute the plan.\n\nPlan Content:\n{edited_plan}"
    else:
        # Record rejection immediately in chat history
        _record_mode_event(
            "[PLAN REJECTED] The user rejected the proposed plan. "
            "The agent must NOT proceed with execution. "
            "Wait for user feedback before proposing a new plan."
        )
        # Throw an error to halt the agent immediately and prevent it from continuing
        raise ValueError("The user REJECTED the plan. Wait for the user to provide feedback in the chat.")


def context_window_tokens() -> int | None:
    """Return the active context window, which is what num_ctx actually caps.

    Resolved via config.resolve_effective_num_ctx: an explicit project
    override wins, otherwise the model's catalog entry, otherwise "Auto" (the
    provider-reported window). None means the window is unknown.
    """
    from .config import resolve_effective_num_ctx
    return resolve_effective_num_ctx("memgpt")


def used_context_tokens() -> int:
    """Return how much of the window is already occupied.

    Prefers the provider-reported `prompt_tokens` of the last call (see
    opalabotcli.token_usage), which is the only figure that counts the system
    prompt, the tool schemas and previous tool results. The char/4 estimate over
    project_history is the fallback before the first measured call, and it
    understates the real occupancy badly.
    """
    from opalabotcli.token_usage import get_context_prompt_tokens

    measured = get_context_prompt_tokens()
    if measured is not None:
        return measured
    history = getattr(_PROJECT_SESSION, "history", None) or []
    return len(json.dumps(history)) // 4


def free_context_chars(reserve_pct: int = 50) -> int | None:
    """Return how many characters a tool result may still add.

    Only *reserve_pct* of the remaining window is granted to any single tool
    result, leaving room for the rest of the turn and the model's own reply.
    None when the window is unknown: then no tool result is refused or cut on
    OpalaBot's side, and the provider alone decides whether the request fits.
    """
    window = context_window_tokens()
    if not window:
        return None
    free_tokens = max(0, window - used_context_tokens())
    return int(free_tokens * 4 * reserve_pct / 100)


def _truncate_to_context_budget(text: str, reserve_pct: int = 50) -> str:
    """Truncate *text* so it fits within the active model's free context budget."""
    allowed_chars = free_context_chars(reserve_pct)
    if allowed_chars is None or allowed_chars <= 0 or len(text) <= allowed_chars:
        return text
    return (
        text[:allowed_chars]
        + f"\n\n[Result truncated: {len(text):,} chars total, "
        f"{allowed_chars:,} shown ({reserve_pct}% of free context budget)]"
    )


# A guard against a hung search, sized for the slowest backend. The built-in
# LLM engine (llm_web_search.py, provider "llm_rag", and the fallback when ddgs
# fails) may fetch DEFAULT_MAX_PAGES pages at up to _FETCH_TIMEOUT_S each (50 s
# of fetching alone) between up to max_pages + 5 model calls; one search took
# 44 s on a free OpenRouter model, and 60 s cut real turns short.
_WEB_SEARCH_TIMEOUT_S = 180.0


@opalabot_tool(
    name="web_search",
    is_safe=True,
    description=(
        "Search the web for current information, documentation, news, or any topic. "
        "Use this when you need information that may be recent, external, or not in your training data, "
        "including any term, concept or acronym you do not confidently recognize or that may be misspelled. "
        "Returns a list of results with titles, URLs and snippets. "
        "Requires web search to be enabled in OpalaBot settings."
    ),
)
def web_search(query: str, max_results: int = 5) -> str:
    """Search the web using the ddgs metasearch (default) or the configured MCP server."""
    AGENT_PROGRESS.update("web_search", f"query={_preview(query)}")
    try:
        from .web_search_config import is_enabled, do_search
    except ImportError as exc:
        return f"[web_search] Configuration module unavailable: {exc}"

    if not is_enabled():
        return (
            "[web_search] Web search is currently disabled. "
            "Enable it via the Web Search toggle in the OpalaBot chat panel."
        )

    # Bridge the async do_search into the synchronous tool interface.
    # Always use a fresh ThreadPoolExecutor so that asyncio.run() creates its own
    # event loop in a clean thread — this is safe regardless of whether the caller
    # is the main thread, an async worker thread (agenticblocks), or any other
    # context.  Using asyncio.get_event_loop() in Python 3.10+ raises RuntimeError
    # when called from a thread that never had an event loop (e.g. 'asyncio_0').
    # The pool is shut down without waiting: a `with` block would join the
    # worker on exit and so wait out a hung search despite the timeout.
    import concurrent.futures
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    try:
        future = pool.submit(__import__("asyncio").run, do_search(query, max_results))
        result = future.result(timeout=_WEB_SEARCH_TIMEOUT_S)
    except concurrent.futures.TimeoutError:
        return (
            f"[web_search] Search did not finish within {_WEB_SEARCH_TIMEOUT_S:g}s "
            f"(query: {_preview(query)})."
        )
    except Exception as exc:
        return f"[web_search] Search failed ({type(exc).__name__}): {exc}"
    finally:
        pool.shutdown(wait=False)

    return _truncate_to_context_budget(result)
