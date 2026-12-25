"""REPL command registry and handlers for OpalaBot CLI."""

import asyncio
import json
import os
import re
from dataclasses import dataclass

from .project import ProjectStore, ProjectData
from . import terminal as T
from .i18n import _
from rich.markup import escape as _escape


# ─── REPL state container ─────────────────────────────────────────────────────

class REPLState:
    """The project a command operates on, plus the orchestrator it may need.

    ``renderer`` is the terminal event renderer when the command-line interface
    built this state, and ``None`` when the GUI did (it renders the same events
    itself). Commands that only make sense in a terminal check it.
    """

    def __init__(
        self,
        project: ProjectData,
        store: ProjectStore,
        renderer: object | None = None,
    ):
        self.project = project
        self.store = store
        self.renderer = renderer
        self._memgpt = None
        # The last /compact's result, for the GUI to draw its divider.
        self.last_compaction: dict | None = None
        # Interrupts the running turn (set by `cli.run_turn` while one runs).
        self.cancel_turn = None
        # The chat a command switched to, for the GUI to follow (/clear, /resume).
        self.switched_chat_id: str | None = None
        # `!` commands run since the last message, for the next one (`cli_shell`).
        self.shell_context: list = []

    @property
    def memgpt(self):
        """The fixed MemGPT chat-orchestrator, built on first use.

        Skills-oriented architecture: it both converses and delegates to skills
        via run_skill. Building it seeds memory from the project's history and
        reads every active skill, which is real work -- and most commands never
        touch it. The GUI builds one REPLState per slash command, so `/help` used
        to construct a whole orchestrator to print a list.
        """
        if self._memgpt is None:
            from .memgpt_runtime import build_chat_orchestrator
            self._memgpt = build_chat_orchestrator(self.project, self.store)
        return self._memgpt

    @memgpt.setter
    def memgpt(self, value) -> None:
        self._memgpt = value

    def invalidate_memgpt(self) -> None:
        """Drop the built orchestrator so the next use reflects changed state."""
        self._memgpt = None

    @property
    def display_name(self) -> str:
        return self.project.project_name or self.project.name


# ─── Command registry ─────────────────────────────────────────────────────────

class CommandRegistry:
    """The slash commands, shared by the CLI REPL and the GUI chat.

    Both front-ends dispatch through this one registry
    (``agent_stdin.handle_slash_command`` is the GUI's door), so a command added
    here appears in both. ``cli_only`` marks the ones that do not: a command that
    needs a terminal renderer, or that changes state the GUI tracks in its own
    UI, would be a no-op reporting success there.
    """

    def __init__(self):
        self._cmds: dict[str, tuple] = {}
        self._aliases: dict[str, "CommandAlias"] = {}

    def register(self, *names: str, usage: str = "", description: str = "",
                 cli_only: bool = False, details: str = ""):
        """Register *names* for one handler.

        ``usage`` is the argument shape, ``details`` the worked examples shown
        by ``/help <command>``. A command with subcommands and ``key=value``
        fields cannot be learned from a one-line listing, so the listing points
        at the details instead of trying to carry them.
        """
        def decorator(fn):
            for name in names:
                self._cmds[name] = (fn, usage, description, cli_only, details)
            return fn
        return decorator

    def __contains__(self, cmd: str) -> bool:
        return cmd in self._cmds

    def is_cli_only(self, cmd: str) -> bool:
        entry = self._cmds.get(cmd)
        return bool(entry and entry[3])

    def names(self) -> list[str]:
        """Every registered command name, for shell completion."""
        return sorted(self._cmds)

    def aliases(self, cmd: str) -> list[str]:
        """Every name that reaches the same handler as *cmd*, primary first."""
        handler = self._cmds[cmd][0]
        return [name for name, entry in self._cmds.items() if entry[0] is handler]

    def entry(self, cmd: str) -> dict | None:
        """The full record behind a command name."""
        record = self._cmds.get(cmd)
        if record is None:
            return None
        fn, usage, description, cli_only, details = record
        names = self.aliases(cmd)
        return {
            "name": names[0],
            "aliases": names[1:],
            "usage": usage,
            "description": description,
            "cli_only": cli_only,
            "details": details,
        }

    def entries(self, include_cli_only: bool = True) -> list[dict]:
        """One record per handler, in registration order."""
        seen, result = set(), []
        for name, (fn, _usage, _desc, cli_only, _details) in self._cmds.items():
            if fn in seen:
                continue
            seen.add(fn)
            if cli_only and not include_cli_only:
                continue
            result.append(self.entry(name))
        return result

    def help_lines(self, include_cli_only: bool = True) -> list[tuple[str, str]]:
        return [
            (f"{e['name']} {e['usage']}".strip(), e["description"])
            for e in self.entries(include_cli_only)
        ]

    async def dispatch(self, state: REPLState, cmd: str, args: list[str]) -> str | None:
        fn = self._cmds[cmd][0]
        return await fn(state, args)

    # ── command aliases (PROJECT_DESIGN 2.20.5) ─────────────────────────────

    def define_alias(self, alias: "CommandAlias") -> None:
        """Add *alias*, refusing a name a command or another alias already holds.

        An alias only adds a name: it never replaces what an existing name does.
        """
        problem = self.alias_name_problem(alias.name)
        if problem:
            raise ValueError(problem)
        self._aliases[alias.name] = alias

    def alias_name_problem(self, name: str) -> str:
        """Why *name* cannot become an alias, or ""."""
        if not re.fullmatch(r"/[A-Za-z0-9][A-Za-z0-9_\-]*", name or ""):
            return f"'{name}' is not a command name: write / followed by letters, digits, - or _."
        if name in self._cmds:
            return f"'{name}' is already an OpalaBot command."
        if name in self._aliases:
            return f"'{name}' is already an alias of '{self._aliases[name].target}'."
        return ""

    def remove_alias(self, name: str) -> "CommandAlias | None":
        return self._aliases.pop(name, None)

    def alias(self, name: str) -> "CommandAlias | None":
        return self._aliases.get(name)

    def list_aliases(self) -> list["CommandAlias"]:
        return sorted(self._aliases.values(), key=lambda a: (a.source != "builtin", a.name))

    def expand(self, line: str) -> str:
        """*line* with a leading alias replaced by its command, or *line* unchanged.

        An alias may name another alias; a chain that comes back to itself is
        refused instead of followed.
        """
        seen: list[str] = []
        current = line.strip()
        while current.startswith("/"):
            name, _sep, rest = current.partition(" ")
            alias = None if name in self._cmds else self._aliases.get(name)
            if alias is None:
                return current
            if name in seen:
                raise ValueError("Alias loop: " + " → ".join([*seen, name]))
            seen.append(name)
            current = alias.expand(rest.strip())
        return current


@dataclass(frozen=True)
class CommandAlias:
    """A name that stands for a command line.

    ``target`` is the line run in its place. Arguments typed after the alias
    replace ``{args}`` in it, or are appended when it has no ``{args}``.
    ``source`` is "builtin" for the Claude Code names OpalaBot ships, "user"
    for the user's own (`/alias`).
    """

    name: str
    target: str
    description: str = ""
    source: str = "user"

    def expand(self, args: str) -> str:
        if "{args}" in self.target:
            return self.target.replace("{args}", args).strip()
        return f"{self.target} {args}".strip()


_registry = CommandRegistry()


# ─── Command handlers ─────────────────────────────────────────────────────────

#: Which section of `/help` each command belongs to, in display order.
#:
#: Kept here rather than on each decorator so the order of the listing is
#: explicit and does not depend on which module imported first. A command
#: missing from this map is a bug the help would hide, so a test fails on it.
COMMAND_GROUPS: dict[str, tuple[str, ...]] = {
    "help_group_session": ("/help", "/guide", "/mode", "/cost", "/usage", "/hooks", "/continue", "/alias",
                           "/thoughts", "/tools", "/sandbox", "/exit"),
    "help_group_projects": ("/project", "/list", "/load", "/delete", "/prompt-prefix"),
    "help_group_chats": ("/clear", "/resume", "/rename", "/chat", "/effort", "/history",
                         "/compact", "/clear_chat", "/clear_project_data"),
    "help_group_models": (
        "/connect", "/quickstart", "/model", "/add-provider", "/add-model", "/models", "/providers",
        "/set-provider-field", "/set-model-field", "/remove-provider", "/remove-model",
        "/set-main-model", "/set-worker-model", "/set-team-model", "/set-model-param",
        "/profile", "/num-ctx", "/thinking", "/features", "/temperature", "/image-gen",
    ),
    "help_group_skills": ("/skills", "/lsskills", "/addskill", "/rmskill",
                          "/list_assets", "/load_asset"),
    "help_group_vcs": ("/commit", "/undo", "/checkpoints", "/restoreckp", "/removechk"),
    "help_group_monitors": ("/monitors",),
    "help_group_connectors": ("/connectors", "/plugins"),
}


def _grouped_entries(include_cli_only: bool) -> list[tuple[str, list[dict]]]:
    """`/help` sections, each with the entries that belong to it."""
    available = {e["name"]: e for e in _registry.entries(include_cli_only)}
    groups = []
    for group_key, names in COMMAND_GROUPS.items():
        members = [available.pop(name) for name in names if name in available]
        if members:
            groups.append((group_key, members))
    if available:
        # Anything not placed still has to be reachable.
        groups.append(("help_group_other", list(available.values())))
    return groups


def _print_command(entry: dict, indent: str = "    ") -> None:
    """Name and argument shape on one line, description under it.

    Everything is escaped: a usage string like `[list | show <id>]` is Rich
    markup by accident, and printing it unescaped silently swallowed the
    argument shape of every command that had one -- which is most of the
    commands anyone needs to look up.
    """
    signature = f"{entry['name']} {entry['usage']}".strip()
    alias_note = f"  (also {', '.join(entry['aliases'])})" if entry["aliases"] else ""
    T.console.print(
        f"{indent}{signature}{alias_note}",
        markup=False, highlight=False, soft_wrap=True, style="green",
    )
    if entry["description"]:
        T.console.print(
            f"{indent}    {entry['description']}",
            markup=False, highlight=False, style="dim",
        )


@_registry.register(
    "/help", "/h",
    usage="[command]",
    description="List the commands, or show one command's arguments and examples",
)
async def cmd_help(state: REPLState, args: list[str]) -> str | None:
    include_cli_only = state.renderer is not None
    wanted = " ".join(args).split()

    if wanted:
        name = wanted[0]
        if not name.startswith("/"):
            name = "/" + name
        load_user_aliases()
        alias = _registry.alias(name) if name not in _registry else None
        if alias is not None:
            T.console.print()
            T.console.print(f"  {name}  →  {alias.target}", markup=False, highlight=False, style="green")
            if alias.description:
                T.console.print(f"      {alias.description}", markup=False, highlight=False, style="dim")
            try:
                name = _registry.expand(name).split(maxsplit=1)[0]
            except ValueError as exc:
                T.error(str(exc))
                return "continue"
        entry = _registry.entry(name)
        if entry is None:
            T.error(_("unknown_command", cmd=name))
            return "continue"
        if entry["cli_only"] and not include_cli_only:
            # It exists; it just does nothing here. Saying "unknown" would send
            # the reader looking for a typo they did not make.
            T.error(_("cli_command_cli_only", cmd=name))
            return "continue"
        T.console.print()
        _print_command(entry, indent="  ")
        if entry["details"]:
            T.console.print()
            for line in entry["details"].strip("\n").split("\n"):
                # soft_wrap leaves wrapping to the terminal instead of inserting
                # a break, so a long example line stays one line when copied.
                T.console.print(
                    f"  {line}" if line.strip() else "",
                    markup=False, highlight=False, soft_wrap=True,
                )
        T.console.print()
        return "continue"

    T.console.print(f"\n[cyan]{_('available_commands')}[/cyan]")
    for group_key, members in _grouped_entries(include_cli_only):
        T.console.print(f"\n  [bold]{_(group_key)}[/bold]")
        for entry in members:
            _print_command(entry)
    load_user_aliases()
    _print_aliases(include_cli_only)
    T.console.print(f"\n  [dim]{_escape(_('help_more'))}[/dim]\n")
    return "continue"


@_registry.register(
    "/clear", description="Start a new conversation; earlier chats are kept and /resume reopens them",
    details="Like Claude Code's /clear: the agent starts from an empty conversation,\n"
            "and nothing is deleted. The new chat is named from its first question.\n\n"
            "To empty the current chat instead use /clear_chat; to erase the project's\n"
            "memory and every chat, /clear_project_data.",
)
async def cmd_clear(state: REPLState, args: list[str]) -> str | None:
    if " ".join(args).strip():
        T.error(_escape(_("cli_usage_clear")))
        return "continue"
    if _start_new_chat(state) is None:
        T.error(_("cli_chat_not_found", name=""))
        return "continue"
    T.success(_("cli_clear_new_chat"))
    return "continue"


@_registry.register("/clear_project_data",
                    description="Erase the project's memory and ALL of its chats (asks first)")
async def cmd_clear_project_data(state: REPLState, _args: list[str]) -> None:
    if await T.aconfirm(_("cli_clear_project_data_confirm")):
        state.project = state.store.overwrite(
            state.project.name, state.project.mode, state.project.model,
            state.project.project_name, state.project.project_path,
            state.project.skills, state.project.description,
            worker_model=state.project.worker_model,
            api_key=state.project.api_key,
            api_base=state.project.api_base,
            worker_api_key=state.project.worker_api_key,
            worker_api_base=state.project.worker_api_base,
            model_params=state.project.model_params,
            use_shared_memory=state.project.use_shared_memory,
            user_memory_mode=state.project.user_memory_mode,
        )
        state.invalidate_memgpt()
        from .archival import clear_archival
        clear_archival(state.project.name)
        # Every chat is gone, so no stored measurement describes anything.
        from .token_usage import reset_context_usage
        reset_context_usage()
        T.success(_("cli_clear_project_data_done"))
    else:
        T.warning(_("cli_action_cancelled"))

@_registry.register("/clear_chat", description="Clear only the current chat's history and its isolated memory (if any)")
async def cmd_clear_chat(state: REPLState, _args: list[str]) -> None:
    chat_id = getattr(state.project, "current_chat_id", "")
    if not chat_id:
        T.info(_("cli_no_chats"))
        return
    if await T.aconfirm(f"Are you sure you want to clear chat '{chat_id}' history?"):
        from .chat_ops import clear_chat
        state.project = clear_chat(state.project, state.store, chat_id)
        state.invalidate_memgpt()
        T.success(f"Chat '{chat_id}' cleared.")
    else:
        T.warning(_("cli_action_cancelled"))



@_registry.register(
    "/rename", usage="[name]", description="Rename the current chat (no name: title it from its conversation)",
    details='Examples:\n  /rename "Chapter 3 review"   give this chat a name\n'
            '  /rename                      let the model title it from the conversation\n\n'
            'The project is renamed with /project rename <name>.',
)
async def cmd_rename(state: REPLState, args: list[str]) -> str | None:
    await _rename_current_chat(state, " ".join(args).strip().strip('"\''))
    return "continue"


def _rename_project(state: REPLState, new_name: str) -> None:
    if state.store.rename(state.project.name, new_name):
        state.project.name = new_name
        state.store.save(state.project)
        T.success(_("cli_project_renamed", name=new_name))
    else:
        T.error(_("cli_project_name_taken", name=new_name))


@_registry.register("/list", description="List all projects")
async def cmd_list(state: REPLState, _args: list[str]) -> None:
    projects = state.store.list_projects()
    if not projects:
        T.info("No projects found.")
    else:
        T.console.print(f"\n[dim]Existing projects:[/dim]")
        for p in projects:
            pname = p["project_name"] or p["name"]
            T.console.print(
                f"  [cyan]{_escape(p['name'])}[/cyan]  "
                f"[bold]{_escape(pname)}[/bold]  "
                f"[dim]{_escape(p['project_path'])}  {p['updated_at'][:10]}  mode={p['mode']}[/dim]"
            )
        T.console.print()


def warn_if_project_dir_unusable(project: ProjectData) -> bool:
    """Say, once on opening, when the project's folder cannot hold its state.

    A project created before the folder was checked otherwise surfaces only as "Permission denied" on
    ``<folder>/.opalabotcli`` during every turn. A folder that no longer exists is
    left alone: probing it would recreate it.
    """
    from .config import project_dir_error
    path = project.project_path or ""
    if not os.path.isdir(path):
        return False
    problem = project_dir_error(path)
    if not problem:
        return False
    T.error(problem)
    T.console.print(f"[dim]{_escape(_('cli_project_dir_unusable_hint'))}[/dim]")
    return True


def _switch_project(state: REPLState, project: ProjectData) -> None:
    from .tools import set_project_context
    state.project = project
    set_project_context(state.project, state.store)
    # Drop the MemGPT so the next turn rebuilds it for the newly loaded
    # project (re-scopes file tools, reseeds memory from its history).
    state.invalidate_memgpt()


@_registry.register("/load", usage="[name]", description="Load another project (bare, in the terminal: choose from the list)")
async def cmd_load(state: REPLState, args: list[str]) -> str | None:
    if not args or not args[0].strip():
        # The terminal gets the project list the window shows; the desktop
        # chat's command box has no keyboard prompt to show it with.
        if state.renderer is None:
            T.error("Usage: /load <name>")
            return "continue"
        return await _load_from_list(state)
    name = args[0].strip('"\'')
    if not state.store.exists(name):
        T.error(f"Project '{name}' not found.")
        return "continue"
    loaded = state.store.load(name)
    if loaded:
        _switch_project(state, loaded)
        T.success(f"Project '{name}' loaded.")
        T.console.print(f"  [dim]Skills: {', '.join(state.project.skills)}[/dim]")
        warn_if_project_dir_unusable(state.project)
        if state.project.request and state.project.plan_text and not state.project.results:
            T.warning(_("pending_demand", request=state.project.request[:50]))
    else:
        T.error(f"Project '{name}' not found.")


async def _load_from_list(state: REPLState) -> str:
    """Pick the project to switch to from the registered ones."""
    entries = {}
    for p in state.store.list_projects():
        if p["name"] == state.project.name:
            continue
        path = os.path.abspath(os.path.expanduser(p.get("project_path") or ""))
        label = f"{p.get('project_name') or p['name']}  —  {path}"
        if not os.path.isdir(path):
            label += f"  {_('cli_picker_folder_missing')}"
        entries[label] = (p["name"], path)
    if not entries:
        T.info(_("cli_load_no_other_project"))
        return "continue"
    try:
        picked = T.choose(_("cli_picker_title"), list(entries))
    except (T.UserCancelled, EOFError):
        T.warning(_("cli_action_cancelled"))
        return "continue"
    name, path = entries[picked]
    if not os.path.isdir(path):
        T.error(_("cli_project_dir_missing", path=path))
        T.console.print(f"[dim]{_escape(_('cli_project_dir_missing_hint', project_key=name))}[/dim]")
        return "continue"
    return await cmd_load(state, [name])


@_registry.register(
    "/project", usage="[new | rename <name>]", cli_only=True,
    description="Show the current project, create a new one, or rename this one",
    details="Examples:\n  /project                 name, folder and model of the current project\n"
            "  /project new             create a project interactively and switch to it\n"
            "  /project rename thesis   rename the current project\n\n"
            "Other projects: /list, /load <name>, /delete.",
)
async def cmd_project(state: REPLState, args: list[str]) -> str | None:
    words = " ".join(args).split(maxsplit=1)
    sub = words[0].lower() if words else ""
    if not sub:
        T.console.print(f"\n[dim]Project '{_escape(state.display_name)}' ({_escape(state.project.name)}):[/dim]")
        T.console.print(f"  [cyan]folder[/cyan]  {_escape(state.project.project_path or '')}")
        T.console.print(f"  [cyan]model[/cyan]   {_escape(_describe_main_model(state.project))}")
        T.console.print(f"  [cyan]mode[/cyan]    {_escape(state.project.mode or '')}\n")
        return "continue"
    if sub == "rename":
        new_name = words[1].strip().strip('"\'') if len(words) > 1 else ""
        if not new_name:
            T.error(_escape(_("cli_usage_project")))
            return "continue"
        _rename_project(state, new_name)
        return "continue"
    if sub != "new":
        T.error(_escape(_("cli_usage_project")))
        return "continue"
    import types
    from .cli import _create_project
    try:
        created = await _create_project(state.store, types.SimpleNamespace(mode=None, model=None))
    except T.UserCancelled:
        T.warning(_("cli_action_cancelled"))
        return "continue"
    _switch_project(state, created)
    T.console.print(f"  [dim]Path:   {_escape(created.project_path)}[/dim]")
    return "continue"


@_registry.register("/delete", usage="<name>", description="Delete a project")
async def cmd_delete(state: REPLState, args: list[str]) -> str | None:
    if not args:
        T.error("Usage: /delete <name>")
        return "continue"
    name = args[0].strip('"\'')
    if not state.store.exists(name):
        T.error(f"Project '{name}' not found.")
        return "continue"
    
    project_to_delete = state.store.load(name)
    state.store.delete(name)

    import os
    import shutil
    if project_to_delete and project_to_delete.project_path and os.path.exists(project_to_delete.project_path):
        if await T.aconfirm(_("delete_dir_confirm", path=project_to_delete.project_path), default=False):
            try:
                shutil.rmtree(project_to_delete.project_path)
                T.success(_("dir_deleted", path=project_to_delete.project_path))
            except Exception as e:
                T.error(_("dir_delete_failed", err=str(e)))
        else:
            opalabot_dir = os.path.join(project_to_delete.project_path, ".opalabotcli")
            if os.path.exists(opalabot_dir):
                try:
                    shutil.rmtree(opalabot_dir)
                    T.success(_("vcs_deleted"))
                except Exception as e:
                    T.error(_("vcs_delete_failed", err=str(e)))

    T.success(f"Project '{name}' deleted.")
    if state.project.name == name:
        T.info("Current project was deleted. Please restart OpalaBot.")
        return "break"


def _rebuild_memgpt(state: REPLState) -> None:
    """Drop the MemGPT so a skills.yaml or model change takes effect immediately."""
    state.invalidate_memgpt()


@_registry.register("/lsskills", description="List active skills for this project")
async def cmd_lsskills(state: REPLState, _args: list[str]) -> None:
    from .skills import active_skills
    T.console.print(f"\n[dim]Active skills for this project:[/dim]")
    for s in active_skills(state.project.project_path):
        T.console.print(f"  [cyan]{s['name']}[/cyan]  [dim]{s['description']}[/dim]")
    T.console.print()


@_registry.register("/skills", description="List all available skills (active marked with *)")
async def cmd_skills(state: REPLState, _args: list[str]) -> None:
    from .skills import discover_skills, active_skills
    discovered = discover_skills(state.project.project_path)
    active_names = {s["name"] for s in active_skills(state.project.project_path)}
    if not discovered:
        T.info("No skills found.")
        return
    T.console.print(f"\n[dim]Available skills:[/dim]")
    for s in discovered:
        mark = "[green]*[/green] " if s["name"] in active_names else "  "
        T.console.print(f"  {mark}[cyan]{s['name']}[/cyan]  [dim]{s['description']}[/dim]")
    T.console.print(f"\n[dim]([green]*[/green] = active in this project)[/dim]\n")


@_registry.register("/addskill", usage="<name>", description="Add a skill to this project")
async def cmd_addskill(state: REPLState, args: list[str]) -> str | None:
    from .skills import add_skill_to_project
    if not args:
        T.error("Usage: /addskill <skill_name>")
        return "continue"
    skill_name = args[0].strip().lower()
    changed, msg = add_skill_to_project(state.project.project_path, skill_name)
    if changed:
        _rebuild_memgpt(state)
        T.success(msg)
    else:
        T.info(msg)


@_registry.register("/rmskill", usage="<name>", description="Remove a skill from this project")
async def cmd_rmskill(state: REPLState, args: list[str]) -> str | None:
    from .skills import remove_skill_from_project
    if not args:
        T.error("Usage: /rmskill <skill_name>")
        return "continue"
    skill_name = args[0].strip().lower()
    changed, msg = remove_skill_from_project(state.project.project_path, skill_name)
    if changed:
        _rebuild_memgpt(state)
        T.success(msg)
    else:
        T.info(msg)


# ─── Model commands ───────────────────────────────────────────────────────────

_CATALOG_ACTIONS = ("list", "show", "add", "set", "remove")


@_registry.register(
    "/models",
    usage="[list | show <id> | add key=value... | set <id> key=value... | remove <id>]",
    description="Show the models this project uses, or manage the model catalog",
    details='A usable model is two records: a provider connection holding the\ncredentials (/providers), and a catalog entry naming a model under it.\n\nExamples:\n  /models                                  what this project runs on\n  /models list                             every model in the catalog\n  /models show ollama/gemma4:26b           one entry in full\n  /models add name=gemma4:26b connection=ollama-gil num_ctx=65000 supports_thinking=true\n  /models add name=gpt-4o-mini connection=openai temperature=0.3\n  /models set ollama/gemma4:26b profile=concise features=web,read,write\n  /models remove ollama/gemma4:26b\n\nThen point the project at it with /set-main-model <id>.\n\nFields: name, connection (=connection_id), id, num_ctx (=context),\n  supports_thinking (=thinking), requires_single_system_message,\n  prompt_profile (=profile: detailed|concise), prompt_features (=features:\n  comma-separated web, memory, read, write, commands, documents,\n  images, skills, agents, monitors, connectors, catalog, ask, or none),\n  orchestrator_policy (=policy: direct|delegate), temperature, max_tokens, seed, top_p, top_k, min_p,\n  frequency_penalty, presence_penalty, repetition_penalty, reasoning_effort,\n  supported_reasoning_efforts (=efforts: comma-separated levels of low,\n  medium, high, xhigh, max that the provider accepts; none clears),\n  supports_image_generation, image_route, supports_speech_synthesis, speech_route.\n\nAny other field is refused, so a typo cannot become an invisible setting.\nA parameter you do want sent to the provider is written extra.<name>=<value>,\nfor example extra.keep_alive=30m. Quote values with spaces.',
)
async def cmd_models(state: REPLState, _args: list[str]) -> None:
    # With a subcommand this is the catalog (opalabotcli/cli_catalog.py); bare, it
    # answers the question it always answered -- what this project runs on.
    parts = " ".join(_args).split()
    if parts and parts[0].lower() in _CATALOG_ACTIONS:
        from .cli_catalog import catalog_models
        return await catalog_models(state, parts[0].lower(), parts[1:])

    # What a turn actually runs on: no main model means the turn refuses to
    # start (agent_stdin), and an unset worker follows the main model
    # (config.resolve_agent_model). A built-in default shown here instead read
    # as a model the user had configured.
    from .project import resolve_chat_models
    resolution = resolve_chat_models(state.project)
    main_model = _describe_main_model(state.project)
    alt_model = resolution.worker_model or resolution.model or _("cli_model_not_set")
    alt_origin = (
        _(_MODEL_SOURCE_KEYS[resolution.worker_source])
        if resolution.worker_source in _MODEL_SOURCE_KEYS
        else _("cli_worker_follows_main")
    )
    T.console.print(f"\n[dim]Models for project '{state.display_name}':[/dim]")
    T.console.print(f"  [cyan]main[/cyan]        {main_model}")
    T.console.print(f"  [cyan]worker[/cyan]      {alt_model}  [dim]({alt_origin})[/dim]")
    team_model = str(getattr(state.project, "team_model", "") or "")
    T.console.print(
        f"  [cyan]team[/cyan]        {team_model or alt_model}"
        + ("" if team_model else "  [dim](follows the worker model)[/dim]")
    )
    params = getattr(state.project, "model_params", {})
    if params:
        T.console.print(f"  [cyan]parameters[/cyan]")
        for k, v in params.items():
            T.console.print(f"    {k}: {v}")
    T.console.print(
        f"\n[dim]Change with /set-main-model <id>, /set-worker-model <id>, "
        f"/set-team-model <id>, or /set-model-param <name> <value>.[/dim]"
    )
    T.console.print(
        f"[dim]{_('cli_models_catalog_hint')}[/dim]\n"
    )


_MODEL_SOURCE_KEYS = {
    "chat": "cli_model_source_chat",
    "project": "cli_model_source_project",
    "global": "cli_model_source_global",
}


def _describe_main_model(project) -> str:
    """The model the current chat runs on, and where it comes from."""
    from .project import resolve_chat_models
    resolution = resolve_chat_models(project)
    if not resolution.model:
        return _("cli_model_not_set")
    return f"{resolution.model} ({_(_MODEL_SOURCE_KEYS[resolution.model_source])})"


def _warn_if_not_in_catalog(model_id: str) -> None:
    """Say when a model id has no catalog entry behind it.

    The id is still stored: a model reachable through credentials in the
    environment runs without one. But a mistyped id used to be accepted in
    silence and fail only on the next message, as a connection error.
    """
    from .models_store import get_model_by_runtime_id
    if get_model_by_runtime_id(model_id) is None:
        from .cli_catalog import report_unknown_model
        report_unknown_model(model_id, _("cli_model_not_in_catalog", id=model_id))


@_registry.register("/set-main-model", usage="<model_id>",
                    description="Set the project's default main model")
async def cmd_set_main_model(state: REPLState, args: list[str]) -> str | None:
    if not args:
        T.error("Usage: /set-main-model <model_id>  (e.g. ollama/gemma4:latest)")
        return "continue"
    model_id = args[0].strip()
    _warn_if_not_in_catalog(model_id)
    state.project.model = model_id
    state.store.save(state.project)
    _rebuild_memgpt(state)
    T.success(f"Default main model set to '{model_id}' for this project.")


@_registry.register("/set-worker-model", usage="<model_id>",
                    description="Set the worker model for this project (the model helpers run on)")
async def cmd_set_worker_model(state: REPLState, args: list[str]) -> str | None:
    if not args:
        T.error("Usage: /set-worker-model <model_id>  (e.g. gemini/gemini-2.0-flash)")
        return "continue"
    model_id = args[0].strip()
    _warn_if_not_in_catalog(model_id)
    state.project.worker_model = model_id
    state.store.save(state.project)
    _rebuild_memgpt(state)
    T.success(f"Worker model set to '{model_id}' for this project.")


@_registry.register("/set-team-model", usage="<model_id | none>",
                    description="Set the model every agent of a team runs on ('none' follows the worker model)")
async def cmd_set_team_model(state: REPLState, args: list[str]) -> str | None:
    if not args:
        T.error("Usage: /set-team-model <model_id | none>")
        return "continue"
    from .project import validated_team_model

    raw = args[0].strip()
    try:
        model_id = validated_team_model("" if raw.lower() == "none" else raw)
    except ValueError as exc:
        T.error(str(exc))
        return "continue"
    state.project.team_model = model_id
    state.store.save(state.project)
    if model_id:
        T.success(f"Team model set to '{model_id}' for this project.")
    else:
        T.success("Teams in this project now run on the worker model.")


def _parse_model_param_value(val_str: str):
    """Infer the Python type of a model parameter value from its string representation.

    Priority: bool literals → int → float → string.
    Returns the typed value or raises ValueError with a descriptive message.
    """
    low = val_str.lower()
    if low in {"true", "on", "yes"}:
        return True
    if low in {"false", "off", "no"}:
        return False
    if low == "null" or low == "none":
        return None
    try:
        return int(val_str)
    except ValueError:
        pass
    try:
        return float(val_str)
    except ValueError:
        pass
    # Validate: reject values that look like typos (contain spaces, control chars)
    if not val_str.isprintable():
        raise ValueError("Value contains non-printable characters")
    return val_str


# Parameters a project must not carry, with the place that actually owns them.
# Storing one here would be dead configuration: the resolver never reads it back,
# so a silent write would look like a setting the user had made.
_MODEL_PARAMS_OWNED_ELSEWHERE = {
    "think": (
        "thinking is a per-model capability, not a project setting: enable "
        "'supports_thinking' on the model's catalog entry (Edit Models, or "
        "/models) and every project using that model reasons"
    ),
}

# Inference parameters moved to the model catalog. `sanitize_model_params` drops
# them on save, so accepting one here would print a success line for a value that
# never persists -- the silent behavior substitution this map exists to prevent.
# `num_ctx` is absent on purpose: it is still a project-level budgeting override.
for _catalog_owned_param in (
    "temperature", "max_tokens", "seed", "top_p", "top_k", "min_p",
    "frequency_penalty", "presence_penalty", "repetition_penalty",
    "reasoning_effort",
):
    _MODEL_PARAMS_OWNED_ELSEWHERE[_catalog_owned_param] = (
        "it is a per-model inference parameter, not a project setting: set it "
        "on the model's catalog entry (Edit Models, or /models) and every "
        "project using that model inherits it"
    )
del _catalog_owned_param


@_registry.register("/set-model-param", usage="<param_name> <value>",
                    description="Set a per-project model parameter (e.g. num_ctx, stop, stream). Inference parameters such as temperature live on the model's catalog entry.")
async def cmd_set_model_param(state: REPLState, args: list[str]) -> str | None:
    if len(args) < 2:
        T.error("Usage: /set-model-param <param_name> <value>\n"
                "Accepts any parameter supported by LiteLLM/Ollama.\n"
                "Values are auto-typed: integers, floats, booleans (true/false/on/off/yes/no), or strings.")
        return "continue"

    param = args[0].strip()
    val_str = " ".join(args[1:]).strip()

    if not param or not param.replace("_", "").replace("-", "").isalnum():
        T.error(f"Invalid parameter name '{param}'. Use only letters, digits, underscores and hyphens.")
        return "continue"

    if param in _MODEL_PARAMS_OWNED_ELSEWHERE:
        T.error(
            f"'{param}' cannot be set per project: "
            f"{_MODEL_PARAMS_OWNED_ELSEWHERE[param]}."
        )
        return "continue"

    try:
        val = _parse_model_param_value(val_str)
    except ValueError as e:
        T.error(f"Invalid value for '{param}': {e}")
        return "continue"

    if not hasattr(state.project, "model_params") or state.project.model_params is None:
        state.project.model_params = {}

    state.project.model_params[param] = val
    try:
        state.store.save(state.project)
        _rebuild_memgpt(state)
    except Exception as e:
        # Roll back the in-memory change so the project stays consistent
        state.project.model_params.pop(param, None)
        T.error(
            f"Failed to apply parameter '{param}': {e}\n"
            "The parameter was not saved. Check the value and try again."
        )
        return "continue"
    T.success(f"Model parameter '{param}' set to {repr(val)} for this project.")


@_registry.register(
    "/load_asset",
    usage="<type> <desc|id|*>",
    description="Install an asset from the AssetStore into the active project. type=skill|template, desc=id/description or * for all.",
)
async def cmd_load_asset(state: REPLState, args: list[str]) -> str | None:
    from .assetstore import find_assets, install_asset, VALID_TYPES

    if len(args) < 2:
        T.error(
            "Usage: /load_asset <type> <desc|id|*>\n"
            f"  type: {', '.join(sorted(VALID_TYPES))}\n"
            "  desc: asset id, description, or * to install all of the type"
        )
        return "continue"

    asset_type = args[0].strip().lower()
    desc = " ".join(args[1:]).strip()

    if asset_type not in VALID_TYPES:
        T.error(f"Unknown type '{asset_type}'. Must be one of: {', '.join(sorted(VALID_TYPES))}")
        return "continue"

    matches = find_assets(asset_type, desc)
    if not matches:
        if desc == "*":
            T.warning(f"No {asset_type} assets found in the AssetStore.")
        else:
            T.warning(f"No {asset_type} asset matching '{desc}' found in the AssetStore.")
        return "continue"

    project_path = state.project.project_path
    installed = []
    errors = []
    from .assetstore import install_skill_with_requirements

    for meta in matches:
        try:
            if asset_type == "skill":
                # With the skills it requires (`requires` in its metadata).
                installed.extend(msg for _, msg in install_skill_with_requirements(meta, project_path))
            else:
                installed.append(install_asset(meta, project_path))
        except Exception as e:
            errors.append(f"{meta.get('id', '?')}: {e}")

    for msg in installed:
        T.success(f"Installed: {msg}")
    for err in errors:
        T.error(f"Failed: {err}")

    if installed and asset_type == "skill":
        T.console.print(
            "[dim]Tip: use /addskill <name> to activate the skill in this project; a skill "
            "installed with the skills it requires needs each of them active too.[/dim]"
        )

    return "continue"


@_registry.register("/list_assets",
    usage="[type]",
    description="List available assets in the AssetStore. type=skill|template (optional).")
async def cmd_list_assets(_state: REPLState, args: list[str]) -> str | None:
    from .assetstore import list_assets, VALID_TYPES

    asset_type = args[0].strip().lower() if args else None
    if asset_type and asset_type not in VALID_TYPES:
        T.error(f"Unknown type '{asset_type}'. Must be one of: {', '.join(sorted(VALID_TYPES))}")
        return "continue"

    assets = list_assets(asset_type)
    if not assets:
        T.warning("No assets found in the AssetStore.")
        return "continue"

    T.console.print(f"\n[cyan]{_('available_commands')}[/cyan]".replace("commands", "assets"))
    for a in sorted(assets, key=lambda x: (x.get("type", ""), x.get("id", ""))):
        label = f"{a.get('id', '?')} [{a.get('type', '')}]"
        T.console.print(f"  [green]{label:<40}[/green] {a.get('desc', '')}")
    T.console.print()
    return "continue"


@_registry.register("/undo", description=_("undo_desc"))
async def cmd_undo(state: REPLState, _args: list[str]) -> str | None:
    from .vcs import get_vcs_strategy
    from .config import get_git_strategy
    vcs = get_vcs_strategy(get_git_strategy(), state.project.project_path)
    try:
        vcs.setup()
    except Exception as e:
        T.error(f"Failed to setup VCS: {e}")
    success, msg = vcs.undo_last()
    if success:
        T.success(_("undo_success"))
    else:
        T.error(_("undo_fail") + f" ({msg})")
    return "continue"


@_registry.register("/commit", usage="<message>", description=_("commit_desc"))
async def cmd_commit(state: REPLState, args: list[str]) -> str | None:
    if not args:
        T.error("Usage: /commit <message>")
        return "continue"
    message = " ".join(args).strip('"\'')
    from .vcs import get_vcs_strategy
    from .config import get_git_strategy
    vcs = get_vcs_strategy(get_git_strategy(), state.project.project_path)
    try:
        vcs.setup()
    except Exception as e:
        T.error(f"Failed to setup VCS: {e}")
    success, msg = vcs.manual_commit(message)
    if success:
        T.success(_("commit_success"))
    else:
        T.error(_("commit_fail", err=msg))
    return "continue"


@_registry.register("/checkpoints", description="List all checkpoints (commits) in the shadow git")
async def cmd_checkpoints(state: REPLState, _args: list[str]) -> str | None:
    from .vcs import get_vcs_strategy
    from .config import get_git_strategy
    vcs = get_vcs_strategy(get_git_strategy(), state.project.project_path)
    try:
        vcs.setup()
    except Exception as e:
        T.error(f"Failed to setup VCS: {e}")
    success, msg = vcs.list_checkpoints()
    if success:
        T.info("Checkpoints:")
        T.console.print(msg)
    else:
        T.error(f"Failed to list checkpoints: {msg}")
    return "continue"


@_registry.register("/restoreckp", usage="<checkpoint_id>", description="Restore the project to a specific checkpoint")
async def cmd_restoreckp(state: REPLState, args: list[str]) -> str | None:
    if not args:
        T.error("Usage: /restoreckp <checkpoint_id>")
        return "continue"
    checkpoint_id = args[0].strip()
    from .vcs import get_vcs_strategy
    from .config import get_git_strategy
    vcs = get_vcs_strategy(get_git_strategy(), state.project.project_path)
    try:
        vcs.setup()
    except Exception as e:
        T.error(f"Failed to setup VCS: {e}")
        
    if await T.aconfirm(f"Are you sure you want to restore to checkpoint '{checkpoint_id}'? This will discard all current changes.", default=False):
        success, msg = vcs.restore_checkpoint(checkpoint_id)
        if success:
            T.success(msg)
        else:
            T.error(msg)
    else:
        T.warning(_("cli_action_cancelled"))
    return "continue"


@_registry.register("/removechk", usage="<checkpoint_id>", description="Remove a specific checkpoint from history")
async def cmd_removechk(state: REPLState, args: list[str]) -> str | None:
    if not args:
        T.error("Usage: /removechk <checkpoint_id>")
        return "continue"
    checkpoint_id = args[0].strip()
    from .vcs import get_vcs_strategy
    from .config import get_git_strategy
    vcs = get_vcs_strategy(get_git_strategy(), state.project.project_path)
    try:
        vcs.setup()
    except Exception as e:
        T.error(f"Failed to setup VCS: {e}")
        
    if await T.aconfirm(f"Are you sure you want to remove checkpoint '{checkpoint_id}'?", default=False):
        success, msg = vcs.remove_checkpoint(checkpoint_id)
        if success:
            T.success(msg)
        else:
            T.error(msg)
    else:
        T.warning(_("cli_action_cancelled"))
    return "continue"


@_registry.register("/history", usage="[n]", description="Show conversation history (last n messages, default all)")
async def cmd_history(state: REPLState, args: list[str]) -> str | None:
    limit: int | None = None
    if args:
        try:
            limit = int(args[0])
            if limit <= 0:
                T.error(_escape("Usage: /history [n]  — n must be a positive integer"))
                return "continue"
        except ValueError:
            T.error(_escape("Usage: /history [n]  — n must be a positive integer"))
            return "continue"

    history = state.project.history
    if not history:
        T.info("No conversation history for this project.")
        return "continue"

    messages = history[-limit:] if limit else history
    total = len(history)
    showing = len(messages)

    T.console.print(
        f"\n[dim]Conversation history for '{_escape(state.display_name)}' "
        f"— showing {showing} of {total} message(s):[/dim]\n"
    )

    role_styles = {"user": "bold cyan", "assistant": "bold green"}
    role_labels = {"user": "You", "assistant": "OpalaBot"}

    for i, msg in enumerate(messages, start=total - showing + 1):
        role = msg.get("role", "unknown")
        content = msg.get("content", "")
        style = role_styles.get(role, "bold yellow")
        label = role_labels.get(role, role.capitalize())

        # Truncate very long messages for readability
        display = content if len(content) <= 500 else content[:497] + "..."
        T.console.print(f"[{style}][{i}] {label}:[/{style}] {_escape(display)}\n")

    T.console.print(f"[dim]{'─' * 40}[/dim]\n")
    return "continue"


# ─── Turn and session commands ────────────────────────────────────────────────

_MODES = ("auto", "plan", "edit")


@_registry.register("/mode", usage="[auto | plan | edit]",
                    description="Show or set how much the agent may do on its own",
                    details='Examples:\n  /mode                 show the current mode\n  /mode auto            act freely, no questions\n  /mode plan            read-only until you approve a plan\n  /mode edit            ask before each change\n\nThe mode is stored on the project, so the desktop app sees the same value.')
async def cmd_mode(state: REPLState, args: list[str]) -> str | None:
    if not args:
        T.info(_("cli_mode_current", mode=state.project.mode))
        return "continue"
    mode = args[0].strip().lower()
    if mode not in _MODES:
        T.error(_escape(_("cli_usage_mode")))
        return "continue"
    set_project_mode(state, mode, "the CLI's /mode command")
    T.success(_("cli_mode_set", mode=mode))
    return "continue"


def set_project_mode(state: REPLState, mode: str, source: str) -> None:
    """Store *mode* on the project and record who changed it (`/mode`, Shift+Tab)."""
    if mode not in _MODES:
        raise ValueError(f"unknown mode: {mode}")
    previous_mode = state.project.mode
    state.project.mode = mode
    state.store.save(state.project)
    state.store.record_mode_change(state.project, previous_mode, source)
    # The mode is read from the live session object by the tool permission gate
    # (opalabotcli/tools.py), so the context has to be re-pointed at the saved project.
    from .tools import set_project_context
    set_project_context(state.project, state.store)


def _find_chat(chats: list[dict], needle: str) -> dict | None:
    """The chat *needle* names: its id, its whole name, or the start of its name."""
    wanted = needle.strip().strip('"\'')
    lowered = wanted.lower()
    return next((c for c in chats if c["id"] == wanted or c["name"].lower() == lowered), None) \
        or next((c for c in chats if lowered and c["name"].lower().startswith(lowered)), None)


def _open_chat(state: REPLState, chat_id: str) -> str | None:
    """Make *chat_id* the chat the commands and turns use; its name, or None if it is gone."""
    from .tools import set_project_context

    loaded = state.store.load(state.project.name, chat_id=chat_id)
    if loaded is None:
        return None
    state.project = loaded
    set_project_context(state.project, state.store)
    state.invalidate_memgpt()
    state.switched_chat_id = chat_id
    return next((c["name"] for c in (loaded.chats or []) if c["id"] == chat_id), chat_id)


def _start_new_chat(state: REPLState, name: str = "") -> str | None:
    """Create a chat and switch to it.

    Without *name* it starts as the desktop's "+" makes it: the default name,
    retitled from the first question.
    """
    import uuid

    chat_id = str(uuid.uuid4())
    if name:
        state.store.create_chat(state.project.name, chat_id, name)
    else:
        state.store.create_chat(state.project.name, chat_id, _("default_chat_name"), auto_title_pending=True)
    return _open_chat(state, chat_id)


async def _rename_current_chat(state: REPLState, new_name: str) -> None:
    """Name the current chat *new_name*, or title it from its conversation when empty."""
    chat_id = state.project.current_chat_id
    if not chat_id:
        T.info(_("cli_no_chats"))
        return
    if new_name:
        state.store.rename_chat(state.project.name, chat_id, new_name)
        name = new_name
    else:
        from .chat_title import auto_title_chat
        from .config import collect_model_notices
        try:
            with collect_model_notices() as model_notices:
                try:
                    res = await auto_title_chat(state.store, state.project.name, chat_id, force=True)
                finally:
                    for notice in model_notices:
                        T.warning(notice)
        except Exception as exc:
            T.error(_("cli_chat_rename_failed", error=exc))
            return
        if not (res.get("renamed") and res.get("name")):
            T.info(_("cli_chat_rename_needs_messages") if res.get("reason") == "no_messages"
                   else _("cli_chat_not_renamed"))
            return
        name = res["name"]
    _open_chat(state, chat_id)
    T.success(_("cli_chat_renamed", name=name))


def _print_chats(state: REPLState, chats: list[dict]) -> None:
    T.console.print(f"\n[dim]{_('cli_chats_header')}[/dim]")
    for chat in chats:
        mark = "[green]*[/green]" if chat["id"] == state.project.current_chat_id else " "
        T.console.print(f"  {mark} [cyan]{_escape(chat['name'])}[/cyan]  [dim]{chat['id']}[/dim]")
    T.console.print()


@_registry.register("/chat", usage="[list | new [name] | switch <name> | auto-rename]",
                    description="List, create, switch, or auto-rename the chat this project is talking in",
                    cli_only=True, details='Examples:\n  /chat                                    list this project\'s chats\n  /chat new                                start a new chat, named from its first question\n  /chat new "Chapter 3 review"             create one with that name and switch to it\n  /chat switch "Chapter 3"                 switch by name (a prefix is enough)\n  /chat switch 7ac7a997-6a13-435f-8ad1     switch by id\n  /chat auto-rename                        rename the current chat from its conversation\n\nThe Claude Code names work too: /clear starts a new chat, /resume picks\none from a list, /rename names the current one. Each chat keeps its own\nhistory and working context. To empty the current one use /clear_chat;\n/clear_project_data erases every chat in the project.')
async def cmd_chat(state: REPLState, args: list[str]) -> str | None:
    parts = " ".join(args).split()
    action = parts[0].lower() if parts else "list"
    rest = " ".join(parts[1:]).strip()
    chats = list(getattr(state.project, "chats", []) or [])

    if action == "list":
        if not chats:
            T.info(_("cli_no_chats"))
        else:
            _print_chats(state, chats)
        return "continue"
    if action == "auto-rename":
        await _rename_current_chat(state, "")
        return "continue"
    if action in ("new", "create"):
        name = _start_new_chat(state, rest.strip('"\''))
        if name is not None:
            T.success(_("cli_chat_created", name=name))
        return "continue"
    if action == "switch" and rest:
        match = _find_chat(chats, rest)
        if match is None:
            T.error(_("cli_chat_not_found", name=rest))
            return "continue"
        name = _open_chat(state, match["id"])
        if name is None:
            T.error(_("cli_chat_not_found", name=rest))
        else:
            T.success(_("cli_chat_switched", name=name))
        return "continue"
    T.error(_escape(_("cli_usage_chat")))
    return "continue"


def main_agent_model(project) -> str:
    """The model the chat's main agent runs on, resolved as `build_chat_orchestrator` does."""
    from .config import get_agent_model

    return get_agent_model(
        "memgpt",
        get_agent_model("chat_agent", project.active_model or "", purpose="the chat agent"),
        purpose="the chat agent",
    )


def catalog_entry(model: str) -> dict | None:
    """The catalog entry behind *model* (a catalog id or a runtime id)."""
    from .models_store import get_model, get_model_by_runtime_id, resolve_runtime_model_id

    if not model:
        return None
    return get_model(model) or get_model_by_runtime_id(resolve_runtime_model_id(model))


def chat_effort_levels(project) -> tuple[list[str], bool]:
    """``(levels the chat's models accept, whether any of them reasons)``.

    The effort reaches every reasoning model of the chat at once -- the main
    agent's and the workers' -- so a level is offered only when each accepts it.
    """
    from .config import get_agent_model
    from .reasoning_effort import offered_reasoning_efforts

    worker = get_agent_model("worker", project.active_worker_model or project.active_model or "")
    reasoning = [
        entry for entry in map(catalog_entry, (main_agent_model(project), worker))
        if entry and entry.get("supports_thinking")
    ]
    return offered_reasoning_efforts(
        entry.get("supported_reasoning_efforts") for entry in reasoning
    ), bool(reasoning)


@_registry.register("/effort", usage="[default | low | medium | high | xhigh | max]",
                    description="Choose the reasoning effort of this chat",
                    cli_only=True, details="\n".join((
                        "Examples:",
                        "  /effort            pick from a menu (the current one is marked)",
                        "  /effort low        think less in this chat, whatever the model catalog says",
                        "  /effort default    follow the model catalog again",
                        "",
                        "The setting belongs to the current chat and applies to its orchestrator",
                        "and its workers from the next turn on. It has an effect only on a model",
                        "whose catalog entry declares thinking support.",
                        "",
                        "Only the levels the chat's models accept are offered: a model whose catalog",
                        "entry lists supported_reasoning_efforts takes no other level. A model that",
                        "lists none is offered low, medium, high and xhigh.",
                    )))
async def cmd_effort(state: REPLState, args: list[str]) -> str | None:
    chat_id = state.project.current_chat_id
    requested = " ".join(args).strip().lower()
    if not chat_id:
        T.info(_("cli_no_chats"))
        return "continue"

    offered, reasons = chat_effort_levels(state.project)
    levels = ", ".join(offered) or "-"

    if not requested:
        current = state.store.get_chat_reasoning_effort(state.project.name, chat_id)
        options = [("default", _("cli_effort_follow_catalog"))] + [(e, e) for e in offered]
        choice = await T.achoose(_("cli_effort_pick"), options, current=current or "default")
        if choice is None:
            T.info(_("cli_effort_current", effort=current) if current else _("cli_effort_default"))
            return "continue"
        requested = choice

    if requested != "default" and requested not in offered:
        from .project import CHAT_REASONING_EFFORTS
        if requested in CHAT_REASONING_EFFORTS:
            T.error(_escape(_("cli_effort_unsupported", effort=requested, levels=levels)))
        else:
            T.error(_escape(_("cli_usage_effort", levels=levels)))
        return "continue"

    stored = state.store.set_chat_reasoning_effort(
        state.project.name, chat_id, "" if requested == "default" else requested
    )
    state.project.chat_reasoning_effort = stored
    state.invalidate_memgpt()
    T.success(_("cli_effort_set", effort=stored) if stored else _("cli_effort_cleared"))
    # Saved either way, but said plainly: on a model that does not reason there
    # is no effort to change, and a setting that silently does nothing reads as
    # a broken one.
    if stored and main_agent_model(state.project) and not reasons:
        T.warning(_("cli_effort_no_thinking"))
    return "continue"


@_registry.register("/cost", "/context",
                    description="Show how much of the context window this chat occupies")
async def cmd_cost(state: REPLState, _args: list[str]) -> str | None:
    from .token_usage import context_scope_key, get_context_usage

    # The in-process measurement belongs to the turn that just ran; the stored
    # one survives a restart and is what a freshly opened session has. Prefer the
    # live value and fall back to the stored one, exactly as the chat panel does.
    usage = get_context_usage(
        context_scope_key(state.project.project_path or "", state.project.current_chat_id)
    ) or state.store.get_chat_context_usage(
        state.project.name, state.project.current_chat_id
    )
    used = int((usage or {}).get("prompt_tokens") or 0)
    if not used:
        T.info(_("cli_cost_none"))
        return "continue"
    window = int((usage or {}).get("context_window") or 0)
    pct = f"{(used / window * 100):.0f}%" if window else "?"
    T.console.print(f"\n[dim]{_('cli_cost_header', chat=state.project.current_chat_id)}[/dim]")
    T.console.print(f"  [cyan]prompt tokens[/cyan]  {used}")
    T.console.print(f"  [cyan]context window[/cyan] {window or '?'}")
    T.console.print(f"  [cyan]occupancy[/cyan]      {pct}\n")
    return "continue"


def format_tokens(count: int) -> str:
    """12345 -> "12.3k", 2500000 -> "2.5M": short enough for a status line."""
    count = int(count or 0)
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M"
    if count >= 1_000:
        return f"{count / 1_000:.1f}k"
    return str(count)


@_registry.register(
    "/usage",
    description="Show the tokens spent in this chat so far, in total and per agent",
    details="Every request the provider answered for this chat's turns is counted:\n"
            "the orchestrator's and its helpers' (workers, subagents, teams).\n"
            "Clearing or editing the conversation does not give back what was\n"
            "spent; a new chat (/clear) starts from zero. How full the context\n"
            "window is now is /context.",
)
async def cmd_usage(state: REPLState, _args: list[str]) -> str | None:
    chat_id = getattr(state.project, "current_chat_id", "")
    if not chat_id:
        T.info(_("cli_no_chats"))
        return "continue"
    spend = state.store.get_chat_token_spend(state.project.name, chat_id)
    if not int(spend.get("total_tokens") or 0):
        T.info(_("cli_usage_none"))
        return "continue"

    def row(label: str, bucket: dict) -> str:
        return (f"  {label:<24} {int(bucket.get('prompt_tokens') or 0):>12,} "
                f"{int(bucket.get('completion_tokens') or 0):>12,} "
                f"{int(bucket.get('total_tokens') or 0):>12,} {int(bucket.get('requests') or 0):>9,}")

    lines = [
        "",
        _("cli_usage_header"),
        f"  {'':<24} {_('cli_usage_input'):>12} {_('cli_usage_output'):>12} "
        f"{_('cli_usage_total'):>12} {_('cli_usage_requests'):>9}",
        row(_("cli_usage_this_chat"), spend),
    ]
    by_agent = spend.get("by_agent") or {}
    if len(by_agent) > 1:
        for agent, bucket in sorted(by_agent.items(), key=lambda item: -int(item[1].get("total_tokens") or 0)):
            lines.append(row(f"  {agent}", bucket))
    for line in lines:
        T.console.print(line, markup=False, highlight=False)
    T.console.print()
    return "continue"


@_registry.register(
    "/compact", usage="[instructions]",
    description="Summarize this chat to free its context window (messages stay visible)",
    details="""
The agent writes a detailed summary of the conversation -- requests, files,
decisions, errors, pending work -- and continues from that summary alone.
Every message stays in the chat; only what the model receives is replaced.
Turns also compact on their own when the window passes the project's
auto_compact_threshold (default 0.8; 1.0 disables it).

Examples:
  /compact
  /compact focus on the API changes and the failing tests
""",
)
async def cmd_compact(state: REPLState, args: list[str]) -> str | None:
    from .compaction import ChatBusyError, CompactionError, compact_chat, compaction_payload

    if not getattr(state.project, "current_chat_id", ""):
        T.info(_("cli_no_chats"))
        return "continue"
    instructions = " ".join(args).strip()
    T.info(_("cli_compact_running"))
    try:
        event, timestamp = await compact_chat(
            state.project, state.store, state.memgpt, instructions,
        )
    except (CompactionError, ChatBusyError) as exc:
        T.error(_("cli_compact_failed", error=str(exc)))
        return "continue"
    state.last_compaction = compaction_payload(event, timestamp)
    T.success(_(
        "cli_compact_done",
        count=event.messages_compacted,
        before=event.pre_tokens,
        after=event.post_tokens,
    ))
    from .compaction import print_compaction_details

    print_compaction_details(state.last_compaction)
    if state.renderer is not None:
        # The GUI shows the summary in the divider it draws; the terminal prints it.
        T.console.print(f"\n[dim]{_('cli_compact_summary_header')}[/dim]")
        T.console.print(event.summary, markup=False, highlight=False, soft_wrap=True, style="dim")
        T.console.print()
    return "continue"


@_registry.register(
    "/hooks",
    description="List the hooks OpalaBot runs (configured in hooks.json)",
    details="""
Hooks are commands OpalaBot runs at fixed moments, configured in the
hooks.json file of the OpalaBot data folder (never in a project). Events:
  PreCompact   before a compaction; what it prints is added to the summary's
               instructions, and exit code 2 blocks the compaction
  PostCompact  after the summary is written; what it prints is added to the
               context the agent continues from
  UserPromptSubmit  a message was sent; what it prints is added to it for the
               agent, and exit code 2 refuses the message
  Stop         the answer is complete; exit code 2 sends the agent back to work
               with what the command wrote on standard error (8 times at most)
  SessionEnd   the terminal leaves the chat; the matcher is the reason: clear,
               resume, prompt_input_exit or other (1.5 s unless timeout is set)
Each command gets the event as JSON on its standard input. With "args" the
command is a program started directly, without a shell.

Example hooks.json:
  {"hooks": {"PreCompact": [{"matcher": "auto",
     "hooks": [{"type": "command", "command": "python save_chat.py", "timeout": 60}]}]}}
""",
)
async def cmd_hooks(state: REPLState, _args: list[str]) -> str | None:
    from .hooks import HookConfigError, active_hooks, describe_hooks, hooks_file_path

    path = hooks_file_path()
    try:
        config = active_hooks()
    except HookConfigError as exc:
        T.error(str(exc))
        return "continue"
    lines = describe_hooks(config)
    if not lines:
        T.info(_("cli_hooks_none", path=path))
        return "continue"
    T.info(_("cli_hooks_header", path=path))
    for line in lines:
        T.console.print(f"  {line}", markup=False, highlight=False, soft_wrap=True)
    return "continue"


@_registry.register("/continue",
                    description="Continue the turn that was interrupted in this chat",
                    cli_only=True)
async def cmd_continue(state: REPLState, _args: list[str]) -> str | None:
    """Hand the REPL a sentinel: only the loop can start an agent turn."""
    from .turn_markers import unfinished_turn_content

    if not unfinished_turn_content(getattr(state.project, "history", []) or []):
        T.info(_("cli_resume_nothing"))
        return "continue"
    return "resume"


@_registry.register(
    "/resume", usage="[name-or-id]", cli_only=True,
    description="Reopen an earlier chat of this project (no name: pick it from a list)",
    details='Examples:\n  /resume                  choose a chat with the arrow keys\n'
            '  /resume "Chapter 3"      reopen by name (a prefix is enough) or id\n\n'
            'A turn that was interrupted is continued with /continue.',
)
async def cmd_resume(state: REPLState, args: list[str]) -> str | None:
    chats = list(getattr(state.project, "chats", []) or [])
    if not chats:
        T.info(_("cli_no_chats"))
        return "continue"
    wanted = " ".join(args).strip()
    if wanted:
        match = _find_chat(chats, wanted)
        if match is None:
            T.error(_("cli_chat_not_found", name=wanted))
            return "continue"
        chat_id = match["id"]
    else:
        current = state.project.current_chat_id
        chat_id = await T.achoose(
            _("cli_resume_pick"), [(c["id"], c["name"]) for c in chats], current=current,
        )
        if chat_id is None:
            T.warning(_("cli_action_cancelled"))
            return "continue"
        if chat_id == current:
            T.info(_("cli_resume_already_here"))
            return "continue"
    name = _open_chat(state, chat_id)
    if name is None:
        T.error(_("cli_chat_not_found", name=wanted or chat_id))
    else:
        T.success(_("cli_chat_switched", name=name))
    return "continue"


def _model_label(model: dict) -> tuple[str, str]:
    hint = []
    if model.get("connection_label"):
        hint.append(str(model["connection_label"]))
    if model.get("num_ctx"):
        hint.append(_("cli_model_context", tokens=f"{int(model['num_ctx']):,}"))
    if model.get("is_default"):
        hint.append(_("cli_model_global_default"))
    return str(model.get("id") or ""), " · ".join(hint)


def _match_model(models: list[dict], wanted: str) -> tuple[dict | None, list[str]]:
    """The catalog model *wanted* names (its id, or a name only one model has)."""
    for model in models:
        if model.get("id") == wanted:
            return model, []
    by_name = [m for m in models if str(m.get("name") or "") == wanted]
    if len(by_name) == 1:
        return by_name[0], []
    return None, [str(m.get("id")) for m in by_name]


@_registry.register(
    "/model", usage="[model-id | default]", cli_only=True,
    description="Choose the model this chat talks to, among the registered ones",
    details="Examples:\n  /model                       pick from the registered models (arrow keys)\n"
            "  /model ollama/qwen3:8b       use that catalog model in this chat\n"
            "  /model default               follow the project's model again\n\n"
            "The choice belongs to the current chat, as the model selector of the\n"
            "desktop chat. /set-main-model changes the project's default instead;\n"
            "/models lists and edits the catalog, /quickstart registers a ready model.",
)
async def cmd_model(state: REPLState, args: list[str]) -> str | None:
    from .models_store import get_default_model_id, load_models

    chat_id = state.project.current_chat_id
    if not chat_id:
        T.info(_("cli_no_chats"))
        return "continue"
    models = load_models()
    wanted = " ".join(args).strip()
    fallback = str(state.project.model or "").strip() or get_default_model_id()
    if not wanted:
        if not models:
            T.info(_("cli_no_catalog_models"))
            return "continue"
        options = [("", _("cli_model_follow_project", model=fallback or "—"))]
        options += [(m["id"], *_model_label(m)) for m in models]
        choice = await T.achoose(
            _("cli_model_pick"), options, current=str(getattr(state.project, "chat_model", "") or ""),
        )
        if choice is None:
            T.warning(_("cli_action_cancelled"))
            return "continue"
        model_id = choice
    elif wanted.lower() == "default":
        model_id = ""
    else:
        model, ambiguous = _match_model(models, wanted)
        if model is None:
            T.error(_("cli_model_ambiguous", model=wanted, ids=", ".join(ambiguous)) if ambiguous
                    else _("cli_model_unknown", model=wanted))
            return "continue"
        model_id = model["id"]
    stored = state.store.set_chat_model(state.project.name, chat_id, "model", model_id)
    state.project.chat_model = stored
    state.invalidate_memgpt()
    T.success(_("cli_model_set", model=stored) if stored else _("cli_model_cleared", model=fallback or "—"))
    return "continue"


def _toggle(state: REPLState, args: list[str], attribute: str, feature_key: str) -> str:
    if state.renderer is None:
        T.error(_("cli_renderer_required"))
        return "continue"
    current = bool(getattr(state.renderer, attribute))
    wanted = args[0].strip().lower() if args else ("off" if current else "on")
    if wanted not in ("on", "off"):
        T.error("Usage: on|off")
        return "continue"
    setattr(state.renderer, attribute, wanted == "on")
    feature = _(feature_key)
    T.success(_("cli_toggle_on" if wanted == "on" else "cli_toggle_off", feature=feature))
    return "continue"


@_registry.register("/thoughts", usage="[on|off]",
                    description="Show or hide the model's reasoning while it works",
                    cli_only=True)
async def cmd_thoughts(state: REPLState, args: list[str]) -> str | None:
    return _toggle(state, args, "show_thoughts", "cli_feature_thoughts")


@_registry.register("/tools", usage="[on|off]",
                    description="Show or hide tool calls and their results",
                    cli_only=True)
async def cmd_tools(state: REPLState, args: list[str]) -> str | None:
    return _toggle(state, args, "show_tools", "cli_feature_tools")


#: The `opalabotcli monitors` subcommands that make sense inside the REPL. The
#: daemon would block it, and the internal ones are started by the daemon or OS.
_REPL_MONITOR_COMMANDS = ("list", "info", "pause", "resume", "cancel", "delete", "test",
                          "service", "notify-test")


@_registry.register(
    "/monitors", usage="[list|info|pause|resume|cancel|delete|test|service] ...",
    cli_only=True,
    description="Manage background monitors (the same as `opalabotcli monitors`)",
    details="Examples:\n  /monitors                  active and paused monitors\n"
            "  /monitors list --all       every monitor, finished ones included\n"
            "  /monitors info <id>        details and recent history\n"
            "  /monitors pause <id>       stop checking until resumed\n"
            "  /monitors cancel <id>      stop it for good\n"
            "  /monitors test <id>        check now, changing nothing\n"
            "  /monitors service status   the login service that starts the daemon",
)
async def cmd_monitors(_state: REPLState, args: list[str]) -> str:
    import shlex

    from .monitors.cli import main as monitors_main

    try:
        argv = shlex.split(" ".join(args)) if args else ["list"]
    except ValueError as exc:
        T.error(f"/monitors: {exc}")
        return "continue"
    if argv[0] not in _REPL_MONITOR_COMMANDS:
        T.error(f"/monitors {argv[0]}: not available here. Use one of: {', '.join(_REPL_MONITOR_COMMANDS)}.")
        return "continue"
    try:
        # Run off the loop: `test` runs its own event loop for the check.
        await asyncio.to_thread(monitors_main, argv)
    except SystemExit:
        pass  # argparse reports a usage error and exits; the REPL keeps going.
    return "continue"


@_registry.register("/exit", "/quit", description=_("exit_desc"))
async def cmd_exit(_state: REPLState, _args: list[str]) -> str:
    T.info(_("exiting"))
    return "break"


# Provider connections and catalog models register themselves into `_registry`.
# Imported at the end so the registry above already exists when they do.
from . import cli_catalog  # noqa: E402,F401  (import for side effect)
from . import cli_model_settings  # noqa: E402,F401  (import for side effect)
from . import cli_settings  # noqa: E402,F401  (import for side effect)
from . import cli_connectors  # noqa: E402,F401  (import for side effect)
from . import cli_plugins  # noqa: E402,F401  (import for side effect)
from . import cli_quickstart  # noqa: E402,F401  (import for side effect)
from . import cli_connect  # noqa: E402,F401  (import for side effect)
from . import cli_guide  # noqa: E402,F401  (import for side effect)


# ─── command aliases (PROJECT_DESIGN 2.20.5) ─────────────────────────────────
#
# An alias is a second name for a command line. OpalaBot ships the names a
# Claude Code user types by reflex, wherever the name is free here; the user
# adds their own with /alias. Neither can take a name a command already has,
# so an alias never changes what an OpalaBot command does. A command is looked
# up first, then a skill of the project, then an alias.

#: Claude Code's names, for the OpalaBot command that does the same job.
#: (/clear, /resume, /rename, /model, /effort, /compact, /context, /cost,
#: /help, /hooks, /exit and /quit are already commands of the same name.)
CLAUDE_CODE_ALIASES = (
    ("/new", "/clear", "Claude Code's /new: start a new conversation"),
    ("/reset", "/clear", "Claude Code's /reset: start a new conversation"),
    ("/plan", "/mode plan", "Claude Code's /plan: switch to plan mode"),
    ("/status", "/project", "Claude Code's /status: project, folder, model and mode"),
    ("/mcp", "/connectors", "Claude Code's /mcp: the MCP connectors"),
    ("/login", "/providers login", "Claude Code's /login: sign in to OpenRouter"),
    ("/rewind", "/undo", "Claude Code's /rewind: revert the agent's last change"),
)

for _name, _target, _description in CLAUDE_CODE_ALIASES:
    _registry.define_alias(CommandAlias(_name, _target, _description, source="builtin"))

USER_ALIASES_FILENAME = "command_aliases.json"
_user_aliases_stamp: tuple | None = None


def user_aliases_path() -> str:
    from .config import get_opalabot_home

    return os.path.join(get_opalabot_home(), USER_ALIASES_FILENAME)


def _read_user_aliases_file() -> list[dict]:
    path = user_aliases_path()
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path}: {exc}") from exc
    entries = data.get("aliases") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise ValueError(f"{path}: expected {{\"aliases\": [...]}}")
    return [e for e in entries if isinstance(e, dict)]


def load_user_aliases() -> None:
    """(Re)read the user's aliases when their file changed since the last read.

    The desktop and the terminal share the file, so an alias added in one is
    seen by the other on its next command.
    """
    global _user_aliases_stamp
    path = user_aliases_path()
    try:
        info = os.stat(path)
        stamp = (path, info.st_mtime_ns, info.st_size)
    except OSError:
        stamp = (path, None, None)
    if stamp == _user_aliases_stamp:
        return
    _user_aliases_stamp = stamp
    for alias in list(_registry.list_aliases()):
        if alias.source == "user":
            _registry.remove_alias(alias.name)
    try:
        entries = _read_user_aliases_file()
    except ValueError as exc:
        T.warning(_("cli_alias_file_unreadable", error=exc))
        return
    for entry in entries:
        alias = CommandAlias(str(entry.get("name") or ""), str(entry.get("target") or ""), source="user")
        problem = _registry.alias_name_problem(alias.name) or _alias_target_problem(alias.target)
        if problem:
            # Said, not skipped in silence: a name that became a command in a
            # newer OpalaBot no longer reaches the user's alias.
            T.warning(_("cli_alias_ignored", name=alias.name, problem=problem))
            continue
        _registry.define_alias(alias)


def _save_user_aliases() -> None:
    global _user_aliases_stamp
    path = user_aliases_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    entries = [{"name": a.name, "target": a.target} for a in _registry.list_aliases() if a.source == "user"]
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump({"aliases": entries}, handle, indent=2, ensure_ascii=False)
    os.replace(tmp, path)
    _user_aliases_stamp = None


def _alias_target_problem(target: str) -> str:
    first = target.split(maxsplit=1)[0] if target.strip() else ""
    if first not in _registry and _registry.alias(first) is None:
        return _("cli_alias_target_invalid", target=target)
    return ""


def expand_command_line(line: str) -> str:
    """*line* with a leading alias replaced by the command line it stands for.

    Raises ValueError for an alias chain that loops.
    """
    load_user_aliases()
    return _registry.expand(line)


def _normalize_command_name(name: str) -> str:
    name = name.strip()
    return name if name.startswith("/") else f"/{name}"


def _print_aliases(include_cli_only: bool) -> None:
    aliases = [a for a in _registry.list_aliases() if _alias_available(a, include_cli_only)]
    if not aliases:
        return
    T.console.print(f"\n  [bold]{_('help_group_aliases')}[/bold]")
    for alias in aliases:
        T.console.print(
            f"    {alias.name}  →  {alias.target}",
            markup=False, highlight=False, soft_wrap=True, style="green",
        )
        if alias.description:
            T.console.print(f"        {alias.description}", markup=False, highlight=False, style="dim")


def _alias_available(alias: CommandAlias, include_cli_only: bool) -> bool:
    """Whether the command *alias* reaches can run in this front-end."""
    try:
        first = _registry.expand(alias.name).split(maxsplit=1)[0]
    except ValueError:
        return False
    return first in _registry and (include_cli_only or not _registry.is_cli_only(first))


@_registry.register(
    "/alias", usage="[list | <name> <command line> | remove <name>]",
    description="List the command aliases, or add and remove your own",
    details="Examples:\n"
            "  /alias                          the aliases: Claude Code's names and yours\n"
            "  /alias /s /mode plan            typing /s now runs /mode plan\n"
            "  /alias /cm /commit {args}       arguments after /cm go where {args} is\n"
            "  /alias remove /s                forget your alias\n\n"
            "An alias cannot take the name of an OpalaBot command, and it stands for a\n"
            "command (not a message). Arguments typed after an alias are appended to\n"
            "its command line unless it says where with {args}. Your aliases are kept\n"
            "in command_aliases.json in the OpalaBot folder and work in the terminal\n"
            "and in the desktop chat.",
)
async def cmd_alias(state: REPLState, args: list[str]) -> str | None:
    load_user_aliases()
    words = " ".join(args).split(maxsplit=1)
    action = words[0].lower() if words else "list"

    if action == "list":
        _print_aliases(include_cli_only=state.renderer is not None)
        T.console.print()
        return "continue"

    if action in ("remove", "rm", "delete"):
        name = _normalize_command_name(words[1]) if len(words) > 1 else ""
        alias = _registry.alias(name) if name else None
        if alias is None:
            T.error(_("cli_alias_not_found", name=name or "?"))
        elif alias.source != "user":
            T.error(_("cli_alias_builtin", name=name))
        else:
            _registry.remove_alias(name)
            _save_user_aliases()
            T.success(_("cli_alias_removed", name=name))
        return "continue"

    if len(words) < 2 or not words[1].strip():
        T.error(_escape(_("cli_usage_alias")))
        return "continue"
    name = _normalize_command_name(words[0])
    target = words[1].strip()
    if not target.startswith("/"):
        target = f"/{target}"
    problem = _registry.alias_name_problem(name) or _alias_target_problem(target)
    if problem:
        T.error(problem)
        return "continue"
    alias = CommandAlias(name, target, source="user")
    _registry.define_alias(alias)
    try:
        _registry.expand(name)
    except ValueError as exc:
        _registry.remove_alias(name)
        T.error(str(exc))
        return "continue"
    _save_user_aliases()
    T.success(_("cli_alias_defined", name=name, target=target))
    return "continue"
