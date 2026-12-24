"""Plugins: a folder in Claude Code's layout that brings hooks, MCP servers and skills.

    <opalabotcli home>/plugins/<name>/
        .claude-plugin/plugin.json   optional: name, version, description, paths
        hooks/hooks.json             the format of `opalabotcli/hooks.py`
        .mcp.json                    {"mcpServers": {name: {...}}}
        skills/<skill>/SKILL.md

Plugins live only in the data folder, for the reason hooks do: they hold commands
that run on this machine, so a project can never bring one. An installed plugin
is in use in every project until it is turned off; ``plugins.json``, beside the
folder, records that choice and the approval policy of its servers.

What a plugin has and this program does not use (agents, commands, other hook
events...) is listed in `Plugin.unused`, shown when it is installed and listed.
What it asks for in a way that cannot be honoured is a `PluginError`: the plugin
is not used and the reason is reported.

The skill search runs while the prompt is open and the agent stack loads in a
thread, so nothing heavy is imported at the top (tests/test_cli_loading.py).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from typing import Any, Callable

from .atomic_file import write_text_atomic

MANIFEST = os.path.join(".claude-plugin", "plugin.json")
APPROVALS = ("always", "mode")

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")
#: Component → (its default place, its key in the manifest), for what is not used here.
_UNUSED = {
    "commands": ("commands", "commands"),
    "agents": ("agents", "agents"),
    "LSP servers": (".lsp.json", "lspServers"),
    "output styles": ("output-styles", "outputStyles"),
    "workflows": ("workflows", "workflows"),
    "themes": ("themes", "themes"),
    "monitors": ("monitors", "monitors"),
    "bin folder": ("bin", ""),
    "dependencies": ("", "dependencies"),
}


class PluginError(ValueError):
    """A plugin that cannot be used, or an operation that cannot be done; says why."""


@dataclass
class Plugin:
    name: str
    dir: str
    version: str = ""
    description: str = ""
    #: Event → `hooks.HookMatcher` list, ready to run.
    hooks: dict[str, list] = field(default_factory=dict)
    #: Server name → its entry, as written.
    servers: dict[str, dict] = field(default_factory=dict)
    skill_dirs: list[str] = field(default_factory=list)
    unused: list[str] = field(default_factory=list)
    enabled: bool = True
    approval: str = "always"

    def to_dict(self) -> dict:
        return {
            "name": self.name, "version": self.version, "description": self.description,
            "path": self.dir, "enabled": self.enabled, "approval": self.approval,
            "hooks": sorted(self.hooks), "servers": sorted(self.servers),
            "skills": [os.path.basename(path) for path in self.skill_dirs], "unused": self.unused,
        }


# ─── Places ──────────────────────────────────────────────────────────────────

def _home() -> str:
    from .config import get_opalabot_home

    return get_opalabot_home()


def plugins_dir() -> str:
    return os.path.join(_home(), "plugins")


def data_dir(name: str) -> str:
    """``${CLAUDE_PLUGIN_DATA}``: what the plugin keeps across updates."""
    return os.path.join(_home(), "plugins-data", name)


def owner_of(path: str) -> str:
    """The plugin whose folder holds *path*, or ''."""
    base = os.path.abspath(plugins_dir())
    inside = os.path.relpath(os.path.abspath(path), base) if os.path.splitdrive(base)[0] == os.path.splitdrive(
        os.path.abspath(path))[0] else os.pardir
    first = inside.split(os.sep)[0]
    return "" if first in (os.curdir, os.pardir) else first


def path_variables(name: str, root: str) -> dict[str, str]:
    return {"CLAUDE_PLUGIN_ROOT": root, "CLAUDE_PLUGIN_DATA": data_dir(name)}


def resolve_paths(text: str, variables: dict[str, str]) -> str:
    """*text* with ``${NAME}`` replaced for the names in *variables* only."""
    for name, value in variables.items():
        text = text.replace("${" + name + "}", value)
    return text


# ─── Reading a plugin ────────────────────────────────────────────────────────

def _read_json(path: str, label: str) -> Any:
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError) as exc:
        raise PluginError(f"{label} cannot be read: {exc}") from exc


def _inside(root: str, path: Any, key: str) -> str:
    """The absolute path of a manifest's *path*, which must exist inside the plugin."""
    if not isinstance(path, str) or not (path == "." or path.startswith("./")):
        raise PluginError(f"plugin.json: '{key}' paths must start with './' (got {path!r})")
    full = os.path.realpath(os.path.join(root, path))
    if os.path.commonpath([os.path.realpath(root), full]) != os.path.realpath(root):
        raise PluginError(f"plugin.json: '{key}' path is outside the plugin: {path}")
    if not os.path.exists(full):
        raise PluginError(f"plugin.json: '{key}' path not found: {path}")
    return os.path.normpath(os.path.join(root, path))


def _as_list(value: Any) -> list:
    return [] if value is None else value if isinstance(value, list) else [value]


def _skill_dirs(root: str, manifest: dict) -> list[str]:
    default = os.path.join(root, "skills")
    bases = [default] if os.path.isdir(default) else []
    bases += [_inside(root, path, "skills") for path in _as_list(manifest.get("skills"))]
    if not bases:
        bases = [root]
    found: list[str] = []
    for base in bases:
        children = [base] if os.path.isfile(os.path.join(base, "SKILL.md")) else [
            os.path.join(base, entry) for entry in sorted(os.listdir(base))
        ]
        found += [path for path in children if os.path.isfile(os.path.join(path, "SKILL.md"))]
    return list(dict.fromkeys(found))


def _hooks(root: str, name: str, manifest: dict, unused: list[str]) -> dict[str, list]:
    from .hooks import HOOK_EVENTS, HookConfigError, parse_hooks_config

    maps: list[tuple[str, Any]] = []

    def add_file(path: str, label: str) -> None:
        data = _read_json(path, label)
        if not isinstance(data, dict) or not isinstance(data.get("hooks"), dict):
            raise PluginError(f"{label}: needs a top-level 'hooks' object")
        maps.append((label, data["hooks"]))

    default = os.path.join(root, "hooks", "hooks.json")
    if os.path.isfile(default):
        add_file(default, "hooks/hooks.json")
    for item in _as_list(manifest.get("hooks")):
        if isinstance(item, dict):
            maps.append(("plugin.json", item))
        elif os.path.normpath(path := _inside(root, item, "hooks")) != os.path.normpath(default):
            add_file(path, str(item))
    merged: dict[str, list] = {}
    for label, events in maps:
        unused += [f"{event} hooks" for event in events if event not in HOOK_EVENTS]
        known = {event: matchers for event, matchers in events.items() if event in HOOK_EVENTS}
        try:
            parsed = parse_hooks_config({"hooks": known})
        except HookConfigError as exc:
            raise PluginError(f"{label}: {exc}") from exc
        for event, matchers in parsed.items():
            for matcher in matchers:
                for command in matcher.hooks:
                    command.plugin, command.plugin_root = name, root
            merged.setdefault(event, []).extend(matchers)
    return merged


def _servers(root: str, manifest: dict, unused: list[str]) -> dict[str, dict]:
    sources: list[tuple[str, Any]] = []
    default = os.path.join(root, ".mcp.json")
    if os.path.isfile(default):
        sources.append((".mcp.json", _read_json(default, ".mcp.json")))
    for item in _as_list(manifest.get("mcpServers")):
        if isinstance(item, dict):
            sources.append(("plugin.json", item))
        elif isinstance(item, str) and item.endswith((".mcpb", ".dxt")):
            unused.append(f"MCP bundle {item}")
        elif os.path.normpath(path := _inside(root, item, "mcpServers")) != os.path.normpath(default):
            sources.append((item, _read_json(path, item)))
    servers: dict[str, dict] = {}
    for label, data in sources:
        entries = data.get("mcpServers", data) if isinstance(data, dict) else None
        if not isinstance(entries, dict) or not all(isinstance(entry, dict) for entry in entries.values()):
            raise PluginError(f"{label}: needs an object of MCP servers by name")
        servers.update(entries)
    return servers


def read_plugin(root: str) -> Plugin:
    """The plugin in the folder *root*; `PluginError` when it cannot be used."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise PluginError(f"There is no folder {root}.")
    path = os.path.join(root, MANIFEST)
    manifest = _read_json(path, "plugin.json") if os.path.isfile(path) else {}
    if not isinstance(manifest, dict):
        raise PluginError("plugin.json must hold a JSON object")
    name = manifest.get("name", os.path.basename(root))
    if not isinstance(name, str) or not _NAME.match(name):
        raise PluginError(f"{name!r} is not a valid plugin name (letters, digits, '-', '_' and '.').")
    unused: list[str] = []
    plugin = Plugin(
        name=name, dir=root, version=str(manifest.get("version") or ""),
        description=str(manifest.get("description") or ""),
        hooks=_hooks(root, name, manifest, unused), servers=_servers(root, manifest, unused),
        skill_dirs=_skill_dirs(root, manifest), enabled=manifest.get("defaultEnabled", True) is not False,
    )
    commands = [part for matchers in plugin.hooks.values() for m in matchers for c in m.hooks
                for part in (c.command, *(c.args or []))]
    if "${user_config." in json.dumps([commands, plugin.servers]):
        raise PluginError("it uses ${user_config...} values, which are not supported here")
    experimental = manifest.get("experimental") if isinstance(manifest.get("experimental"), dict) else {}
    for label, (place, key) in _UNUSED.items():
        if (place and os.path.exists(os.path.join(root, place))) or manifest.get(key) or experimental.get(key):
            unused.append(label)
    plugin.unused = list(dict.fromkeys(unused))
    if not (plugin.hooks or plugin.servers or plugin.skill_dirs):
        raise PluginError("it has no hooks, MCP servers or skills this program can use")
    return plugin


# ─── The installed plugins ───────────────────────────────────────────────────

def _state_path() -> str:
    return os.path.join(_home(), "plugins.json")


def _read_state() -> dict[str, dict]:
    path = _state_path()
    if not os.path.exists(path):
        return {}
    data = _read_json(path, path)
    if not isinstance(data, dict) or not all(isinstance(entry, dict) for entry in data.values()):
        raise PluginError(f"{path} must hold an object by plugin name. Fix or remove the file.")
    return data


def _write_state(name: str, **fields: Any) -> None:
    state = _read_state()
    if fields:
        state.setdefault(name, {}).update(fields)
    else:
        state.pop(name, None)
    write_text_atomic(_state_path(), json.dumps(state, indent=2) + "\n")


def installed() -> tuple[list[Plugin], dict[str, str]]:
    """The usable plugins, turned off ones included, and why each other one is not."""
    base = plugins_dir()
    if not os.path.isdir(base):
        return [], {}
    entries = sorted(e for e in os.listdir(base) if not e.startswith(".") and os.path.isdir(os.path.join(base, e)))
    try:
        state = _read_state()
    except PluginError as exc:
        # Which plugins the user turned off is unknown, so none runs.
        return [], {entry: str(exc) for entry in entries}
    plugins: list[Plugin] = []
    broken: dict[str, str] = {}
    for entry in entries:
        choice = state.get(entry, {})
        try:
            plugin = read_plugin(os.path.join(base, entry))
            if plugin.name != entry:
                raise PluginError(f"its folder must be named '{plugin.name}', as the plugin is")
            plugin.enabled = bool(choice.get("enabled", plugin.enabled))
            plugin.approval = choice.get("approval", plugin.approval)
            if plugin.approval not in APPROVALS:
                raise PluginError(f"plugins.json: unknown approval {plugin.approval!r}")
        except PluginError as exc:
            if choice.get("enabled", True):
                broken[entry] = str(exc)
            continue
        plugins.append(plugin)
    return plugins, broken


def active() -> list[Plugin]:
    return [plugin for plugin in installed()[0] if plugin.enabled]


_reported: set[tuple[str, str]] = set()


def report_broken(report: Callable[[str], None]) -> None:
    """Say, once per process, which plugins are not in use because they are broken."""
    from .i18n import _

    for name, reason in installed()[1].items():
        if (name, reason) not in _reported:
            _reported.add((name, reason))
            report(_("plugin_not_used", name=name, reason=reason))


def _get(name: str) -> str:
    folder = os.path.join(plugins_dir(), name)
    if not _NAME.match(name) or not os.path.isdir(folder):
        raise PluginError(f"No plugin named '{name}' is installed.")
    return folder


def install(source: str) -> Plugin:
    """Copy the plugin in *source* into the data folder, replacing its older copy."""
    plugin = read_plugin(source)
    base = os.path.abspath(plugins_dir())
    real, real_base = os.path.realpath(plugin.dir), os.path.realpath(base)
    if owner_of(plugin.dir) or real == real_base or real_base.startswith(real + os.sep):
        raise PluginError(f"{plugin.dir} is where installed plugins live; install from another folder.")
    os.makedirs(base, exist_ok=True)
    target = os.path.join(base, plugin.name)
    # Copied beside its final place and moved in whole, so a failed copy leaves
    # the installed version as it was.
    staging = tempfile.mkdtemp(prefix=".new-", dir=base)
    try:
        copy = os.path.join(staging, "new")
        shutil.copytree(plugin.dir, copy, ignore=shutil.ignore_patterns(".git"))
        if os.path.isdir(target):
            os.rename(target, os.path.join(staging, "old"))
        try:
            os.rename(copy, target)
        except OSError:
            if os.path.isdir(os.path.join(staging, "old")):
                os.rename(os.path.join(staging, "old"), target)
            raise
    except (OSError, shutil.Error) as exc:
        raise PluginError(f"The plugin could not be copied: {exc}") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return read_plugin(target)


def remove(name: str) -> str:
    """Delete an installed plugin; returns the data folder it leaves behind, or ''."""
    folder = _get(name)
    try:
        shutil.rmtree(folder)
    except OSError as exc:
        raise PluginError(f"{folder} could not be deleted: {exc}") from exc
    _write_state(name)
    return data_dir(name) if os.path.isdir(data_dir(name)) else ""


def set_enabled(name: str, enabled: bool) -> None:
    _get(name)
    _write_state(name, enabled=enabled)


def set_approval(name: str, approval: str) -> None:
    _get(name)
    if approval not in APPROVALS:
        raise PluginError(f"Unknown approval '{approval}'. Use one of: {', '.join(APPROVALS)}.")
    _write_state(name, approval=approval)


def describe(plugin: Plugin) -> list[str]:
    """What the plugin brings, command lines included: the user decides on this."""
    lines = []
    for event, matchers in sorted(plugin.hooks.items()):
        lines += [f"on {event} runs: {command.command_line()}" for m in matchers for command in m.hooks]
    for name, entry in sorted(plugin.servers.items()):
        target = entry.get("url") or " ".join([str(entry.get("command", "")), *map(str, entry.get("args") or [])])
        lines.append(f"MCP server {name}: {target}")
    if plugin.skill_dirs:
        lines.append("skills: " + ", ".join(os.path.basename(path) for path in plugin.skill_dirs))
    if plugin.unused:
        lines.append("not used by this program: " + ", ".join(plugin.unused))
    return lines


# ─── MCP server entries ──────────────────────────────────────────────────────

def expand(value: str, variables: dict[str, str]) -> str:
    """Replace ``${VAR}`` and ``${VAR:-default}``, from *variables* and then the environment."""
    def replace(match: re.Match) -> str:
        name, default = match.group(1), match.group(2)
        found = variables.get(name, os.environ.get(name, default))
        if found is None:
            raise PluginError(f"the environment variable {name} is not set")
        return found

    return _VARIABLE.sub(replace, value)
