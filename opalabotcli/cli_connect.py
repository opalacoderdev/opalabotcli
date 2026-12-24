"""`/connect`: from a provider to a working model, in one go (PROJECT_DESIGN 2.20.10).

The user picks a provider, signs in or gives a key, picks one of the models the
provider itself lists, and says where to use it. The provider's answer to the
listing is what checks the key, so nothing typed is stored before it was accepted
and a model was picked; only the OpenRouter sign-in saves its connection by itself.
"""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from rich.markup import escape as _escape

from . import models_store, quickstart
from . import terminal as T
from .cli_commands import REPLState, _registry
from .i18n import _

#: A longer model list is filtered by a piece of the name before the menu.
FILTER_ABOVE = 20


@dataclass(frozen=True)
class Provider:
    key: str
    label: str
    provider: str
    api_base: str = ""
    #: "key", "openrouter" (browser sign-in, or a key), "ollama" (none) or
    #: "server" (any OpenAI-compatible address, with its key).
    access: str = "key"


PROVIDERS: tuple[Provider, ...] = (
    Provider("openrouter", "OpenRouter", "openrouter", models_store.OPENROUTER_API_BASE, "openrouter"),
    Provider("opencode-go", quickstart.OPENCODE_GO_LABEL, quickstart.OPENCODE_GO_PROVIDER,
             quickstart.OPENCODE_GO_API_BASE),
    Provider("anthropic", "Anthropic", "anthropic"),
    Provider("openai", "OpenAI", "openai"),
    Provider("gemini", "Google Gemini", "gemini"),
    Provider("deepseek", "DeepSeek", "deepseek"),
    Provider("groq", "Groq", "groq"),
    Provider("mistral", "Mistral", "mistral"),
    Provider("xai", "xAI", "xai"),
    Provider("ollama", "Ollama", "ollama", access="ollama"),
    Provider("server", "", "openai", access="server"),
)


class _Cancelled(Exception):
    """The user backed out of a menu."""


def _public_base(provider: str) -> str:
    from .provider_models import ANTHROPIC_API_BASE, GEMINI_API_BASE, OPENAI_COMPATIBLE_BASES

    return {"anthropic": ANTHROPIC_API_BASE, "gemini": GEMINI_API_BASE, **OPENAI_COMPATIBLE_BASES}.get(provider, "")


def provider_of(connection: dict) -> str:
    """The key of the `PROVIDERS` entry a saved connection belongs to, or ""."""
    name = str(connection.get("provider") or "").strip().lower()
    base = str(connection.get("api_base") or "").strip().rstrip("/")
    if name in ("ollama", "ollama_chat"):
        return "ollama"
    for entry in PROVIDERS:
        if entry.access not in ("key", "openrouter") or entry.provider != name:
            continue
        if base == (entry.api_base or _public_base(name)).rstrip("/") or (not base and not entry.api_base):
            return entry.key
    if name == "openrouter" and not base:
        return "openrouter"
    return "server" if name == "openai" else ""


async def _pick(title: str, options: list[tuple], current: str | None = None) -> str:
    choice = await T.achoose(title, options, current=current)
    if choice is None:
        raise _Cancelled
    return choice


def _ask_key(entry: Provider) -> str:
    """The key typed, or "" when the provider's environment variable is to be used."""
    from .api_keys import get_env_var_for_model
    from .cli_catalog import _prompt_line

    if entry.access == "server":
        label, variable = _("cli_connect_server_key"), ""
    else:
        label = _("cli_connect_key", provider=entry.label)
        # OpenCode Go speaks OpenAI's protocol, but OpenAI's key is not its key.
        variable = "" if entry.key == "opencode-go" else get_env_var_for_model(f"{entry.provider}/model")
    if variable and os.getenv(variable):
        return _prompt_line(_("cli_connect_key_or_env", label=label, variable=variable), secret=True)
    key = _prompt_line(label, secret=True)
    if not key:
        raise _Cancelled
    return key


def _new_connection(entry: Provider) -> dict:
    from .cli_catalog import _prompt_required

    label, base = entry.label, entry.api_base
    if entry.access == "server":
        base = _prompt_required(_("cli_connect_server_url")).rstrip("/")
        address = urlsplit(base)
        if address.scheme not in ("http", "https") or not address.hostname:
            raise ValueError(_("cli_connect_server_url_invalid", url=base))
        label = address.netloc.rpartition("@")[2]
    return {"id": models_store.suggest_connection_id(label), "label": label, "provider": entry.provider,
            "api_key": _ask_key(entry), "api_base": base}


async def _sign_in(connection_id: str = "") -> dict:
    from .cli_catalog import openrouter_sign_in

    result = await openrouter_sign_in(connection_id=connection_id)
    if not result:  # already reported
        raise _Cancelled
    saved = models_store.get_connection((result.get("connection") or {}).get("id") or "")
    if saved is None:
        raise ValueError(_("cli_connect_sign_in_lost"))
    return saved


async def _connection_for(entry: Provider) -> dict:
    """The connection to use: a saved one, one with its key replaced, or a new one."""
    if entry.access == "ollama":
        saved = [c for c in models_store.load_connections() if provider_of(c) == "ollama"]
        local = models_store.local_ollama_connection()
        choices = saved if local["registered"] else [local, *saved]
        if len(choices) == 1:
            return choices[0]
        picked = await _pick(_("cli_connect_which"), [(c["id"], c["label"], c["api_base"]) for c in choices])
        return next(c for c in choices if c["id"] == picked)

    saved = {c["id"]: c for c in models_store.load_connections() if provider_of(c) == entry.key}
    options: list[tuple] = []
    for connection_id, connection in saved.items():
        name = connection["label"] or connection_id
        options.append((f"use {connection_id}", _("cli_connect_use_saved", name=name)))
        if entry.access == "openrouter":
            options.append((f"login {connection_id}", _("cli_connect_sign_in_again", name=name)))
        options.append((f"key {connection_id}", _("cli_connect_replace_key", name=name)))
    if not saved and entry.access == "openrouter":
        options += [("login ", _("cli_connect_sign_in")), ("new ", _("cli_connect_paste_key"))]
    elif saved and entry.access == "server":
        options.append(("new ", _("cli_connect_new_server")))
    if not options:
        return _new_connection(entry)
    action, _sep, connection_id = (await _pick(_("cli_connect_how"), options)).partition(" ")
    if action == "use":
        return saved[connection_id]
    if action == "login":
        return await _sign_in(connection_id)
    if action == "key":
        return {**saved[connection_id], "api_key": _ask_key(entry)}
    return _new_connection(entry)


async def _pick_model(connection: dict) -> str:
    """The name of one of the models the provider lists for *connection*."""
    from .cli_catalog import _prompt_line
    from .provider_models import check_key, list_provider_models

    T.info(_("cli_connect_listing"))
    await asyncio.to_thread(check_key, connection)
    names = await asyncio.to_thread(list_provider_models, connection)
    if not names:
        raise ValueError(_("cli_connect_no_models"))
    shown = names
    while len(names) > FILTER_ABOVE:
        wanted = _prompt_line(_("cli_connect_filter", count=len(names))).lower()
        shown = [name for name in names if all(part in name.lower() for part in wanted.split())]
        if shown:
            break
        T.warning(_escape(_("cli_connect_no_match", text=wanted)))
    registered = {m["name"] for m in models_store.load_models() if m.get("connection_id") == connection["id"]}
    return await _pick(_("cli_connect_model", count=len(shown)), [
        (name, name, _("cli_connect_registered") if name in registered else "") for name in shown])


def _register(connection: dict, name: str) -> str:
    """Save *connection* and its model *name*; the model's catalog id."""
    fields = {key: connection[key] for key in ("id", "label", "provider", "api_key", "api_base")}
    if fields != {key: (models_store.get_connection(fields["id"]) or {}).get(key) for key in fields}:
        models_store.add_or_update_connection(fields)
    for model in models_store.load_models():
        if model.get("connection_id") == fields["id"] and model.get("name") == name:
            return model["id"]
    model_id = models_store.suggest_model_id(fields["provider"], name, fields["id"])
    models_store.add_or_update_model({
        "id": model_id, "connection_id": fields["id"], "provider": fields["provider"], "name": name,
        "prompt_features": list(quickstart.QUICKSTART_FEATURES),
    })
    return model_id


async def _use(state: REPLState, model_id: str, had_default: bool) -> None:
    """Ask where the model is used; the first model of all becomes the default."""
    project = state.project
    where = "default"
    if had_default:
        options = [("default", _("cli_connect_use_default")), ("none", _("cli_connect_use_none"))]
        if project.current_chat_id:
            options.insert(0, ("chat", _("cli_connect_use_chat")))
        where = await T.achoose(_("cli_connect_where", id=model_id), options) or "none"
    if where == "none":
        T.info(_escape(_("cli_connect_registered_only", id=model_id)))
        return
    if where == "chat":
        project.chat_model = state.store.set_chat_model(project.name, project.current_chat_id, "model", model_id)
        T.success(_escape(_("cli_model_set", model=project.chat_model)))
    else:
        quickstart.make_default(model_id)
        T.success(_escape(_("cli_quickstart_ready", id=model_id)))
        own = str(getattr(project, "chat_model", "") or project.model or "").strip()
        if own and own != model_id:
            T.info(_escape(_("cli_connect_other_model_here", current=own, id=model_id)))
    state.invalidate_memgpt()


async def connect(state: REPLState, wanted: str = "") -> str | None:
    """Run the wizard; the id of the model registered, or None."""
    from .cli_catalog import _discover_saved_model_window, _warn_about_ollama_problem, _WizardCancelled
    from .provider_models import ProviderModelsError

    entries = {entry.key: entry for entry in PROVIDERS}
    if wanted and wanted not in entries:
        T.error(_escape(_("cli_connect_unknown", name=wanted, names=", ".join(entries))))
        return None
    had_default = bool(models_store.get_default_model_id())
    try:
        if not wanted:
            connected = {provider_of(c) for c in models_store.load_connections()}
            wanted = await _pick(_("cli_connect_title"), [
                (e.key, e.label or _("cli_connect_server"), _("cli_connect_connected") if e.key in connected else "")
                for e in PROVIDERS])
        connection = await _connection_for(entries[wanted])
        model_id = _register(connection, await _pick_model(connection))
    except (_Cancelled, KeyboardInterrupt, T.UserCancelled):
        T.warning(_("cli_action_cancelled"))
        return None
    except _WizardCancelled as exc:
        T.warning(str(exc))
        return None
    except (ProviderModelsError, ValueError) as exc:
        T.error(_escape(_("cli_connect_failed", reason=exc)))
        if wanted == "ollama":
            T.info(_("cli_connect_ollama_hint"))
        return None
    await _discover_saved_model_window(model_id)
    await _warn_about_ollama_problem(model_id)
    await _use(state, model_id, had_default)
    T.console.print(f"[dim]{_escape(_('cli_connect_next'))}[/dim]")
    return model_id


@_registry.register(
    "/connect", usage="[provider]", cli_only=True,
    description="Connect a provider and pick one of its models (sign in or paste a key)",
    details="Lists the providers, signs in to OpenRouter in the browser or asks for a key\n"
            "without echo, shows the models the provider offers and registers the one you\n"
            "pick, for this chat or as the default. A key the provider refuses is not saved.\n\n"
            "Examples:\n  /connect                  choose from the list\n"
            "  /connect openrouter       go straight to one provider\n\n"
            "Providers: " + ", ".join(entry.key for entry in PROVIDERS) + "\n"
            "(server: any OpenAI-compatible address, such as vLLM or LM Studio).\n\n"
            "No provider yet? /quickstart also installs a free local model.",
)
async def cmd_connect(state: REPLState, args: list[str]) -> str:
    await connect(state, " ".join(args).strip().lower())
    return "continue"
