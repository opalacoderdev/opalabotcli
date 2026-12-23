"""The main agent's model-catalog tools (PROJECT_DESIGN 2.20.2).

The catalog -- provider connections holding credentials, and models registered
under them -- was writable only by the user: the desktop Settings dialogs and the
``/providers`` / ``/models`` commands (`cli_catalog.py`). Asked to "add model X",
the agent could only hand those commands back to the user. These tools let it do
the work itself, under three rules:

* **The agent never handles an API key.** No tool takes a key as an argument
  and none returns one. When a connection needs a key, the tool asks the user
  for it through a ``secret`` input request (a password field in the desktop
  app, no echo in the terminal) and stores the answer directly; the model only
  learns whether a key is set. A key typed into the chat would have gone to the
  LLM provider and stayed in the chat history.
* **Every change asks the user, in every mode.** The catalog is shared by all
  projects and holds credentials, so a change is confirmed even in ``auto``
  (``always_ask``), with a question naming the exact change. In ``plan`` mode
  they are offered but refuse, saying to put the change in a plan
  (`_plan_mode_refusal`). Listing is safe and free.
* **Validation is the CLI's.** Fields are written ``key=value`` and read by
  `cli_catalog.parse_pairs`, so an unknown field is refused with the list of
  known ones rather than stored as an inference parameter that does nothing.
"""
from __future__ import annotations

from typing import Any

from .cli_catalog import (
    _CONNECTION_ALIASES,
    _CONNECTION_FIELDS,
    _CONNECTION_OWNED,
    _MODEL_ALIASES,
    _MODEL_FIELDS,
    ArgumentError,
    _describe_num_ctx,
    _discover_saved_model_window,
    _ollama_problem_warning,
    closest_model_id,
    parse_pairs,
)
from .i18n import _
from .prompt_profiles import DEFAULT_FEATURES, FEATURE_IDS

#: The role a tool names, and the project/chat column that stores it.
_ROLE_COLUMNS = {"main": "model", "worker": "worker_model", "team": "team_model"}

_NO_KEY_HINT = (
    "Never ask the user to type an API key in the chat: call set_provider_api_key, "
    "which asks for it in a password field the key never leaves."
)


def _session():
    from . import tools

    return tools._PROJECT_SESSION, tools._PROJECT_STORE


def _project_store():
    _project, store = _session()
    if store is not None:
        return store
    from .config import DEFAULT_DB_PATH
    from .project import ProjectStore

    return ProjectStore(db_path=DEFAULT_DB_PATH)


def _parse(fields: str, known: dict[str, str], aliases: dict[str, str], *, allow_extra: bool):
    try:
        return parse_pairs([fields or ""], known, aliases, allow_extra=allow_extra)
    except ArgumentError as exc:
        raise ValueError(str(exc)) from None


def _unknown_model(model_id: str) -> ValueError:
    message = f"Model '{model_id}' is not in the catalog."
    suggestion = closest_model_id(model_id)
    if suggestion:
        message += f" Did you mean '{suggestion}'?"
    return ValueError(message + " Call list_model_catalog to see the ids.")


def _unknown_connection(connection_id: str) -> ValueError:
    return ValueError(
        f"No provider connection '{connection_id}'. Call list_model_catalog to see the ids, "
        "or add_provider_connection to register one."
    )


def _describe(values: dict[str, Any]) -> str:
    return "\n".join(f"  {key}: {value}" for key, value in values.items() if value not in (None, ""))


def _plan_mode_refusal(tool: str) -> str | None:
    """The refusal of a change asked for while planning, or None outside plan mode.

    The change tools are offered in plan mode so the model knows they exist and
    can plan with them (`memgpt_runtime.build_chat_orchestrator`); this says how.
    """
    from . import tools

    mode = str(getattr(tools._PROJECT_SESSION, "mode", "") or "").strip().lower()
    if mode != "plan" or tools._EXTERNAL_CALL_APPROVED.get():
        return None
    return (
        f"[BLOCKED] {tool} does not run in plan mode, where nothing is changed. The tool exists and works "
        "once a plan is approved: put this change in your plan (the exact tool calls and their arguments) "
        f"and submit it with create_plan; after the user approves it, call {tool}. Do not tell the user "
        "you lack this tool or hand them slash commands instead."
    )


async def _confirm(tool: str, change: str) -> str | None:
    from .tools import confirm_tool_call

    refusal = _plan_mode_refusal(tool)
    if refusal is not None:
        return refusal
    note = _("catalog_shared_note")
    return await confirm_tool_call(tool, _("model_settings_change_question", change=f"{change}\n\n{note}"))


async def _confirm_project(tool: str, change: str) -> str | None:
    from .tools import confirm_tool_call

    refusal = _plan_mode_refusal(tool)
    if refusal is not None:
        return refusal
    return await confirm_tool_call(tool, _("model_settings_change_question", change=change))


async def _ask_secret(prompt: str) -> str:
    """The user's answer to a secret request; "" when unanswered or unattended."""
    import asyncio

    from .agent_stdin import request_user_input

    try:
        return str(await request_user_input(prompt, input_type="secret")).strip()
    except asyncio.TimeoutError:
        return ""


def _connection_line(connection: dict, model_count: int) -> str:
    key = "set" if connection.get("api_key") else "not set"
    return (
        f"- `{connection['id']}`: label={connection.get('label') or '-'}, "
        f"provider={connection.get('provider') or '-'}, "
        f"api_base={connection.get('api_base') or '-'}, api_key={key}, models={model_count}"
    )


def _model_line(model: dict) -> str:
    parts = [
        f"connection={model.get('connection_id') or '-'}",
        f"num_ctx={_describe_num_ctx(model)}",
        f"supports_thinking={'yes' if model.get('supports_thinking') else 'no'}",
        f"profile={model.get('prompt_profile')}/{model.get('orchestrator_policy')}",
    ]
    parts.append(f"features={','.join(model.get('prompt_features') or []) or 'none'}")
    for key in ("temperature", "max_tokens", "top_p", "top_k", "reasoning_effort"):
        if model.get(key) is not None:
            parts.append(f"{key}={model[key]}")
    for key, value in (model.get("extra_model_params") or {}).items():
        parts.append(f"extra.{key}={value}")
    return f"- `{model.get('id')}`: " + ", ".join(parts)


def catalog_summary() -> str:
    """The catalog and this chat's models as the agent reads them: never a key."""
    from .models_store import get_default_model_id, load_connections, load_models

    connections = load_connections()
    models = load_models()
    counts: dict[str, int] = {}
    for model in models:
        counts[model.get("connection_id", "")] = counts.get(model.get("connection_id", ""), 0) + 1

    lines = ["## Provider connections (credentials)"]
    lines += [_connection_line(c, counts.get(c["id"], 0)) for c in connections] or ["(none)"]
    lines.append("\n## Catalog models")
    lines += [_model_line(m) for m in models] or ["(none)"]
    lines.append(f"\nGlobal default model: {get_default_model_id() or '(none)'}")

    project, _store = _session()
    if project is not None:
        from .project import resolve_chat_models

        resolution = resolve_chat_models(project)
        team = str(getattr(project, "team_model", "") or "")
        lines.append("\n## This chat")
        lines.append(f"- main: {resolution.model or '(none)'} (from: {resolution.model_source or 'nothing'})")
        lines.append(
            f"- worker: {resolution.worker_model or resolution.model or '(none)'} "
            f"(from: {resolution.worker_source})"
        )
        lines.append(f"- team: {team or 'follows the worker model'}")
        lines.append(
            f"- project defaults: main={getattr(project, 'model', '') or '-'}, "
            f"worker={getattr(project, 'worker_model', '') or '-'}"
        )
    return "\n".join(lines)


def build_catalog_tools() -> tuple[list, list]:
    """``(read tools, change tools)``, built against `tools.opalabot_tool`.

    The read tool belongs in every mode's list; the change tools only where
    execution is possible (`memgpt_runtime.build_chat_orchestrator`).
    """
    from .tools import opalabot_tool

    @opalabot_tool(
        name="list_model_catalog",
        is_safe=True,
        description=(
            "List OpalaBot's model catalog: the provider connections (credentials; shows only whether an "
            "API key is set, never the key), the models registered under them with their settings, the "
            "global default model, and the models THIS chat runs on (main, worker, team) with where each "
            "choice comes from. Call it before adding or changing anything, to reuse an existing "
            "connection and to get exact ids."
        ),
    )
    def list_model_catalog() -> str:
        return catalog_summary()

    @opalabot_tool(
        name="add_provider_connection",
        always_ask=True,
        description=(
            "Register a provider connection in OpalaBot's model catalog: the credentials every model under it "
            "uses. `provider` is the LiteLLM provider slug (openai, anthropic, gemini, openrouter, ollama, "
            "ollama_chat, deepseek, groq, ...); an OpenAI-compatible service uses provider='openai' with its "
            "base URL in `api_base`. `connection_id` is derived from the label when empty. With "
            "needs_api_key=true (default) the user is asked for the key in a password field after approving; "
            "the key is stored without passing through you, and you only learn whether one was given. "
            + _NO_KEY_HINT
            + " The user approves every catalog change, in every mode. Then register models under it with "
            "add_catalog_model."
        ),
    )
    async def add_provider_connection(
        label: str,
        provider: str,
        api_base: str = "",
        connection_id: str = "",
        needs_api_key: bool = True,
    ) -> str:
        from .models_store import (
            add_or_update_connection,
            ensure_default_openrouter_free_model,
            get_connection,
            suggest_connection_id,
        )

        label = str(label or "").strip()
        provider = str(provider or "").strip()
        if not label or not provider:
            raise ValueError("add_provider_connection needs a label and a provider.")
        connection_id = str(connection_id or "").strip() or suggest_connection_id(label)
        if get_connection(connection_id) is not None:
            raise ValueError(
                f"A provider connection '{connection_id}' already exists. Change it with "
                "update_provider_connection or set_provider_api_key, or pass another connection_id."
            )
        payload = {
            "id": connection_id,
            "label": label,
            "provider": provider,
            "api_base": str(api_base or "").strip(),
            "api_key": "",
        }
        change = "Add provider connection\n" + _describe({
            "id": connection_id, "label": label, "provider": provider, "api_base": payload["api_base"],
            "api_key": "asked next, in a password field" if needs_api_key else "none",
        })
        refusal = await _confirm("add_provider_connection", change)
        if refusal is not None:
            return refusal
        key_given = False
        if needs_api_key:
            payload["api_key"] = await _ask_secret(_("provider_api_key_prompt", label=label, id=connection_id))
            key_given = bool(payload["api_key"])
        add_or_update_connection(payload)

        result = [f"Provider connection '{connection_id}' registered (provider={provider})."]
        if needs_api_key:
            result.append(
                "The user gave an API key; it is stored." if key_given
                else "The user gave no API key: the connection is stored without one. "
                "If the provider needs a key, call set_provider_api_key."
            )
        if provider.lower() == "openrouter":
            added = ensure_default_openrouter_free_model(connection_id)
            if added and added.get("id"):
                await _discover_saved_model_window(added["id"])
                result.append(f"The default free model '{added['id']}' was registered under it.")
        result.append(f"Register models under it with add_catalog_model(connection_id='{connection_id}', ...).")
        return " ".join(result)

    @opalabot_tool(
        name="set_provider_api_key",
        always_ask=True,
        description=(
            "Ask the user for a provider connection's API key, in a password field, and store it. The key "
            "never passes through you; you only learn whether the user gave one (an empty answer keeps the "
            "current key). " + _NO_KEY_HINT
        ),
    )
    async def set_provider_api_key(connection_id: str) -> str:
        from .models_store import add_or_update_connection, get_connection

        connection_id = str(connection_id or "").strip()
        existing = get_connection(connection_id)
        if existing is None:
            raise _unknown_connection(connection_id)
        label = existing.get("label") or connection_id
        refusal = await _confirm(
            "set_provider_api_key",
            f"Set the API key of provider connection '{connection_id}' ({label})",
        )
        if refusal is not None:
            return refusal
        key = await _ask_secret(_("provider_new_api_key_prompt", label=label, id=connection_id))
        if not key:
            return f"The user gave no key; connection '{connection_id}' keeps its current key."
        payload = dict(existing)
        payload["api_key"] = key
        add_or_update_connection(payload)
        return f"The API key of connection '{connection_id}' was updated."

    @opalabot_tool(
        name="update_provider_connection",
        always_ask=True,
        description=(
            "Change a provider connection's label, provider or api_base, keeping the other fields and the "
            "stored key. `fields` is key=value pairs separated by spaces, quoted where a value has spaces: "
            "label=\"OpenCode Go\" api_base=https://example.com/v1. The id never changes. The key is changed "
            "only with set_provider_api_key."
        ),
    )
    async def update_provider_connection(connection_id: str, fields: str) -> str:
        from .models_store import add_or_update_connection, get_connection

        connection_id = str(connection_id or "").strip()
        existing = get_connection(connection_id)
        if existing is None:
            raise _unknown_connection(connection_id)
        values, _extra = _parse(fields, _CONNECTION_FIELDS, _CONNECTION_ALIASES, allow_extra=False)
        if "api_key" in values:
            raise ValueError("update_provider_connection does not take an API key. " + _NO_KEY_HINT)
        if "id" in values:
            raise ValueError("A provider connection's id never changes: models refer to it.")
        if not values:
            raise ValueError("Pass at least one field to change: label, provider or api_base.")
        payload = dict(existing)
        payload.update(values)
        for required in ("label", "provider"):
            if not str(payload.get(required) or "").strip():
                raise ValueError(f"A provider connection's {required} cannot be empty.")
        refusal = await _confirm(
            "update_provider_connection",
            f"Change provider connection '{connection_id}'\n" + _describe(values),
        )
        if refusal is not None:
            return refusal
        add_or_update_connection(payload)
        return f"Provider connection '{connection_id}' updated: " + ", ".join(f"{k}={v}" for k, v in values.items())

    @opalabot_tool(
        name="remove_provider_connection",
        always_ask=True,
        description=(
            "Remove a provider connection and its stored key. Refused while a catalog model still uses it: "
            "remove those models first (remove_catalog_model)."
        ),
    )
    async def remove_provider_connection(connection_id: str) -> str:
        from .models_store import delete_connection, get_connection, load_models

        connection_id = str(connection_id or "").strip()
        if get_connection(connection_id) is None:
            raise _unknown_connection(connection_id)
        users = [m["id"] for m in load_models() if m.get("connection_id") == connection_id]
        if users:
            raise ValueError(
                f"Connection '{connection_id}' is still used by: {', '.join(users)}. Remove those models first."
            )
        refusal = await _confirm("remove_provider_connection", f"Remove provider connection '{connection_id}'")
        if refusal is not None:
            return refusal
        delete_connection(connection_id)
        return f"Provider connection '{connection_id}' removed."

    @opalabot_tool(
        name="add_catalog_model",
        always_ask=True,
        description=(
            "Register a model in OpalaBot's catalog under an existing provider connection. `name` is the "
            "model name the provider expects (for example glm-5.3, gpt-4o-mini, qwen3:32b). `fields` "
            "(optional) is key=value pairs separated by spaces: num_ctx (context window; leave it out to "
            "detect it), supports_thinking=true|false, prompt_profile=detailed|concise (how much "
            "guidance the main agent gets), prompt_features=<comma-separated groups of tools the main "
            f"agent holds: {','.join(FEATURE_IDS)}, or none; default {','.join(DEFAULT_FEATURES)}>, "
            "orchestrator_policy=direct|delegate, edit_assist=true|false (assisted file editing for "
            "a model whose edits fail because it does not copy text exactly), temperature, max_tokens, "
            "top_p, top_k, min_p, seed, "
            "reasoning_effort, frequency_penalty, presence_penalty, repetition_penalty, "
            "requires_single_system_message, id; extra.<name>=<value> for any other provider parameter. "
            "An unknown field is refused. Returns the model id; make a chat or the project use it with "
            "set_active_model."
        ),
    )
    async def add_catalog_model(connection_id: str, name: str, fields: str = "") -> str:
        from .models_store import add_or_update_model, get_connection, get_model, suggest_model_id

        connection_id = str(connection_id or "").strip()
        name = str(name or "").strip()
        if not name:
            raise ValueError("add_catalog_model needs the model's name.")
        connection = get_connection(connection_id)
        if connection is None:
            raise _unknown_connection(connection_id)
        values, extra = _parse(fields, _MODEL_FIELDS, _MODEL_ALIASES, allow_extra=True)
        for owned in ("name", "connection_id"):
            if owned in values:
                raise ValueError(f"Pass {owned} as its own argument, not in `fields`.")
        payload: dict[str, Any] = dict(values)
        payload["name"] = name
        payload["connection_id"] = connection_id
        payload["id"] = str(values.get("id") or "").strip() or suggest_model_id(
            connection.get("provider", ""), name, connection_id
        )
        if get_model(payload["id"]) is not None:
            raise ValueError(
                f"The catalog already has '{payload['id']}'. Change it with update_catalog_model."
            )
        if extra:
            payload["extra_model_params"] = extra
        shown = {"id": payload["id"], "name": name, "connection": connection_id}
        shown.update({k: v for k, v in values.items() if k != "id"})
        shown.update({f"extra.{k}": v for k, v in extra.items()})
        refusal = await _confirm("add_catalog_model", "Add catalog model\n" + _describe(shown))
        if refusal is not None:
            return refusal
        add_or_update_model(payload)
        await _discover_saved_model_window(payload["id"])
        saved = get_model(payload["id"]) or payload
        warning = await _ollama_problem_warning(payload["id"])
        return (
            f"Model '{payload['id']}' registered.\n{_model_line(saved)}"
            + (f"\nWarning: {warning}" if warning else "")
            + f"\nIt is not in use yet. To run it in this chat: set_active_model(role='main', "
            f"model_id='{payload['id']}')."
        )

    @opalabot_tool(
        name="update_catalog_model",
        always_ask=True,
        description=(
            "Change fields of a catalog model, keeping the others. `fields` is key=value pairs, as for "
            "add_catalog_model (connection_id moves it to another connection; extra.<name>=<value> adds a "
            "provider parameter). The change applies to every project using the model."
        ),
    )
    async def update_catalog_model(model_id: str, fields: str) -> str:
        from .models_store import add_or_update_model, get_connection, get_model

        model_id = str(model_id or "").strip()
        model = get_model(model_id)
        if model is None:
            raise _unknown_model(model_id)
        values, extra = _parse(fields, _MODEL_FIELDS, _MODEL_ALIASES, allow_extra=True)
        if not values and not extra:
            raise ValueError("Pass at least one field to change.")
        if values.get("connection_id") and get_connection(values["connection_id"]) is None:
            raise _unknown_connection(values["connection_id"])
        payload = {k: v for k, v in model.items() if k not in _CONNECTION_OWNED}
        payload.update(values)
        payload["previous_id"] = model_id
        if extra:
            merged = dict(model.get("extra_model_params") or {})
            merged.update(extra)
            payload["extra_model_params"] = merged
        shown = dict(values)
        shown.update({f"extra.{k}": v for k, v in extra.items()})
        refusal = await _confirm("update_catalog_model", f"Change catalog model '{model_id}'\n" + _describe(shown))
        if refusal is not None:
            return refusal
        add_or_update_model(payload)
        new_id = payload.get("id") or model_id
        await _discover_saved_model_window(new_id)
        saved = get_model(new_id) or payload
        warning = await _ollama_problem_warning(new_id)
        return f"Model '{new_id}' updated.\n{_model_line(saved)}" + (f"\nWarning: {warning}" if warning else "")

    @opalabot_tool(
        name="remove_catalog_model",
        always_ask=True,
        description="Remove a model from OpalaBot's catalog. Its provider connection and key stay.",
    )
    async def remove_catalog_model(model_id: str) -> str:
        from .models_store import delete_model, get_model

        model_id = str(model_id or "").strip()
        if get_model(model_id) is None:
            raise _unknown_model(model_id)
        refusal = await _confirm("remove_catalog_model", f"Remove catalog model '{model_id}'")
        if refusal is not None:
            return refusal
        delete_model(model_id)
        return f"Model '{model_id}' removed from the catalog."

    @opalabot_tool(
        name="set_active_model",
        always_ask=True,
        description=(
            "Choose the model a role runs on. role: 'main' (you, the main agent), 'worker' (helpers) or "
            "'team' (agent teams; project scope only). scope: 'chat' (default: only this chat) or "
            "'project' (the project's default, used by chats that did not pick their own). `model_id` must "
            "be a catalog id (list_model_catalog); an empty model_id clears the choice so it follows the "
            "default again. The change takes effect from the user's next message: this turn keeps its model."
        ),
    )
    async def set_active_model(role: str, model_id: str, scope: str = "chat") -> str:
        from .models_store import get_model

        role = str(role or "").strip().lower()
        scope = str(scope or "chat").strip().lower()
        model_id = str(model_id or "").strip()
        if role not in _ROLE_COLUMNS:
            raise ValueError("role must be 'main', 'worker' or 'team'.")
        if scope not in ("chat", "project"):
            raise ValueError("scope must be 'chat' or 'project'.")
        if role == "team" and scope == "chat":
            raise ValueError("The team model is a project setting: use scope='project'.")
        if model_id and get_model(model_id) is None:
            raise _unknown_model(model_id)
        project, _store = _session()
        if project is None or not getattr(project, "name", ""):
            raise ValueError("No project is open.")
        column = _ROLE_COLUMNS[role]
        chat_id = str(getattr(project, "current_chat_id", "") or "")
        if scope == "chat" and not chat_id:
            raise ValueError("This turn has no chat; use scope='project'.")

        target = f"this chat's {role} model" if scope == "chat" else f"project '{project.name}' default {role} model"
        new_value = model_id or ("the project's default" if scope == "chat" else "the fallback (none set)")
        refusal = await _confirm_project("set_active_model", f"Set {target} to: {new_value}")
        if refusal is not None:
            return refusal

        store = _project_store()
        if scope == "chat":
            store.set_chat_model(project.name, chat_id, column, model_id)
            setattr(project, f"chat_{column}", model_id)
        else:
            store.set_project_model(project.name, column, model_id)
            setattr(project, column, model_id)

        note = ""
        if scope == "project" and role in ("main", "worker"):
            chat_override = str(getattr(project, f"chat_{column}", "") or "")
            if chat_override:
                note = (
                    f" Note: this chat picked its own {role} model ('{chat_override}'), which still wins here; "
                    "use scope='chat' to change it."
                )
        return f"{target[0].upper()}{target[1:]} set to {new_value}. It applies from the next message.{note}"

    read_tools = [list_model_catalog]
    change_tools = [
        add_provider_connection,
        set_provider_api_key,
        update_provider_connection,
        remove_provider_connection,
        add_catalog_model,
        update_catalog_model,
        remove_catalog_model,
        set_active_model,
    ]
    return read_tools, change_tools
