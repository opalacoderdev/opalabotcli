"""The main agent's MCP-connector management tools (PROJECT_DESIGN 2.25.1).

Connectors were registered only by the user: the Connectors panel and
``/connectors``. Asked to "connect to the GitHub MCP server", the agent could
only hand those commands back. These tools let it do the work itself, under the
same rules as the model-catalog tools (`catalog_agent_tools`):

* **The agent never handles a secret.** No tool takes a token, a header value or
  an environment value as an argument and none returns one. Where a connector
  needs one, the tool asks the user through a ``secret`` input request (a
  password field in the desktop app, no echo in the terminal) and stores the
  answer directly; the model only learns whether it was given.
* **Every change asks the user, in every mode,** with the exact change in the
  question -- for a stdio server, the full command line that will run on this
  machine. In ``plan`` mode the tools are offered but refuse, saying to put the
  change in a plan. Listing is safe and free.
* **The agent cannot loosen its own gate.** The approval policy (``always`` asks
  before each call even in ``auto``) is never an argument: a connector the agent
  adds starts at ``always`` (a preset keeps the policy its author chose, and the
  question shows it), and changing it stays with the user, in the panel or
  ``/connectors approval``. Nor can the agent repoint an existing connector (URL,
  command, authentication): that is a different server, so it is removed and
  added again, which asks again.

A change reaches the agent's own tool list from the user's next message: the
orchestrator is built from the registry (`agent_tools.build_connector_tools`).
"""
from __future__ import annotations

import asyncio
import os
import shlex

from . import presets, store
from .manager import ConnectorUnavailable, get_manager

#: How long ``connect_connector`` waits for a connection that needs no browser.
_QUIET_CONNECT_GRACE = 5.0
_POLL = 0.2

_NO_SECRET_HINT = (
    "Never ask the user to type a token or key in the chat: the tool asks for it in a password "
    "field the value never leaves."
)


def _split(text: str) -> list[str]:
    """Words of *text*, quotes grouping. On Windows a backslash is a path separator,
    not an escape (``folder=C:\\notes``), so quotes are stripped by hand there."""
    if os.name != "nt":
        return shlex.split(text or "")
    words = shlex.split(text or "", posix=False)
    return [w.replace('"', "").replace("'", "") if w.count('"') + w.count("'") else w for w in words]


def _pairs(text: str, what: str) -> dict[str, str]:
    """``NAME=value NAME2="a b"`` as a dict; a malformed item is an error."""
    result: dict[str, str] = {}
    try:
        items = _split(text)
    except ValueError as exc:
        raise ValueError(f"{what}: {exc}") from None
    for item in items:
        name, sep, value = item.partition("=")
        if not sep or not name.strip():
            raise ValueError(f"{what}: '{item}' is not NAME=value.")
        result[name.strip()] = value
    return result


def _names(text: str) -> list[str]:
    return [part.strip() for part in str(text or "").replace(",", " ").split() if part.strip()]


async def _confirm(tool: str, change: str) -> str | None:
    from ..catalog_agent_tools import _plan_mode_refusal
    from ..i18n import _
    from ..tools import confirm_tool_call

    refusal = _plan_mode_refusal(tool)
    if refusal is not None:
        return refusal
    return await confirm_tool_call(tool, _("connector_admin_change_question", change=change))


async def _secret(prompt: str) -> str:
    from ..catalog_agent_tools import _ask_secret

    return await _ask_secret(prompt)


def _describe(values: dict) -> str:
    return "\n".join(f"  {key}: {value}" for key, value in values.items() if value not in (None, "", []))


def _unknown(connector_id: str) -> ValueError:
    return ValueError(
        f"No connector '{connector_id}'. Call list_connectors to see the ids, or add_connector / "
        "add_connector_preset to register one."
    )


def _get(connector_id: str) -> store.Connector:
    connector_id = str(connector_id or "").strip()
    try:
        return store.get_connector(connector_id)
    except store.ConnectorError:
        raise _unknown(connector_id) from None


def _target(connector: store.Connector) -> str:
    if connector.transport == "http":
        return connector.url
    return " ".join([connector.command, *connector.args])


def _line(connector: store.Connector, manager) -> str:
    state = manager.state(connector.id)
    status = state.get("status", "disconnected") if connector.enabled else "off"
    line = (
        f"- `{connector.id}` ({connector.name}): status={status}, {connector.transport} {_target(connector)}, "
        f"auth={connector.auth}, approval={connector.approval}, "
        f"tools={len(store.active_tool_specs(connector))}/{len(connector.tools)} enabled"
    )
    if state.get("error"):
        line += f"\n    error: {state['error']}"
    return line


def connectors_summary(connector_id: str = "") -> str:
    """The registry as the agent reads it: never a secret value."""
    manager = get_manager()
    if connector_id:
        connector = _get(connector_id)
        lines = [_line(connector, manager)]
        if not connector.tools:
            lines.append("No tools cached yet: connect_connector lists them.")
        active = {tool.get("name") for tool in store.active_tool_specs(connector)}
        for tool in connector.tools:
            description = (tool.get("description") or "").strip().splitlines()
            mark = "x" if tool.get("name") in active else " "
            lines.append(f"  [{mark}] {tool.get('name', '')}  {description[0][:100] if description else ''}")
        return "\n".join(lines)

    lines = ["## Connectors"]
    try:
        connectors = store.list_connectors()
    except store.ConnectorStoreError as exc:
        return f"The connector registry cannot be read: {exc}"
    lines += [_line(c, manager) for c in connectors] or ["(none)"]
    lines.append("\n## Presets (add_connector_preset)")
    for preset in presets.list_presets():
        needs = ", ".join(
            "bearer token (asked in a password field)" if item["kind"] == "bearer"
            else f"{item['name']} ({'asked in a password field' if item['kind'] == 'env' else 'a value you pass in values'})"
            for item in preset["inputs"]
        )
        missing = "" if preset["requirement_found"] else f" [needs {preset['requires']}, not found]"
        lines.append(
            f"- `{preset['key']}`: {preset['name']} -- {preset['description']}"
            + (f" Needs: {needs}." if needs else "") + missing
        )
    return "\n".join(lines)


async def _connect_and_report(connector: store.Connector) -> str:
    """Start the connection in the background and say where it stands.

    A server that needs the browser (OAuth) is not waited for: the user may take
    minutes on the consent page, and a tool call must not block that long. The
    answer then says so, and `list_connectors` shows the result.
    """
    manager = get_manager()
    manager.start_connect(connector.id)
    deadline = _QUIET_CONNECT_GRACE + float(connector.connect_timeout)
    waited = 0.0
    while waited < deadline:
        await asyncio.sleep(_POLL)
        waited += _POLL
        state = manager.state(connector.id)
        status = state.get("status")
        if status == "authorizing":
            where = (
                "A browser tab was opened for the user to sign in."
                if state.get("browser_opened")
                else f"No browser opened: tell the user to open {state.get('authorization_url', '')}"
            )
            return (
                f"'{connector.id}' is waiting for the user to authorize it. {where} "
                "Do not retry; once they finish, call list_connectors to see the tools."
            )
        if status == "connected":
            fresh = store.get_connector(connector.id)
            return (
                f"Connected to '{connector.id}': {len(fresh.tools)} tools"
                f" ({len(store.active_tool_specs(fresh))} enabled). They become available to you from "
                "the user's next message; tell the user to send one."
            )
        if status in ("error", "disconnected") and waited > _QUIET_CONNECT_GRACE / 5:
            error = state.get("error") or "the connection was cancelled"
            return f"Could not connect '{connector.id}': {error}"
    return f"'{connector.id}' is still connecting; call list_connectors to see the result."


def build_connector_admin_tools() -> tuple[list, list]:
    """``(read tools, change tools)``, built against `tools.opalabot_tool`.

    The read tool belongs in every mode's list; the change tools are offered in
    every mode too and refuse in plan mode (`memgpt_runtime.build_chat_orchestrator`).
    """
    from ..tools import opalabot_tool

    @opalabot_tool(
        name="list_connectors",
        is_safe=True,
        description=(
            "List the MCP connectors the user registered (id, status, transport, authentication, approval "
            "policy, how many tools) and the presets that can be added in one step. Pass connector_id to "
            "list one connector's tools. Shows whether a secret is set, never its value. Call it before "
            "adding or changing a connector."
        ),
    )
    async def list_connectors(connector_id: str = "") -> str:
        return connectors_summary(connector_id)

    @opalabot_tool(
        name="add_connector_preset",
        always_ask=True,
        description=(
            "Add a pre-configured MCP server (list_connectors shows the presets and what each needs). "
            "`values` is NAME=value pairs for the inputs that are not secrets (the folder of the 'filesystem' "
            "preset); a token or environment secret the preset needs is asked from the user in a password "
            "field. " + _NO_SECRET_HINT + " `connector_id` and `name` default to the preset's. The user "
            "approves every connector change, in every mode. Then connect it with connect_connector."
        ),
    )
    async def add_connector_preset(preset: str, values: str = "", connector_id: str = "", name: str = "") -> str:
        preset = str(preset or "").strip()
        try:
            spec = presets.get_preset(preset)
        except KeyError:
            keys = ", ".join(p["key"] for p in presets.list_presets())
            raise ValueError(f"Unknown preset '{preset}'. Presets: {keys}.") from None
        given = _pairs(values, "values")
        secret_inputs = [
            ("bearer" if item["kind"] == "bearer" else item["name"])
            for item in spec.inputs if item["kind"] in ("bearer", "env")
        ]
        for secret_name in secret_inputs:
            if secret_name in given:
                raise ValueError(f"'{secret_name}' is a secret: do not pass it; the user is asked for it.")
        plain = {k: v for k, v in given.items() if k not in secret_inputs}
        unknown = set(plain) - {item["name"] for item in spec.inputs if item["kind"] == "arg"}
        if unknown:
            raise ValueError(f"Unknown values for preset '{preset}': {', '.join(sorted(unknown))}.")
        missing = presets.missing_inputs(preset, plain)
        missing = [m for m in missing if m not in secret_inputs]
        if missing:
            raise ValueError(f"Preset '{preset}' needs values: {', '.join(missing)}.")
        data = presets.connector_from_preset(preset, plain, connector_id=str(connector_id or "").strip(),
                                             name=str(name or "").strip())
        probe = dict(data)
        # Validate the definition before asking anything; the secrets come after.
        for item in spec.inputs:
            if item["kind"] == "bearer":
                probe["bearer_token"] = "x"
            elif item["kind"] == "env":
                probe["env"] = [{"name": e["name"], "value": "x"} if e["name"] == item["name"] else e
                                for e in probe.get("env", [])]
        store.prepare_connector(probe)
        if any(c.id == data["id"] for c in store.list_connectors()):
            raise ValueError(f"A connector '{data['id']}' already exists. Pass another connector_id.")
        refusal = await _confirm("add_connector_preset", "Add connector from preset\n" + _describe({
            "preset": preset, "id": data["id"], "name": data["name"], "transport": data["transport"],
            "runs": _target(store.Connector.from_dict(data)),
            "authentication": data.get("auth", "none"), "approval": data.get("approval", "always"),
            "secrets": ", ".join(secret_inputs) + " (asked next, in a password field)" if secret_inputs else "",
        }))
        if refusal is not None:
            return refusal
        for item in spec.inputs:
            if item["kind"] == "bearer":
                token = await _secret(f"Type the access token for the '{data['name']}' connector.")
                if not token:
                    return "The user gave no token; nothing was stored."
                data["bearer_token"] = token
            elif item["kind"] == "env":
                value = await _secret(f"Type the value of {item['name']} for the '{data['name']}' connector.")
                if not value:
                    return f"The user gave no value for {item['name']}; nothing was stored."
                data["env"] = [{"name": e["name"], "value": value} if e["name"] == item["name"] else e
                               for e in data.get("env", [])]
        connector = store.create_connector(data)
        setup = f" {spec.setup}" if spec.setup else ""
        return f"Connector '{connector.id}' added.{setup} Connect it with connect_connector('{connector.id}')."

    @opalabot_tool(
        name="add_connector",
        always_ask=True,
        description=(
            "Register an MCP server that is not a preset. transport='http': pass `url` (https, or http only "
            "for localhost) and `auth` = none | bearer (the token is asked from the user) | oauth (the user "
            "signs in with a browser when connecting; `oauth_scope` narrows the scopes). transport='stdio': "
            "pass `command` and `args` (a JSON-style list of strings); this RUNS that program on the user's "
            "machine, so the user sees the exact command line before approving. `env` and `headers` are "
            "NAME=value pairs separated by spaces for values that are not secrets; `secret_env` and "
            "`secret_headers` are names whose values are asked from the user in a password field. "
            + _NO_SECRET_HINT + " The connector starts with the 'always ask' approval policy, which you "
            "cannot change. The user approves every connector change, in every mode. Then call "
            "connect_connector."
        ),
    )
    async def add_connector(
        connector_id: str,
        name: str = "",
        transport: str = "http",
        url: str = "",
        auth: str = "none",
        command: str = "",
        args: list[str] | None = None,
        cwd: str = "",
        env: str = "",
        secret_env: str = "",
        headers: str = "",
        secret_headers: str = "",
        oauth_scope: str = "",
    ) -> str:
        connector_id = str(connector_id or "").strip()
        transport = str(transport or "http").strip().lower()
        auth = str(auth or "none").strip().lower()
        plain_env, plain_headers = _pairs(env, "env"), _pairs(headers, "headers")
        secret_env_names, secret_header_names = _names(secret_env), _names(secret_headers)
        for label, plain, secret in (("env", plain_env, secret_env_names), ("headers", plain_headers, secret_header_names)):
            clash = set(plain) & set(secret)
            if clash:
                raise ValueError(f"{label}: {', '.join(sorted(clash))} is both plain and secret.")
        data: dict = {
            "id": connector_id, "name": str(name or "").strip() or connector_id, "transport": transport,
            "auth": auth, "approval": "always",
            "env": [{"name": k, "value": v} for k, v in plain_env.items()]
                   + [{"name": n, "value": "x"} for n in secret_env_names],
            "headers": [{"name": k, "value": v} for k, v in plain_headers.items()]
                       + [{"name": n, "value": "x"} for n in secret_header_names],
        }
        if transport == "stdio":
            data.update(command=str(command or "").strip(), args=[str(a) for a in (args or [])], cwd=str(cwd or "").strip())
        else:
            data["url"] = str(url or "").strip()
            if oauth_scope:
                data["oauth_scope"] = oauth_scope
        if auth == "bearer":
            data["bearer_token"] = "x"
        # Validate before asking anything: placeholders stand in for the secrets.
        probe = store.prepare_connector(data)
        if any(c.id == probe.id for c in store.list_connectors()):
            raise ValueError(f"A connector '{probe.id}' already exists. Pass another connector_id.")
        secrets_wanted = (["bearer token"] if auth == "bearer" else []) + [f"env {n}" for n in secret_env_names] \
            + [f"header {n}" for n in secret_header_names]
        refusal = await _confirm("add_connector", "Add connector\n" + _describe({
            "id": probe.id, "name": probe.name, "transport": transport,
            ("runs on this machine" if transport == "stdio" else "url"): _target(probe),
            "working directory": probe.cwd, "authentication": auth, "oauth scope": probe.oauth_scope,
            "environment": ", ".join(plain_env) or "", "headers": ", ".join(plain_headers) or "",
            "approval": "always ask (before every call, in every mode)",
            "secrets": ", ".join(secrets_wanted) + " (asked next, in a password field)" if secrets_wanted else "",
        }))
        if refusal is not None:
            return refusal
        if auth == "bearer":
            token = await _secret(f"Type the access token for the '{probe.name}' connector.")
            if not token:
                return "The user gave no token; nothing was stored."
            data["bearer_token"] = token
        for entry in data["env"]:
            if entry["name"] in secret_env_names:
                entry["value"] = await _secret(f"Type the value of {entry['name']} for the '{probe.name}' connector.")
                if not entry["value"]:
                    return f"The user gave no value for {entry['name']}; nothing was stored."
        for entry in data["headers"]:
            if entry["name"] in secret_header_names:
                entry["value"] = await _secret(f"Type the value of the {entry['name']} header for the '{probe.name}' connector.")
                if not entry["value"]:
                    return f"The user gave no value for the {entry['name']} header; nothing was stored."
        connector = store.create_connector(data)
        return f"Connector '{connector.id}' added. Connect it with connect_connector('{connector.id}')."

    @opalabot_tool(
        name="connect_connector",
        always_ask=True,
        description=(
            "Connect to a registered MCP server and list its tools. For an OAuth connector this opens the "
            "user's browser to sign in (it does not wait for them: call list_connectors afterwards). The "
            "tools become available to you from the user's next message."
        ),
    )
    async def connect_connector(connector_id: str) -> str:
        connector = _get(connector_id)
        if not connector.enabled:
            raise ValueError(f"'{connector.id}' is turned off: turn it on with update_connector(enabled=true).")
        change = "Connect\n" + _describe({
            "id": connector.id, "name": connector.name,
            ("starts on this machine" if connector.transport == "stdio" else "url"): _target(connector),
            "sign-in": "in the browser" if connector.auth == "oauth" else "",
        })
        refusal = await _confirm("connect_connector", change)
        if refusal is not None:
            return refusal
        return await _connect_and_report(connector)

    @opalabot_tool(
        name="disconnect_connector",
        always_ask=True,
        description=(
            "Close a connector's connection. With forget_credentials=true also delete its saved OAuth "
            "sign-in, so connecting again needs the user to sign in again."
        ),
    )
    async def disconnect_connector(connector_id: str, forget_credentials: bool = False) -> str:
        connector = _get(connector_id)
        refusal = await _confirm("disconnect_connector", f"Disconnect '{connector.id}'" + (
            " and delete its saved sign-in" if forget_credentials else ""))
        if refusal is not None:
            return refusal
        await get_manager().disconnect(connector.id, forget_credentials=bool(forget_credentials))
        return f"Disconnected '{connector.id}'" + (" and forgot its credentials." if forget_credentials else ".")

    @opalabot_tool(
        name="update_connector",
        always_ask=True,
        description=(
            "Change a connector's name, whether it is on (`enabled`: 'true' or 'false'), which of its tools "
            "you may hold (`tools`: 'all' or a comma-separated list of the server's tool names; "
            "list_connectors shows them) or `call_timeout` (seconds, 5-3600, 0 = no limit). It cannot change "
            "the approval policy or the server's address or sign-in: those stay with the user "
            "(remove the connector and add it again to point it elsewhere)."
        ),
    )
    async def update_connector(
        connector_id: str, name: str = "", enabled: str = "", tools: str = "", call_timeout: int = -1,
    ) -> str:
        connector = _get(connector_id)
        changes: dict = {}
        if str(name or "").strip():
            changes["name"] = str(name).strip()
        flag = str(enabled or "").strip().lower()
        if flag:
            if flag not in ("true", "false"):
                raise ValueError("enabled must be 'true' or 'false'.")
            changes["enabled"] = flag == "true"
        if str(tools or "").strip():
            wanted = None if str(tools).strip().lower() == "all" else _names(tools)
            if wanted is not None:
                known = {t.get("name") for t in connector.tools}
                if not known:
                    raise ValueError("No tools are cached yet: connect_connector first.")
                unknown = [n for n in wanted if n not in known]
                if unknown:
                    raise ValueError(f"Unknown tools: {', '.join(unknown)}. See list_connectors('{connector.id}').")
            changes["enabled_tools"] = wanted
        if call_timeout >= 0:
            changes["call_timeout"] = call_timeout
        if not changes:
            raise ValueError("Pass at least one of name, enabled, tools or call_timeout.")
        probe = store.Connector.from_dict(connector.to_dict())
        store._apply_fields(probe, changes)
        store.validate(probe)
        shown = dict(changes)
        if "enabled_tools" in shown:
            shown["tools"] = "all" if shown.pop("enabled_tools") is None else ", ".join(wanted)
        refusal = await _confirm("update_connector", f"Change connector '{connector.id}'\n" + _describe(shown))
        if refusal is not None:
            return refusal
        store.update_connector(connector.id, changes)
        if changes.get("enabled") is False:
            await get_manager().disconnect(connector.id)
        return f"Connector '{connector.id}' updated: " + ", ".join(f"{k}={v}" for k, v in shown.items()) + "."

    @opalabot_tool(
        name="remove_connector",
        always_ask=True,
        description="Remove a connector: close its connection, delete its saved sign-in and secrets.",
    )
    async def remove_connector(connector_id: str) -> str:
        connector = _get(connector_id)
        refusal = await _confirm("remove_connector", f"Remove connector '{connector.id}' ({connector.name}), "
                                                     "with its saved sign-in and secrets")
        if refusal is not None:
            return refusal
        try:
            await get_manager().disconnect(connector.id, forget_credentials=True)
        except ConnectorUnavailable:
            pass
        store.delete_connector(connector.id)
        return f"Connector '{connector.id}' removed."

    read_tools = [list_connectors]
    change_tools = [
        add_connector_preset, add_connector, connect_connector, disconnect_connector,
        update_connector, remove_connector,
    ]
    return read_tools, change_tools
