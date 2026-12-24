"""`/plugins` in the terminal and `opalabotcli plugin` in a shell (PROJECT_DESIGN 2.28.1)."""
from __future__ import annotations

import argparse
import json
import shlex
import sys

from rich.markup import escape as _escape

from . import agent_plugins as plugins
from . import terminal as T
from .cli_commands import REPLState, _registry

_USAGE = "[list | install <folder> | remove <name> | on <name> | off <name> | approval <name> always|mode]"


def _print_list() -> None:
    found, broken = plugins.installed()
    if not found and not broken:
        T.info(f"No plugins. Install one with /plugins install <folder>. They live in {_escape(plugins.plugins_dir())}")
    for plugin in found:
        state = "on" if plugin.enabled else "off"
        T.info(f"{_escape(plugin.name)} {_escape(plugin.version)}  \\[{state}]  approval={plugin.approval}  "
               f"{_escape(plugin.description)}")
        for line in plugins.describe(plugin):
            T.info(f"    {_escape(line)}")
    for name, reason in broken.items():
        T.warning(f"{_escape(name)}  not used: {_escape(reason)}")


def _change(action: str, args: list[str]) -> str:
    """Run one of the simple actions; returns what was done."""
    name = args[0]
    if action == "remove":
        left = plugins.remove(name)
        return f"Plugin '{name}' removed." + (f" Its own data was kept in {left}" if left else "")
    if action == "approval":
        plugins.set_approval(name, args[1])
        return f"The tools of '{name}' now follow: {args[1]}."
    plugins.set_enabled(name, action == "on")
    return f"Plugin '{name}' turned {action}."


_ARGUMENTS = {"install": 1, "remove": 1, "on": 1, "off": 1, "approval": 2}


@_registry.register("/plugins", usage=_USAGE, cli_only=True,
                    description="Manage plugins: hooks, MCP servers and skills in Claude Code's plugin layout",
                    details="""
A plugin is a folder laid out as Claude Code's: hooks/hooks.json, .mcp.json and
skills/, with an optional .claude-plugin/plugin.json. Installing copies it into
the data folder, after showing the commands it runs; it is then in use in every
project. Its skills are run as /<plugin>:<skill>.

  /plugins install ~/my-plugin
  /plugins approval my-plugin mode   its tools follow the chat's mode instead of
                                     asking at every call
  /plugins off my-plugin
""")
async def cmd_plugins(state: REPLState, args: list[str]) -> str:
    try:
        argv = shlex.split(" ".join(args)) or ["list"]
        action, rest = argv[0], argv[1:]
        if action == "list" and not rest:
            _print_list()
            return "continue"
        if len(rest) != _ARGUMENTS.get(action, -1):
            T.error(f"usage: /plugins {_escape(_USAGE)}")
            return "continue"
        if action == "install":
            from .config import expand_user_path

            plugin = plugins.read_plugin(expand_user_path(rest[0]))
            T.info(f"{_escape(plugin.name)} {_escape(plugin.version)}  {_escape(plugin.description)}")
            for line in plugins.describe(plugin):
                T.info(f"    {_escape(line)}")
            if not await T.aconfirm("Install it? These commands will run on this machine, with your account.", False):
                T.warning("Not installed.")
                return "continue"
            plugins.install(plugin.dir)
            T.success(f"Plugin '{_escape(plugin.name)}' installed.")
        else:
            T.success(_escape(_change(action, rest)))
    except ValueError as exc:  # PluginError, and an unbalanced quote
        T.error(f"/plugins: {_escape(str(exc))}")
        return "continue"
    state.invalidate_memgpt()
    return "continue"


def main(argv: list[str]) -> int:
    """``opalabotcli plugin list|install|remove|on|off|approval``."""
    parser = argparse.ArgumentParser(
        prog="opalabotcli plugin",
        description="Manage plugins (hooks, MCP servers and skills in Claude Code's plugin layout).",
    )
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="The installed plugins").add_argument("--json", action="store_true")
    install = actions.add_parser("install", help="Copy a plugin's folder into the data folder")
    install.add_argument("folder")
    install.add_argument("--yes", action="store_true", help="Do not ask: the commands it runs were already accepted")
    install.add_argument("--approval", choices=plugins.APPROVALS,
                         help="Whether its tools always ask (the default) or follow the chat's mode")
    for action in ("remove", "on", "off"):
        actions.add_parser(action).add_argument("name")
    approval = actions.add_parser("approval", help="When its tools ask before running")
    approval.add_argument("name")
    approval.add_argument("approval", choices=plugins.APPROVALS)
    args = parser.parse_args(argv)
    try:
        if args.action == "list":
            if args.json:
                found, broken = plugins.installed()
                print(json.dumps({"plugins": [p.to_dict() for p in found], "broken": broken}, indent=2))
            else:
                _print_list()
        elif args.action == "install":
            plugin = plugins.read_plugin(args.folder)
            if not args.yes:
                print(f"{plugin.name} {plugin.version}  {plugin.description}".rstrip())
                print("\n".join(f"  {line}" for line in plugins.describe(plugin)))
                if not sys.stdin.isatty():
                    print("Not installed: run it in a terminal to confirm, or pass --yes.", file=sys.stderr)
                    return 1
                if input("Install it? These commands will run on this machine, with your account. [y/N] ").strip().lower() not in ("y", "yes"):
                    print("Not installed.")
                    return 1
            plugins.install(plugin.dir)
            if args.approval:
                plugins.set_approval(plugin.name, args.approval)
            print(f"Plugin '{plugin.name}' installed.")
        else:
            print(_change(args.action, [args.name, getattr(args, "approval", "")]))
    except plugins.PluginError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0
