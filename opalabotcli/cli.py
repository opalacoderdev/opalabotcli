"""OpalaBot CLI – entry point.

The REPL is a terminal front-end over the same turn engine the desktop app runs:
every message goes through ``agent_stdin.handle_run``, and the structured events
that turn publishes are rendered by ``opalabotcli/cli_render.py``. It used to call
``memgpt.run()`` directly, which was a second, thinner implementation of a turn --
no streaming, no tool trace, no empty-response or serialized-tool-call recovery,
no interrupted-turn persistence, no context measurement. Those all live in
``handle_run``; routing through it is what keeps the two front-ends from drifting.

The agent workflow itself is untouched: the fixed MemGPT chat-orchestrator
converses and delegates to skills through ``run_skill`` exactly as before.
"""

import asyncio
import argparse
import os
import signal
import sys

from . import CONTRACT_VERSION, __version__
from .config import DEFAULT_MAX_RETRIES, DEFAULT_MODE, DEFAULT_DB_PATH, DEFAULT_LANG
from .project import ChatNotFoundError, ProjectStore, ProjectData
from . import cli_attachments
from . import terminal as T
from . import turn_hooks
from .i18n import _, set_lang
from rich.markup import escape as _escape
from .cli_commands import REPLState, _registry

#: Where the REPL keeps its input history between sessions.
HISTORY_FILENAME = "cli_history"


# ─── Project startup ──────────────────────────────────────────────────────────

class ProjectDirRejected(Exception):
    """A directory the user named cannot hold a new project; already reported."""


def _is_project_dir(path: str) -> bool:
    """Whether `path` already holds an OpalaBot project: it has its `.opalabotcli/`."""
    return os.path.isdir(os.path.join(path, ".opalabotcli"))


async def startup_menu(store: ProjectStore, args, cwd: str) -> ProjectData:
    """Offer what to do in a directory that is not a project.

    Creating a project there, creating one somewhere else, or leaving. A choice
    that fails (a folder the project could not be kept in, one already
    registered) comes back to this question instead of ending the run.
    """
    create_here = _("cli_start_create_here")
    create_elsewhere = _("cli_start_create_elsewhere")
    leave = _("cli_start_exit")
    while True:
        choice = T.choose(_("cli_start_not_a_project", path=cwd), [create_here, create_elsewhere, leave])
        if choice == leave:
            raise T.AppExit()
        try:
            if choice == create_here:
                return await _create_project(store, args, project_path=cwd)
            return await _create_project(store, args)
        except ProjectDirRejected:
            continue


def _registered_path(entry: dict) -> str:
    raw = entry.get("project_path") or ""
    return os.path.abspath(os.path.expanduser(raw)) if raw else ""


def _import_folder(store: ProjectStore, folder: str) -> ProjectData:
    """Register a folder holding a project, as the desktop Import Project does."""
    from .project import import_project

    project = import_project(store, folder)
    T.success(_("cli_project_imported", name=project.project_name or project.name, path=project.project_path))
    return project


async def project_picker(store: ProjectStore, args, cwd: str) -> ProjectData:
    """The desktop app's project list, as a terminal menu.

    The window opens on the projects registered in the global store
    (``~/.opalabotcli/sessions.db``) -- the same list, in the same order (most
    recently updated first) -- and offers New and Import beside them. The REPL
    used to skip all of that and decide from the working directory alone, so it
    read as a different tool that knew nothing of the user's projects.

    The working directory still matters, as the preselected answer: the project
    it holds when there is one, otherwise the first project whose folder exists,
    which is what the window selects when it has no remembered project. A
    project whose folder is gone is listed but cannot be opened, as in the
    window. Any choice that fails comes back to this menu.
    """
    from .config import expand_user_path
    from .project import ProjectImportError

    while True:
        projects = store.list_projects()
        cwd_key = store.find_by_path(cwd)
        cwd_holds_project = _is_project_dir(cwd)

        choices: dict[str, tuple[str, object]] = {}
        default = None
        for entry in projects:
            path = _registered_path(entry)
            exists = bool(path) and os.path.isdir(path)
            label = f"{entry.get('project_name') or entry['name']}  —  {path}"
            if not exists:
                label += f"  {_('cli_picker_folder_missing')}"
            choices[label] = ("open", entry)
            if entry["name"] == cwd_key and exists:
                default = label
            elif default is None and exists and not cwd_key:
                default = label

        if cwd_holds_project and not cwd_key:
            label = _("cli_picker_open_cwd", path=cwd)
            choices[label] = ("import_cwd", None)
            default = label
        if not cwd_holds_project and not cwd_key:
            choices[_("cli_start_create_here")] = ("create_here", None)
        choices[_("cli_picker_new")] = ("create", None)
        choices[_("cli_picker_import")] = ("import", None)
        choices[_("cli_start_exit")] = ("exit", None)

        prompt = _("cli_picker_title") if projects else _("cli_picker_title_empty")
        picked = T.choose(prompt, list(choices), default=default)
        action, entry = choices[picked]

        if action == "exit":
            raise T.AppExit()
        try:
            if action == "open":
                path = _registered_path(entry)
                if not path or not os.path.isdir(path):
                    T.error(_("cli_project_dir_missing", path=path or "—"))
                    T.console.print(f"[dim]{_escape(_('cli_project_dir_missing_hint', project_key=entry['name']))}[/dim]")
                    continue
                project = store.load(entry["name"])
                T.success(_("cli_project_opened", name=project.project_name or project.name))
            elif action == "import_cwd":
                project = _import_folder(store, cwd)
            elif action == "import":
                answer = T.ask(_("cli_picker_import_path", path=cwd)).strip()
                project = _import_folder(store, expand_user_path(answer) if answer else cwd)
            elif action == "create_here":
                project = await _create_project(store, args, project_path=cwd)
            else:
                project = await _create_project(store, args)
        except (ProjectDirRejected, T.UserCancelled):
            continue
        except ProjectImportError as exc:
            T.error(str(exc))
            continue
        _apply_mode_override(project, store, args)
        return project


def _project_dir_problem(store: ProjectStore, path: str) -> str:
    """Why `path` cannot take a new project, or ""."""
    from .config import project_dir_error
    registered = store.find_by_path(path)
    if registered:
        existing = store.load(registered)
        return _("project_exists_in_folder",
                 name=(existing.project_name or existing.name) if existing else registered)
    return project_dir_error(path)


async def _create_project(store: ProjectStore, args, project_path: str = "") -> ProjectData:
    """Interactively create a new project.

    A new project starts minimal: only the mandatory chat-orchestrator skill is
    active. Other skills are opt-in — the user adds them with /addskill (which
    writes <project>/skills.yaml). No development skill is auto-loaded.

    ``project_path``, when given, is used without asking: it is the directory the
    user already chose by running the CLI there. When it cannot take a project
    the problem is printed and ``ProjectDirRejected`` raised. Without it the
    folder is asked for, and asked again until one can.
    """
    from .skills import discover_skills, MANDATORY_SKILLS
    from .config import expand_user_path

    if project_path:
        project_path = os.path.abspath(project_path)
        problem = _project_dir_problem(store, project_path)
        if problem:
            T.error(problem)
            raise ProjectDirRejected()

    default_name = os.path.basename(project_path) if project_path else ""
    prompt = f"Project name [{default_name}]" if default_name else "Project name"
    project_name = T.ask(prompt).strip() or default_name or "default"

    if not project_path:
        default_path = os.path.join(os.getcwd(), project_name)
        while True:
            entered_path = T.ask(f"Project path [{default_path}]").strip()
            project_path = os.path.abspath(expand_user_path(entered_path) if entered_path else default_path)
            existed = os.path.isdir(project_path)
            problem = _project_dir_problem(store, project_path)
            if not problem:
                break
            # Re-ask instead of creating a project whose state cannot be saved.
            # Under snap the home directory itself is such a folder, and a
            # subfolder named after the project is the usual answer.
            T.error(problem)
            if existed:
                default_path = os.path.join(project_path, project_name)
        if not existed:
            T.success(f"Directory created: {project_path}")

    description = T.ask("Brief project description").strip()

    optional = [s["name"] for s in discover_skills(project_path)
                if s["name"] not in MANDATORY_SKILLS]
    if optional:
        T.info(f"Available skills (add with /addskill): {', '.join(optional)}")

    base_key = db_key = project_name.replace(" ", "_").lower()
    counter = 1
    while store.exists(db_key):
        db_key = f"{base_key}_{counter}"
        counter += 1

    model = _choose_project_model(args)

    project = store.create(
        name=db_key,
        mode=args.mode or DEFAULT_MODE,
        model=model,
        project_name=project_name,
        project_path=project_path,
        skills=list(MANDATORY_SKILLS),
        description=description,
    )
    T.success(f"Project '{project_name}' created.")
    return project


def _choose_project_model(args) -> str:
    """The main model for a project created in this run.

    ``--model`` wins when it was passed. Otherwise the choice comes from the
    model catalog, the same list the desktop app offers. With nothing registered
    the project starts without a model: the REPL says so and the first turn
    refuses to run, rather than a built-in default the user never configured
    failing to connect.
    """
    if getattr(args, "model", None):
        return args.model
    from .models_store import load_models

    ids = [m["id"] for m in load_models() if m.get("id")]
    if not ids:
        T.warning(_("cli_no_catalog_models"))
        return ""
    if len(ids) == 1:
        T.info(_("cli_project_model_selected", id=ids[0]))
        return ids[0]
    return T.choose(_("cli_choose_project_model"), ids)


def _apply_mode_override(project: ProjectData, store: ProjectStore, args) -> None:
    """Apply ``--mode`` only when it was actually passed.

    The mode is a stored, per-project setting that the desktop app also reads and
    writes. Writing the flag's default over it on every start meant opening the
    CLI silently reset a project the user had left in 'auto' back to 'plan', for
    the GUI too.
    """
    if getattr(args, "mode", None):
        previous_mode = project.mode
        project.mode = args.mode
        store.save(project)
        store.record_mode_change(project, previous_mode, "the CLI's --mode option")


async def resolve_project(store: ProjectStore, args, *, pick: bool = False) -> ProjectData:
    """Pick the project this run works on.

    An explicit ``--project`` wins. The interactive REPL (``pick``) then opens
    on the project list, like the desktop window (``project_picker``), unless
    ``--here`` asks for the working directory's project directly.

    Otherwise -- a one-shot ``-p`` run, or ``--here`` -- the working directory
    decides: a directory holding a project (its ``.opalabotcli/``) is opened --
    registered for it already, or imported the way the desktop app's Import
    Project does -- so ``cd thesis && opalabotcli -p ...`` behaves like a shell
    tool. Any other directory gets the question of what to do there
    (``startup_menu``), or, with ``--here``, a project created in it without
    asking.
    """
    if args.project:
        if not store.exists(args.project):
            T.error(f"Project '{args.project}' not found.")
            raise T.AppExit()
        try:
            project = store.load(args.project, chat_id=getattr(args, "chat", None) or None)
        except ChatNotFoundError as exc:
            T.error(str(exc))
            raise T.AppExit()
        _apply_mode_override(project, store, args)
        return project

    cwd = os.getcwd()
    if pick and not getattr(args, "here", False):
        return await project_picker(store, args, cwd)

    registered = store.find_by_path(cwd)
    if _is_project_dir(cwd):
        if registered:
            project = store.load(registered)
            T.success(f"Project '{project.project_name or project.name}' loaded from {cwd}.")
        else:
            from .project import import_project
            project = import_project(store, cwd)
            T.success(_("cli_project_imported", name=project.project_name or project.name, path=cwd))
        _apply_mode_override(project, store, args)
        return project

    if registered:
        # Registered, but its state directory is gone or could never be
        # created.
        existing = store.load(registered)
        T.warning(_("cli_registered_without_state",
                    name=(existing.project_name or existing.name) if existing else registered,
                    project_key=registered, path=cwd))

    if args.here:
        try:
            return await _create_project(store, args, project_path=cwd)
        except ProjectDirRejected:
            raise T.AppExit()

    return await startup_menu(store, args, cwd)


# ─── Agent turns ──────────────────────────────────────────────────────────────

def _install_sigint(handler) -> callable:
    """Route SIGINT to *handler* for the duration of a turn; return the undo.

    Ctrl+C used to break out of the REPL's ``while`` loop, so interrupting a
    long turn quit the application. It now cancels the turn's task, which is the
    same thing /api/opalabot/interrupt does in the desktop app: ``handle_run``
    catches the cancellation, records the interruption, and keeps whatever the
    agent had already written.
    """
    loop = asyncio.get_event_loop()
    previous = signal.getsignal(signal.SIGINT)

    try:
        loop.add_signal_handler(signal.SIGINT, handler)

        def restore() -> None:
            try:
                loop.remove_signal_handler(signal.SIGINT)
            except (NotImplementedError, RuntimeError):
                pass
            try:
                signal.signal(signal.SIGINT, previous)
            except (TypeError, ValueError, OSError):
                pass

        return restore
    except (NotImplementedError, RuntimeError):
        # Windows has no add_signal_handler. The C-level handler runs in the
        # main thread, so it can only hand the work back to the loop.
        def _forward(_signum, _frame) -> None:
            loop.call_soon_threadsafe(handler)

        try:
            signal.signal(signal.SIGINT, _forward)
        except (TypeError, ValueError, OSError):
            return lambda: None

        def restore_windows() -> None:
            try:
                signal.signal(signal.SIGINT, previous)
            except (TypeError, ValueError, OSError):
                pass

        return restore_windows


def _adopt_turn_state(state: REPLState) -> None:
    """Take over the project/store/orchestrator the finished turn owns.

    ``handle_run`` keeps them in module globals for the duration of a turn
    (PROJECT_DESIGN 2.6) and writes the turn's history and mode into them, so the
    REPL's own references are stale the moment a turn ends.
    """
    from . import agent_stdin

    if agent_stdin.current_project is not None:
        state.project = agent_stdin.current_project
    if agent_stdin.current_store is not None:
        state.store = agent_stdin.current_store
    if agent_stdin.current_memgpt is not None:
        state.memgpt = agent_stdin.current_memgpt


def _ensure_chat(state: REPLState) -> None:
    """Create and open a chat when the project has none, as the GUI does on send.

    A project may have no chat at all; the first message is what starts one.
    """
    if state.project.current_chat_id:
        return
    import uuid

    from .tools import set_project_context

    chat_id = str(uuid.uuid4())
    name = _("default_chat_name")
    state.store.create_chat(state.project.name, chat_id, name, auto_title_pending=True)
    state.project = state.store.load(state.project.name, chat_id=chat_id)
    set_project_context(state.project, state.store)
    state.invalidate_memgpt()
    T.info(_("cli_chat_created", name=name))


async def _read_attachments(project: ProjectData, text: str) -> list[dict]:
    """The files *text* attaches with `@path`; says which could not be, or will not be seen."""
    if not cli_attachments.mentioned_files(text):
        return []
    from .config import model_supports_vision, session_main_model

    attachments, problems = await asyncio.to_thread(
        cli_attachments.read_attachments, text, project.project_path)
    for problem in problems:
        T.warning(_escape(problem))
    if attachments:
        T.info(_escape(_("cli_attached", names=", ".join(a["name"] for a in attachments))))
    model = session_main_model(project)
    if any(a["type"] == "image" for a in attachments) and not model_supports_vision(
            model, getattr(project, "model_params", None) or {}):
        T.warning(_escape(_("cli_image_not_seen", model=model)))
    return attachments


async def run_turn(
    state: REPLState,
    prompt: str,
    *,
    db_path: str,
    resume_interrupted: bool = False,
) -> bool:
    """Run one agent turn and render it. Returns False when it was interrupted."""
    from . import agent_stdin

    # Resuming continues an existing chat; only a new message starts one.
    if not resume_interrupted:
        _ensure_chat(state)

    attachments = await _read_attachments(state.project, prompt)

    if state.renderer is not None:
        state.renderer.begin_turn()

    data = {
        "agent": "chat_orchestrator",
        "prompt": prompt,
        "project_name": state.project.name,
        "project_path": state.project.project_path,
        "chat_id": state.project.current_chat_id,
        "db": db_path,
    }
    if attachments:
        data["attachments"] = attachments
    if resume_interrupted:
        data["resume_interrupted"] = True

    task = asyncio.ensure_future(agent_stdin.handle_run(data))

    def _cancel() -> None:
        if task.done():
            return
        # While a team works, the first Ctrl+C ends the team and hands its
        # partial result to the main agent (PROJECT_DESIGN 2.35); the next one
        # interrupts the turn as usual.
        from . import teams

        if teams.has_team_to_end() and teams.request_end_all(
            "The user ended the team (Ctrl+C) to use its partial result."
        ):
            T.warning(_("cli_team_ending"))
            return
        T.warning(_("cli_interrupting"))
        task.cancel()

    restore_sigint = _install_sigint(_cancel)
    # The interactive prompt's Esc and Ctrl+C reach the turn through this.
    state.cancel_turn = _cancel
    try:
        # Waiting on the task rather than awaiting it keeps a cancellation from
        # propagating into this coroutine, which was never cancelled itself.
        await asyncio.wait({task})
    finally:
        state.cancel_turn = None
        restore_sigint()
        _adopt_turn_state(state)

    if task.cancelled():
        T.warning(_("cli_turn_interrupted"))
        return False

    error = task.exception()
    if error is not None:
        # handle_run reports everything it catches through the event stream; a
        # failure reaching here escaped it, so it has not been shown yet.
        T.error(_("unexpected_error", err=error))
        if os.environ.get("OPALABOTCLI_DEBUG") == "1":
            import traceback

            traceback.print_exception(type(error), error, error.__traceback__)

    # Auto-rename a default-named chat right after the user's first question.
    current_chat_id = getattr(state.project, "current_chat_id", "")
    if (
        not resume_interrupted
        and current_chat_id
        and state.store.is_auto_title_pending(state.project.name, current_chat_id)
    ):
        try:
            from .chat_title import auto_title_chat
            from .config import collect_model_notices

            with collect_model_notices() as model_notices:
                try:
                    res = await auto_title_chat(state.store, state.project.name, current_chat_id)
                finally:
                    for notice in model_notices:
                        T.warning(notice)
            if res.get("renamed"):
                reloaded = state.store.load(state.project.name, chat_id=current_chat_id)
                if reloaded is not None:
                    state.project = reloaded
        except Exception:
            pass
    return True


def _has_model(project: ProjectData) -> bool:
    """Whether the chat has a model to run on.

    The chat's model, then the project's default, then the catalog's global
    default (`session_main_model`, never the bare `projects.model` column);
    as a last resort agents.yaml / OPALABOTCLI_MODEL, which the turn announces
    with a warning when it uses it.
    """
    from .config import configured_file_model, session_main_model

    if session_main_model(project).strip():
        return True
    return bool(configured_file_model("chat_agent")[0] or configured_file_model("memgpt")[0])


# ─── REPL ─────────────────────────────────────────────────────────────────────

def _history_path() -> str:
    from .config import get_opalabot_home

    return os.path.join(get_opalabot_home(), HISTORY_FILENAME)


def _setup_readline(extra_names: list[str] | None = None) -> None:
    """Persistent input history and slash-command completion, when available.

    *extra_names* are completed like commands: the skills the user may run in
    this project with `/name` (PROJECT_DESIGN 2.29).
    """
    try:
        import readline
    except ImportError:  # pragma: no cover - Windows without pyreadline
        return

    path = _history_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            readline.read_history_file(path)
        readline.set_history_length(2000)
    except OSError:
        pass

    from .cli_commands import load_user_aliases

    load_user_aliases()
    aliases = [alias.name for alias in _registry.list_aliases()]
    names = sorted(set(_registry.names()) | set(extra_names or []) | set(aliases))

    def complete(text: str, index: int):
        if not text.startswith("/"):
            return None
        matches = [name for name in names if name.startswith(text)]
        return matches[index] + " " if index < len(matches) else None

    try:
        readline.set_completer(complete)
        readline.set_completer_delims(" \t\n")
        readline.parse_and_bind("tab: complete")
    except Exception:
        pass


def _save_readline_history() -> None:
    try:
        import readline

        readline.write_history_file(_history_path())
    except Exception:
        pass


def _read_prompt(state: REPLState) -> str:
    """Read one line from the user. Raises EOFError on Ctrl+D."""
    T.console.print(
        f"\n[bold cyan]{_escape(state.display_name)}[/bold cyan] "
        f"[dim]({state.project.mode})[/dim]"
    )
    raw = input("› ").strip()
    T._check_cancel(raw)
    return raw


async def _end_session(project: ProjectData, reason: str) -> None:
    """Run the `SessionEnd` hooks for the chat the terminal is leaving."""
    await turn_hooks.run_session_end(project, reason, T.warning)


async def _run_command(state: REPLState, cmd: str, rest: list[str]) -> str | None:
    """Run a command; one that opened another chat ended the session of the last one."""
    before = state.project
    left = (before.name, before.current_chat_id)
    try:
        return await _registry.dispatch(state, cmd, rest)
    finally:
        if (state.project.name, state.project.current_chat_id) != left:
            new_chat = cmd == "/clear" or (cmd == "/chat" and " ".join(rest).split()[:1] in (["new"], ["create"]))
            await _end_session(before, "clear" if new_chat else "resume")


async def _dispatch_line(state: REPLState, line: str, args, start_turn) -> str | None:
    """Run one line the user sent: a command, a skill, or a message for the agent.

    ``start_turn(prompt, resume=False)`` is awaited to begin a turn: the plain
    loop runs the turn to its end there, the interactive one starts it in the
    background and returns at once. Returns "break" when the REPL should end.
    """
    from . import cli_shell

    if cli_shell.is_shell_line(line):
        command = line[len(cli_shell.SHELL_PREFIX):].strip()
        if not command:
            T.info(_("cli_shell_usage"))
            return None
        await cli_shell.run_in_terminal(state, command)
        return None

    if line.startswith("/"):
        cmd = line.split(maxsplit=1)[0]
        if cmd not in _registry and _classify_skill_line(state.project, line) == "unknown":
            # Commands first, then the project's skills, then aliases (2.20.5).
            from .cli_commands import expand_command_line

            try:
                line = expand_command_line(line)
            except ValueError as exc:
                T.error(str(exc))
                return None
        cmd, *rest = line.split(maxsplit=1)
        if cmd not in _registry:
            kind = _classify_skill_line(state.project, line)
            if kind == "unknown":
                T.error(_("unknown_command", cmd=cmd))
            elif kind == "skill":
                if not _has_model(state.project):
                    T.error(_("cli_no_model_configured"))
                else:
                    await start_turn(line)
            return None
        result = await _run_command(state, cmd, rest)
        if result == "break":
            return "break"
        if result == "resume":
            T.info(_("cli_resume_starting"))
            await start_turn("", resume=True)
        return None

    if not _has_model(state.project):
        T.error(_("cli_no_model_configured"))
        return None
    await start_turn(cli_shell.take_context(state, line))
    return None


async def repl_loop(project: ProjectData, store: ProjectStore, args) -> None:
    from .skills import active_skills
    from . import cli_render

    # The interactive prompt needs a terminal on both ends; piped input keeps
    # the plain line reader, which is also what a script driving --cli expects.
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    state = REPLState(project, store, renderer=cli_render.TerminalEventRenderer())

    print_header(state, interactive=interactive, skills=[s["name"] for s in active_skills(project.project_path)])

    from .cli_commands import warn_if_project_dir_unusable
    warn_if_project_dir_unusable(state.project)

    if not _has_model(state.project):
        T.warning(_("cli_no_model_configured"))

    if interactive:
        # The prompt opens at once; the agent stack loads behind it (2.20.8).
        repl = InteractiveRepl(state, args)
        repl.loader = AgentStackLoader().start()
        reason = "other"
        try:
            await repl.run()
            reason = "prompt_input_exit"
        finally:
            if repl.attached:
                cli_render.uninstall()
            await _end_session(state.project, reason)
        return

    from .skill_invocation import invocable_skills
    _setup_readline([f"/{skill['name']}" for skill in invocable_skills(project.project_path)])
    attach_agent_stack(state)
    await _offer_resume_at_startup(state, args)
    try:
        await _plain_loop(state, args)
    finally:
        _save_readline_history()
        cli_render.uninstall()
        await _end_session(state.project, "other")


def attach_agent_stack(state: REPLState) -> None:
    """Point the agent's tools at this project and route its events to the terminal."""
    from . import cli_render
    from .tools import set_project_context

    set_project_context(state.project, state.store)
    cli_render.install(state.renderer)


class AgentStackLoader:
    """Imports the agent stack in a worker thread while the prompt is open (PROJECT_DESIGN 2.20.8).

    Importing it costs seconds -- LiteLLM alone loads some 2,600 modules -- and
    the REPL used to pay that before showing anything. It is now paid while
    the user reads the header and types. Two threads importing the same modules
    at once can deadlock on the import locks, or hand one of them a module that
    is still half-initialised; so until `ready`, the main thread imports
    nothing new: whatever the open prompt needs is imported before `start`
    (`InteractiveRepl.__init__`), and the code the prompt runs while loading
    either needs nothing more or waits for `ready` (`tests/test_cli_loading.py`
    checks it). Every line the user sends waits for the load to finish.
    """

    #: What a first turn needs, in the order a turn imports it.
    MODULES = (
        "opalabotcli.agent_stdin",
        "opalabotcli.tools",
        "opalabotcli.token_usage",
        "opalabotcli.memgpt_runtime",
    )

    def __init__(self) -> None:
        import concurrent.futures
        import threading

        self._future: concurrent.futures.Future = concurrent.futures.Future()
        self._thread = threading.Thread(target=self._load, name="opalabot-agent-loader", daemon=True)

    def start(self) -> "AgentStackLoader":
        self._thread.start()
        return self

    def _load(self) -> None:
        import importlib

        try:
            for name in self.MODULES:
                importlib.import_module(name)
        except BaseException as exc:  # reported to whoever waits
            self._future.set_exception(exc)
        else:
            self._future.set_result(None)

    @property
    def ready(self) -> bool:
        return self._future.done() and self._future.exception() is None

    async def wait(self) -> None:
        await asyncio.wrap_future(self._future)


#: Skills named in the header before the rest is counted.
_HEADER_SKILLS = 6


def print_header(state: REPLState, *, interactive: bool, skills: list[str]) -> None:
    """The session's header box: what this session runs on, and how to drive it.

    Printed once when the REPL opens, in the place of the old ASCII-art banner
    and "Active Project" rule, the way Claude Code opens with its welcome box.
    It scrolls with the conversation: a header pinned with a terminal scroll
    region would keep every line that leaves the region out of the scrollback.
    """
    from rich.console import Group
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text

    from .project import resolve_chat_models

    project = state.project
    try:
        model = resolve_chat_models(project).model or ""
    except Exception:
        model = str(getattr(project, "model", "") or "")
    shown = ", ".join(skills[:_HEADER_SKILLS])
    if len(skills) > _HEADER_SKILLS:
        shown += " " + _("cli_header_more", count=len(skills) - _HEADER_SKILLS)

    title = Text.assemble(("✻ ", "bold cyan"), ("OpalaBot", "bold"), (f"  v{__version__}", "dim"))
    facts = Table.grid(padding=(0, 2))
    facts.add_column(style="dim", no_wrap=True)
    facts.add_column(overflow="fold")
    facts.add_row(_("cli_header_project"), Text(project.project_name or project.name, style="bold"))
    facts.add_row(_("cli_header_folder"), Text(project.project_path or ""))
    facts.add_row(_("cli_header_model"), Text(model or _("cli_model_not_set"), style="" if model else "yellow"))
    facts.add_row(_("cli_header_mode"), Text(str(project.mode)))
    if shown:
        facts.add_row(_("cli_header_skills"), Text(shown))
    tips = Text(_("cli_header_tips"), style="dim")
    keys = Text(_("cli_header_keys") if interactive else _("cli_interrupt_hint"), style="dim")
    T.console.print()
    T.console.print(Panel(
        Group(title, Text(""), tips, keys, Text(""), facts),
        border_style="cyan",
        expand=False,
        padding=(0, 1),
    ))


async def _plain_loop(state: REPLState, args) -> None:
    """The line-at-a-time REPL, for a stdin that is not a terminal."""

    async def start_turn(prompt: str, resume: bool = False) -> None:
        await run_turn(state, prompt, db_path=args.db, resume_interrupted=resume)

    while True:
        try:
            user_input = _read_prompt(state)
            if not user_input:
                continue
            if await _dispatch_line(state, user_input, args, start_turn) == "break":
                break
        except KeyboardInterrupt:
            # At the prompt, not during a turn: nothing is running to interrupt.
            T.console.print()
            T.info(_("cli_interrupt_hint"))
        except EOFError:
            T.info(_("exiting"))
            break
        except T.UserCancelled:
            T.info(_("repl_cancelled"))
        except T.AppExit:
            T.info(_("exiting"))
            break
        except Exception as e:
            import traceback

            traceback.print_exc()
            T.error(_("unexpected_error", err=e))


#: The interactive prompt's history file. Not the `readline` one: the formats
#: differ, and that file is imported into this one the first time.
PROMPT_HISTORY_FILENAME = "cli_prompt_history"


class InteractiveRepl:
    """The REPL on a prompt_toolkit input line (PROJECT_DESIGN 2.20.4).

    A turn runs in the background while the prompt stays open. A line sent
    meanwhile goes to the running turn's inbox (`agent_stdin.submit_chat_message`),
    the channel the desktop window uses, and the agent reads it at its next step;
    when the turn is already closing it waits here and opens the next turn.
    Commands wait for the turn to end: most of them change what the turn is
    working with.
    """

    def __init__(self, state: REPLState, args):
        from . import cli_input
        from .config import get_opalabot_home

        self.state = state
        self.args = args
        self.turn: asyncio.Task | None = None
        self.queued: list[str] = []
        # Messages in the running turn's inbox, by item id, until it reads them.
        self._in_inbox: dict[str, str] = {}
        self._turn_started = 0.0
        self._flash = ("", 0.0)
        self._last_ctrl_c = 0.0
        self._skills_cache: tuple[float, str, list] = (0.0, "", [])
        self._model_cache: tuple[float, str] = (0.0, "")
        self._spend_cache: tuple[float, str, str] = (0.0, "", "")
        self._ticker: asyncio.Task | None = None
        #: Loads the agent stack behind the open prompt; None when it is loaded already.
        self.loader: AgentStackLoader | None = None
        #: Whether `attach_agent_stack` and this prompt's transports are installed.
        self.attached = False
        # Everything the open prompt runs while the stack loads is imported
        # here, before the loader starts (see `AgentStackLoader`).
        from . import cli_shell, skill_invocation  # noqa: F401

        history_path = os.path.join(get_opalabot_home(), PROMPT_HISTORY_FILENAME)
        cli_input.import_readline_history(_history_path(), history_path)
        session = cli_input.build_session(
            self,
            history_path=history_path,
            commands=self._commands,
            project_root=lambda: self.state.project.project_path,
        )
        self.prompt = cli_input.TerminalPrompt(session, message=self._prompt_message)

    # ── what the key bindings and the toolbar ask ───────────────────────────

    def busy(self) -> bool:
        return self.turn is not None and not self.turn.done()

    def interrupt(self) -> None:
        cancel = getattr(self.state, "cancel_turn", None)
        if cancel is not None:
            cancel()

    def loading(self) -> bool:
        """Whether the agent stack is still loading behind the prompt."""
        return self.loader is not None and not self.loader.ready

    def cycle_mode(self) -> None:
        if self.loading():
            # Storing the mode goes through the agent's tools.
            self._flash_message(_("cli_agent_loading_mode"))
            return
        from .cli_commands import set_project_mode
        from .cli_input import next_mode

        if self.busy():
            self._flash_message(_("cli_mode_after_turn"))
            return
        mode = next_mode(self.state.project.mode)
        set_project_mode(self.state, mode, "the CLI's Shift+Tab")
        self.state.invalidate_memgpt()

    async def paste_image(self, buffer) -> None:
        """Save the clipboard's image in the project and mention it in the message."""
        if self.loading():
            # Reading an image imports modules the loader may be importing.
            self._flash_message(_("cli_agent_loading"))
            return
        self._flash_message(_("cli_paste_reading"))
        try:
            path = await asyncio.to_thread(cli_attachments.save_pasted_image, self.state.project.project_path)
        except Exception as exc:
            self._flash_message(_("cli_paste_failed", reason=exc))
        else:
            if path is None:
                self._flash_message(_("cli_paste_no_image"))
            else:
                before = buffer.document.char_before_cursor
                buffer.insert_text(("" if not before or before.isspace() else " ")
                                   + cli_attachments.mention(path) + " ")
                self._flash_message("")
        self.prompt.refresh()

    def _flash_message(self, text: str) -> None:
        from .cli_input import monotonic

        self._flash = (text, monotonic())

    def _active_model(self) -> str:
        from .cli_input import monotonic
        from .project import resolve_chat_models

        stamp, model = self._model_cache
        if monotonic() - stamp > 2.0:
            try:
                model = resolve_chat_models(self.state.project).model or ""
            except Exception:
                model = ""
            self._model_cache = (monotonic(), model)
        return model

    def _context_label(self) -> str:
        if self.loading():
            return ""
        from .token_usage import get_context_usage

        try:
            usage = get_context_usage() or {}
        except Exception:
            return ""
        used = int(usage.get("prompt_tokens") or 0)
        window = int(usage.get("context_window") or 0)
        if used and window:
            return " · " + _("cli_toolbar_context", percent=min(100, round(100 * used / window)))
        if used:
            return " · " + _("cli_toolbar_context_tokens", tokens=used)
        return ""

    #: The badge of each mode in the status line (the style is `mode.<mode>`).
    _MODE_BADGES = {"edit": "⏵", "auto": "⏵⏵", "plan": "⏸"}

    def _shell_input(self) -> bool:
        """Whether the line being typed is a `!` shell command."""
        from .cli_input import is_shell_input

        try:
            return is_shell_input(self.prompt.session.default_buffer.text)
        except Exception:
            return False

    def _prompt_message(self):
        """Above the input: the spinner while a turn runs, then a rule and the `>`."""
        shell = self._shell_input()
        parts: list[tuple[str, str]] = []
        if self.busy():
            parts += self.spinner_line()
            parts.append(("", "\n"))
        parts.append(("class:rule.shell" if shell else "class:rule", "─" * self._columns() + "\n"))
        parts.append(("class:prompt-mark.shell" if shell else "class:prompt-mark", "> "))
        return parts

    def spinner_line(self) -> list[tuple[str, str]]:
        """`✻ Running read_file… (12s · 3.4k tokens · esc to interrupt)`."""
        from .cli_input import format_elapsed, monotonic, spinner_frame

        renderer = self.state.renderer
        try:
            doing = renderer.activity_label() if renderer is not None else _("cli_activity_waiting")
        except Exception:
            doing = _("cli_activity_waiting")
        details = [format_elapsed(monotonic() - self._turn_started)]
        spent = self._spend_label()
        if spent:
            details.append(spent)
        details.append(_("cli_spinner_interrupt"))
        return [
            ("class:spinner", spinner_frame() + " "),
            ("class:spinner.text", f"{doing}… "),
            ("class:toolbar.dim", f"({' · '.join(details)})"),
        ]

    def toolbar(self):
        """Below the input: a rule, then the mode on the left and the session on the right."""
        from .cli_input import monotonic, text_width
        from .cli_shell import shell_name

        project = self.state.project
        columns = self._columns()
        shell = self._shell_input()
        left: list[tuple[str, str]] = [("", "  ")]
        if shell:
            left.append(("class:mode.shell", "! " + _("cli_shell_mode")))
            left.append(("class:toolbar.dim", " · " + _("cli_shell_mode_hint", shell=shell_name())))
        else:
            mode = str(project.mode)
            left.append((f"class:mode.{mode}", f"{self._MODE_BADGES.get(mode, '⏵')} {_('cli_mode_badge', mode=mode)}"))
            left.append(("class:toolbar.dim", f" ({_('cli_toolbar_mode_hint')})"))
            if self.busy():
                left.append(("class:toolbar.dim", " · " + _("cli_toolbar_busy_hint")))
        # The right side: a notice when there is one, otherwise the session --
        # which a running turn's spinner line already sums up.
        right: list[tuple[str, str]] = []
        notice = False
        text, stamp = self._flash
        if text and monotonic() - stamp < 4.0:
            right.append(("class:toolbar.warn", text))
            notice = True
        elif self.busy() and self.queued:
            right.append(("class:toolbar.warn", _("cli_toolbar_queued", count=len(self.queued))))
            notice = True
        elif self.loading():
            from .cli_input import spinner_frame

            right.append(("class:spinner.text", f"{spinner_frame()} {_('cli_agent_loading')}"))
        elif not self.busy():
            name = project.project_name or project.name
            model = self._active_model() or _("cli_model_not_set")
            session = f"{name} · {model}{self._context_label()}"
            spent = self._spend_label()
            if spent:
                session += f" · {spent}"
            right.append(("class:toolbar.dim", session))
        gap = columns - text_width(left) - text_width(right) - 1
        if gap >= 2:
            line = [*left, ("", " " * gap), *right]
        elif notice:
            # A notice must be read: it goes first, the hints after it.
            line = [("", "  "), *right, ("class:toolbar.dim", " · "), *left[1:]]
        else:
            line = left
        return [("class:rule.shell" if shell else "class:rule", "─" * columns + "\n"), *line]

    def echo(self, line: str) -> None:
        """Put the line just sent into the scrollback, the input box having been erased."""
        from .cli_input import LineBufferedWriter

        console_file = getattr(T.console, "_file", None)
        if isinstance(console_file, LineBufferedWriter):
            console_file.flush_partial()
        first, *rest = line.split("\n")
        T.console.print(f"[dim]>[/dim] {_escape(first)}")
        for extra in rest:
            T.console.print(f"  {_escape(extra)}")

    def _spend_label(self) -> str:
        """The tokens spent in the current chat (`/usage`), re-read every 2 s."""
        from .cli_commands import format_tokens
        from .cli_input import monotonic

        chat_id = getattr(self.state.project, "current_chat_id", "") or ""
        stamp, cached_chat, label = self._spend_cache
        if monotonic() - stamp > 2.0 or cached_chat != chat_id:
            label = ""
            if chat_id:
                try:
                    spend = self.state.store.get_chat_token_spend(self.state.project.name, chat_id)
                    total = int(spend.get("total_tokens") or 0)
                    label = _("cli_toolbar_spent", tokens=format_tokens(total)) if total else ""
                except Exception:
                    label = ""
            self._spend_cache = (monotonic(), chat_id, label)
        return label

    def _commands(self) -> list[tuple[str, str]]:
        from .cli_input import monotonic
        from .skill_invocation import invocable_skills

        from .cli_commands import load_user_aliases

        pairs = [(entry["name"], entry["description"]) for entry in _registry.entries(include_cli_only=True)]
        load_user_aliases()
        pairs += [(alias.name, alias.description or f"→ {alias.target}") for alias in _registry.list_aliases()]
        stamp, path, skills = self._skills_cache
        project_path = self.state.project.project_path
        if monotonic() - stamp > 5.0 or path != project_path:
            try:
                skills = [(f"/{s['name']}", str(s.get("description") or "")) for s in invocable_skills(project_path)]
            except Exception:
                skills = []
            self._skills_cache = (monotonic(), project_path, skills)
        return sorted(pairs + skills)

    # ── the loop ────────────────────────────────────────────────────────────

    async def attach(self) -> None:
        """Wait for the agent stack, then connect it to this prompt. Once."""
        if self.attached:
            return
        if self.loader is not None and not self.loader.ready:
            T.console.print(f"  [dim]{_escape(_('cli_agent_loading'))}…[/dim]")
            try:
                await self.loader.wait()
            except Exception as exc:
                T.error(_("cli_agent_load_failed", err=exc))
                raise T.AppExit() from exc
        from . import agent_stdin, cli_render

        attach_agent_stack(self.state)
        agent_stdin.set_input_transport(self._input_transport)
        if self.state.renderer is not None:
            self.state.renderer.on_inbox_event = self._on_inbox_event
        cli_render.set_answer_readers(
            lambda message: self.prompt.ask_from_thread(message),
            lambda message: self.prompt.ask_from_thread(message, password=True),
        )
        self.attached = True

    def detach(self) -> None:
        """Undo what `attach` installed for this prompt (the terminal renderer stays)."""
        if self.attached:
            from . import agent_stdin, cli_render

            cli_render.set_answer_readers(None, None)
            agent_stdin.set_input_transport(cli_render.terminal_input_transport)
        if self.state.renderer is not None:
            self.state.renderer.on_inbox_event = None

    async def run(self) -> None:
        from .turn_markers import unfinished_turn_content

        previous_choose_hook = T._async_choose_hook
        T._async_choose_hook = self._choose
        if self.loading():
            self._ticker = asyncio.ensure_future(self._tick())
        try:
            if unfinished_turn_content(getattr(self.state.project, "history", []) or []):
                # Continuing the turn needs the agent at once.
                await self.attach()
                await _offer_resume_at_startup(self.state, self.args)
            while True:
                try:
                    line = await self.prompt.read_line()
                except KeyboardInterrupt:
                    from .cli_input import monotonic

                    if monotonic() - self._last_ctrl_c < 2.0:
                        break
                    self._last_ctrl_c = monotonic()
                    T.info(_("cli_exit_hint"))
                    continue
                except EOFError:
                    break
                line = line.strip()
                if not line:
                    continue
                if not line.startswith("!") or self.busy():
                    self.echo(line)
                try:
                    if not self.attached:
                        T._check_cancel(line)  # /exit needs no agent
                        await self.attach()
                    if await self.handle_line(line) == "break":
                        return
                except T.UserCancelled:
                    T.info(_("repl_cancelled"))
                except T.AppExit:
                    break
                except Exception as exc:
                    import traceback

                    traceback.print_exc()
                    T.error(_("unexpected_error", err=exc))
            T.info(_("exiting"))
        finally:
            await self._stop_turn()
            T._async_choose_hook = previous_choose_hook
            self.detach()

    async def _choose(self, title: str, options: list, current: str | None) -> str | None:
        """Menus borrow the keyboard the way the agent's questions do."""
        from .cli_input import choose

        async with self.prompt.exclusive():
            return await choose(title, options, current)

    async def handle_line(self, line: str) -> str | None:
        if self.busy():
            if line.startswith("/"):
                T.warning(_("cli_busy_command"))
                return None
            if line.startswith("!"):
                T.warning(_("cli_shell_busy"))
                return None
            self._send_to_turn(line, await _read_attachments(self.state.project, line))
            return None
        T._check_cancel(line)
        return await _dispatch_line(self.state, line, self.args, self.start_turn)

    async def start_turn(self, prompt: str, resume: bool = False) -> None:
        """Begin a turn in the background; the prompt stays open meanwhile."""
        from .cli_input import monotonic

        self._turn_started = monotonic()
        self.turn = asyncio.ensure_future(self._turn_body(prompt, resume))
        if self._ticker is None or self._ticker.done():
            self._ticker = asyncio.ensure_future(self._tick())

    async def _tick(self) -> None:
        """Redraw the prompt while a turn runs or the agent loads, so the spinners turn."""
        while self.busy() or self.loading():
            self.prompt.refresh()
            await asyncio.sleep(0.12)
        self.prompt.refresh()

    async def _turn_body(self, prompt: str, resume: bool) -> None:
        from prompt_toolkit.patch_stdout import patch_stdout

        from .cli_input import LineBufferedWriter

        # The line being streamed is drawn live above the input line; whole
        # lines (and full rows) go to the terminal's scrollback as they complete.
        writer = LineBufferedWriter(lambda: sys.stdout, width=self._columns, on_change=self.prompt.refresh)
        previous_file = getattr(T.console, "_file", None)
        with patch_stdout(raw=True):
            T.console.file = writer
            self.prompt.live = writer.pending
            try:
                await run_turn(self.state, prompt, db_path=self.args.db, resume_interrupted=resume)
            except Exception as exc:
                T.error(_("unexpected_error", err=exc))
            finally:
                self.prompt.live = None
                writer.flush_partial()
                T.console.file = previous_file
                # The engine reports every inbox message as read or handed back;
                # one that is neither must not vanish without a word.
                if self._in_inbox:
                    T.warning(_("cli_message_unaccounted", count=len(self._in_inbox)))
                    self.queued.extend(self._in_inbox.values())
                    self._in_inbox.clear()
        if self.queued:
            text = "\n\n".join(self.queued)
            self.queued.clear()
            T.info(_("cli_queued_sending"))
            await self.start_turn(text)

    def _columns(self) -> int:
        try:
            return self.prompt.session.app.output.get_size().columns
        except Exception:
            import shutil

            return shutil.get_terminal_size((80, 24)).columns

    def _send_to_turn(self, line: str, attachments: list[dict] | None = None) -> None:
        """Hand a line typed during a turn to the agent at work."""
        from agenticblocks.blocks.llm.inbox import InboxClosedError, InboxFullError

        from .agent_stdin import InboxScopeError, submit_chat_message
        from .cli_input import LineBufferedWriter

        console_file = getattr(T.console, "_file", None)
        if isinstance(console_file, LineBufferedWriter):
            console_file.flush_partial()
        try:
            receipt = submit_chat_message(line, attachments=attachments)
        except (InboxClosedError, InboxScopeError):
            # The turn stopped taking messages (it is closing): the next turn
            # starts with this one instead of losing it.
            self.queued.append(line)
            T.console.print(f"  [dim]↳ {_escape(_('cli_message_queued_next'))}[/dim]")
            return
        except InboxFullError as exc:
            T.error(_("cli_message_inbox_full", err=str(exc)))
            return
        item_id = str((receipt or {}).get("item_id") or "")
        if item_id:
            self._in_inbox[item_id] = line
        T.console.print(f"  [dim]↳ {_escape(_('cli_message_sent_to_turn'))}[/dim]")

    def _on_inbox_event(self, kind: str, item_ids: list[str]) -> None:
        """Track the inbox: a read message is done, a returned one opens the next turn.

        The turn hands back what it ended without reading (`user_message_backlog`,
        only ids), before it returns; `_turn_body` then sends ``queued``.
        """
        for item_id in item_ids:
            text = self._in_inbox.pop(item_id, None)
            if kind == "backlog" and text is not None:
                self.queued.append(text)

    async def _input_transport(self, request: dict) -> str:
        """The agent's questions take the keyboard from the main prompt while they ask."""
        from . import cli_render
        from .cli_input import LineBufferedWriter

        async with self.prompt.exclusive():
            console_file = getattr(T.console, "_file", None)
            if isinstance(console_file, LineBufferedWriter):
                console_file.flush_partial()
            return await cli_render.terminal_input_transport(request)

    async def _stop_turn(self) -> None:
        if not self.busy():
            return
        self.queued.clear()
        self.interrupt()
        await asyncio.wait({self.turn}, timeout=30)


async def _offer_resume_at_startup(state: REPLState, args) -> None:
    """Offer to continue a turn this chat never finished.

    The previous code looked for a checkpoint *file* whose path constant no
    longer existed anywhere in the project -- the REPL raised ``NameError`` here
    on every start. Checkpoints moved to shadow Git (``opalabotcli/vcs.py``) and an
    unfinished turn is now recorded in the chat itself, with the same markers the
    desktop app's "Continue" button matches (``agent_stdin.TURN_MARKERS``).
    """
    from .turn_markers import unfinished_turn_content

    if not unfinished_turn_content(getattr(state.project, "history", []) or []):
        return
    T.warning(_("cli_unfinished_turn_detected"))
    if not await T.aconfirm(_("resume_or_clear") + f" [{_('resume')}]", default=True):
        return
    T.info(_("cli_resume_starting"))
    await run_turn(state, "", db_path=args.db, resume_interrupted=True)


# ─── One-shot ─────────────────────────────────────────────────────────────────

async def run_once(project: ProjectData, store: ProjectStore, prompt: str, args) -> int:
    """Run a single prompt and exit. The scriptable form of the REPL."""
    from .tools import set_project_context
    from . import cli_render

    set_project_context(project, store)
    if not _has_model(project):
        T.error(_("cli_no_model_configured"))
        return 2

    renderer = cli_render.install()
    state = REPLState(project, store, renderer=renderer)
    try:
        completed = await run_turn(state, prompt, db_path=args.db)
    finally:
        cli_render.uninstall()
        await _end_session(state.project, "other")
    return 0 if completed else 130


def _classify_skill_line(project: ProjectData, line: str) -> str:
    """How a `/word` line that is not a built-in command is handled.

    "skill" when it runs a skill the user may invoke (a turn, PROJECT_DESIGN
    2.29); "error" when it names an installed skill that cannot run now, already
    reported; "unknown" otherwise.
    """
    from .memgpt_runtime import main_agent_prompt_profile
    from .skill_invocation import SkillInvocationError, resolve_skill_invocation

    try:
        invocation = resolve_skill_invocation(
            project.project_path, line, profile=main_agent_prompt_profile(project)
        )
    except SkillInvocationError as exc:
        T.error(str(exc))
        return "error"
    return "skill" if invocation is not None else "unknown"


async def run_command_once(project: ProjectData, store: ProjectStore, line: str, args) -> int:
    """Run a single slash command and exit.

    Registering a model, switching mode or listing checkpoints from a shell
    script is the same need a one-shot prompt serves, and sending `/models add
    ...` to the model as if it were a question would be the wrong action
    entirely.
    """
    from .tools import set_project_context
    from . import cli_render

    set_project_context(project, store)
    cmd, *rest = line.split(maxsplit=1)
    if cmd not in _registry:
        kind = _classify_skill_line(project, line)
        if kind == "skill":
            return await run_once(project, store, line, args)
        if kind == "unknown":
            T.error(_("unknown_command", cmd=cmd))
        return 2

    renderer = cli_render.install()
    state = REPLState(project, store, renderer=renderer)
    try:
        result = await _registry.dispatch(state, cmd, rest)
        if result == "resume":
            T.info(_("cli_resume_starting"))
            try:
                completed = await run_turn(state, "", db_path=args.db, resume_interrupted=True)
            finally:
                await _end_session(state.project, "other")
            return 0 if completed else 130
    finally:
        cli_render.uninstall()
    return 0


# ─── CLI entrypoint ───────────────────────────────────────────────────────────

def version_text(as_json: bool = False) -> str:
    """``--version``: plain for people, JSON for a front-end (contract §9)."""
    if not as_json:
        return f"OpalaBot CLI {__version__}"
    import json

    return json.dumps({"name": "opalabotcli", "version": __version__, "contract": CONTRACT_VERSION})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="opalabotcli",
        description="OpalaBot CLI – project-centric coding agent",
    )
    parser.add_argument("--version", action="store_true", help="Print the version and exit")
    parser.add_argument("--json", action="store_true", help="With --version: print it as JSON for a front-end")
    parser.add_argument(
        "--mode", choices=["auto", "plan", "edit"], default=None,
        help="Override the project's stored mode for this run onwards (default: keep it)",
    )
    parser.add_argument("--model", default=None, help="LLM model for a project created in this run (default: choose from the model catalog)")
    parser.add_argument("--max-retries", type=int, default=DEFAULT_MAX_RETRIES)
    parser.add_argument("--db", default=DEFAULT_DB_PATH)
    parser.add_argument("--lang", choices=["en", "pt"], default=DEFAULT_LANG)
    parser.add_argument("--delete", metavar="PROJECT_NAME", help="Delete a project and exit")
    parser.add_argument("--list-projects", action="store_true", help="List all projects and exit")
    parser.add_argument("--debug", action="store_true")
    # Accepted for scripts written for OpalaBot, where it chose the REPL over the window.
    parser.add_argument("--cli", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--project", metavar="NAME", help="Work on this project instead of the one in the current directory")
    parser.add_argument("--chat", metavar="ID", help="With --project: open this chat instead of the latest one")
    parser.add_argument("--here", action="store_true", help="Skip the project list: open the current directory's project, or create one there")
    parser.add_argument(
        "-p", "--prompt", metavar="TEXT",
        help="Run a single prompt and exit, instead of starting the REPL. Reads stdin when TEXT is '-'.",
    )
    return parser


def _read_stdin_prompt() -> str:
    data = sys.stdin.read()
    return data.strip()


def _monitors_argv(argv: list[str]) -> list[str] | None:
    """The arguments of ``opalabotcli monitors ...``, or None for any other command.

    A subcommand is the first argument.
    """
    if argv and argv[0] == "monitors":
        return argv[1:]
    return None


def main() -> None:
    monitors_args = _monitors_argv(sys.argv[1:])
    if monitors_args is not None:
        from .monitors.cli import main as monitors_main

        sys.exit(monitors_main(monitors_args))
    if sys.argv[1:2] == ["transfer"]:
        from .transfer_cli import main as transfer_main

        sys.exit(transfer_main(sys.argv[2:]))
    if sys.argv[1:2] == ["acp"]:
        from .acp_agent import main as acp_main

        sys.exit(acp_main(sys.argv[2:]))
    if sys.argv[1:2] == ["plugin"]:
        from .cli_plugins import main as plugin_main

        sys.exit(plugin_main(sys.argv[2:]))
    if sys.argv[1:2] == ["import"]:
        from .legacy_import import main as import_main

        sys.exit(import_main(sys.argv[2:]))
    if sys.argv[1:2] == ["setup"]:
        from .setup_cli import main as setup_main

        sys.exit(setup_main(sys.argv[2:]))

    parser = build_parser()
    args = parser.parse_args()
    if args.version:
        print(version_text(as_json=args.json))
        sys.exit(0)
    if args.json:
        parser.error("--json only applies to --version")
    if args.chat and not args.project:
        parser.error("--chat needs --project")

    # Installed before anything else runs: a crash in the embedded browser kills
    # this process without raising a Python exception, and this is what leaves a
    # record of it behind (see opalabotcli/crash_report.py).
    from .crash_report import install as install_crash_reporting
    install_crash_reporting()

    if args.debug:
        from opalabotcli.config import setup_debug_logging
        setup_debug_logging()
        os.environ["OPALABOTCLI_DEBUG"] = "1"

    set_lang(args.lang)

    store = ProjectStore(db_path=args.db)

    if getattr(args, "list_projects", False):
        projects = store.list_projects()
        if not projects:
            T.info("No projects found.")
        else:
            T.section("Existing Projects")
            for p in projects:
                pname = p["project_name"] or p["name"]
                T.console.print(
                    f"  [cyan]{_escape(p['name'])}[/cyan]  [bold]{_escape(pname)}[/bold]  "
                    f"[dim]{_escape(p['project_path'])}  {p['updated_at'][:10]}[/dim]"
                )
        sys.exit(0)

    if getattr(args, "delete", False):
        if store.exists(args.delete):
            store.delete(args.delete)
            T.success(f"Project '{args.delete}' deleted.")
        else:
            T.error(f"Project '{args.delete}' not found.")
        sys.exit(0)

    # A prompt is a one-turn run; the REPL is interactive and cannot carry one.
    if args.prompt:
        prompt = _read_stdin_prompt() if args.prompt == "-" else args.prompt
        if not prompt:
            T.error("Empty prompt.")
            sys.exit(2)
        try:
            project = asyncio.run(resolve_project(store, args))
        except T.AppExit:
            sys.exit(2)
        if prompt.startswith("/"):
            sys.exit(asyncio.run(run_command_once(project, store, prompt, args)))
        sys.exit(asyncio.run(run_once(project, store, prompt, args)))

    try:
        # A fresh install has no model to run on: offer the quick start before
        # the project list, so the project created next already has one.
        from .cli_quickstart import offer_at_startup
        asyncio.run(offer_at_startup())
        project = asyncio.run(resolve_project(store, args, pick=True))
        asyncio.run(repl_loop(project, store, args))
    except KeyboardInterrupt:
        T.warning(_("repl_interrupted"))
        sys.exit(0)
    except T.AppExit:
        T.info(_("exiting"))
        sys.exit(0)


if __name__ == "__main__":
    main()
