"""The MCP servers of the installed plugins, as connectors of the running process.

They are never written to the registry. Before a turn, `sync` works out which
ones the project has (their command may name its folder), opens those that are
not open and closes those that are gone, so the agent is built with their tools.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import re
import time
from typing import Callable

from .. import agent_plugins as plugins
from . import store
from .manager import ConnectorUnavailable, get_manager

CONNECT_TIMEOUT = 30
#: A server that failed after this long is not tried again before a restart:
#: waiting for it would delay every turn.
SLOW_FAILURE_SECONDS = 10

_gave_up: set[str] = set()
_reported: set[tuple[str, str]] = set()


def _connector_id(plugin: str, server: str, taken: set[str]) -> str:
    raw = server if server == plugin else f"{plugin}-{server}"
    base = re.sub(r"[^a-z0-9_-]", "-", raw.lower()).strip("-_") or "plugin"
    digest = hashlib.sha1(f"{plugin}/{server}".encode("utf-8")).hexdigest()[:6]
    return base if len(base) <= 24 and base not in taken else f"{base[:17]}-{digest}"


def _build(plugin: plugins.Plugin, server: str, entry: dict, project_path: str, taken: set[str]) -> store.Connector:
    variables = {**plugins.path_variables(plugin.name, plugin.dir), "CLAUDE_PROJECT_DIR": project_path}
    kind = entry.get("type") or ("http" if entry.get("url") else "stdio")
    if entry.get("headersHelper") or entry.get("oauth"):
        raise plugins.PluginError("'headersHelper' and 'oauth' are not supported in a plugin's server")

    def text(value) -> str:
        return plugins.expand(str(value), variables)

    common = dict(id=_connector_id(plugin.name, server, taken), name=server[:80], approval=plugin.approval,
                  connect_timeout=CONNECT_TIMEOUT, plugin=plugin.name)
    if kind == "stdio":
        connector = store.Connector(
            transport="stdio", command=text(entry.get("command") or ""),
            args=[text(arg) for arg in entry.get("args") or []],
            env={**variables, **{key: text(value) for key, value in (entry.get("env") or {}).items()}},
            cwd=text(entry["cwd"]) if entry.get("cwd") else project_path, **common)
    elif kind in ("http", "streamable-http"):
        connector = store.Connector(
            transport="http", url=text(entry.get("url") or ""),
            headers={key: text(value) for key, value in (entry.get("headers") or {}).items()}, **common)
    else:
        raise plugins.PluginError(f"servers of type '{kind}' are not supported")
    try:
        store.validate(connector)
    except store.ConnectorError as exc:
        raise plugins.PluginError(str(exc)) from exc
    return connector


def _endpoint(connector: store.Connector) -> tuple:
    return (connector.transport, connector.url, connector.command, tuple(connector.args))


def _definition(connector: store.Connector) -> tuple:
    return (*_endpoint(connector), connector.cwd, tuple(sorted(connector.env.items())),
            tuple(sorted(connector.headers.items())))


async def sync(project_path: str, report: Callable[[str], None]) -> None:
    """Make the plugins' servers of *project_path* available to the next turn.

    A server that cannot be used is reported once for each reason, and the turn
    goes on without its tools.
    """
    from ..i18n import _

    def tell(name: str, reason: str) -> None:
        if (name, reason) not in _reported:
            _reported.add((name, reason))
            report(_("plugin_server_failed", name=name, reason=reason))

    previous = {connector.id: connector for connector in store.plugin_connectors()}
    active = [plugin for plugin in plugins.active() if plugin.servers]
    if not active and not previous:
        return
    others = [c for c in store.list_connectors() if c.id not in previous]
    taken = {connector.id for connector in others}
    endpoints = {_endpoint(connector) for connector in others}
    wanted: list[store.Connector] = []
    for plugin in active:
        for server, entry in plugin.servers.items():
            try:
                connector = _build(plugin, server, entry, os.path.abspath(project_path), taken)
            except plugins.PluginError as exc:
                tell(f"{plugin.name}/{server}", str(exc))
                continue
            # The session, or the user, already has this very server.
            if _endpoint(connector) in endpoints:
                continue
            taken.add(connector.id)
            endpoints.add(_endpoint(connector))
            wanted.append(connector)

    manager = get_manager()
    to_open = []
    for connector in wanted:
        old = previous.get(connector.id)
        if (old is not None and _definition(old) == _definition(connector)
                and manager.state(connector.id)["status"] == "connected"):
            connector.tools, connector.instructions = old.tools, old.instructions
            connector.tools_refreshed_at = old.tools_refreshed_at
        elif connector.id not in _gave_up:
            to_open.append(connector)
    for gone in set(previous) - {connector.id for connector in wanted}:
        await manager.disconnect(gone)
    store.set_plugin_connectors(wanted)

    async def open_one(connector: store.Connector) -> None:
        started = time.monotonic()
        try:
            await manager.connect(connector.id, interactive=False)
        except ConnectorUnavailable as exc:
            if time.monotonic() - started > SLOW_FAILURE_SECONDS:
                _gave_up.add(connector.id)
            tell(f"{connector.plugin}/{connector.name}", str(exc))

    await asyncio.gather(*(open_one(connector) for connector in to_open))
