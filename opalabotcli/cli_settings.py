"""Commands for the settings that only had a dialog in the desktop app.

* ``/sandbox``: the Docker sandbox (``sandbox_config``), for every project.
* ``/image-gen``: the image model and its output (``image_gen_config``), for every project.
* ``/prompt-prefix``: the text put before this project's messages (``user_prompt_prefix``).
* ``/memory``: the user memory, and whether this project uses it (``user_memory``).
* ``/web-search``: the web search and what answers it (``web_search_config``), for every project.

A connector's OAuth scopes are set with ``/connectors`` (``cli_connectors``).
With no argument each command shows the current state.
"""

from __future__ import annotations

import asyncio
import subprocess

from rich.markup import escape as _escape

from . import image_gen_config, sandbox_config
from . import terminal as T
from .cli_commands import REPLState, _registry
from .i18n import _

# docker_sandbox is imported where it is used: it loads agenticblocks, and this
# module is imported before the prompt opens.


def _row(name: str, value: str) -> None:
    T.console.print(f"  [cyan]{name:<9}[/cyan] {_escape(value)}")


def _on_off(value) -> str:
    return "on" if value else "off"


# ── /sandbox ─────────────────────────────────────────────────────────────────

_SANDBOX_USAGE = "[on | off | image <name> | network bridge|none | pull | recreate]"


async def _report_docker() -> None:
    """Say whether Docker can run the sandbox, and what to do when it cannot."""
    from . import docker_sandbox

    status = await asyncio.to_thread(docker_sandbox.verify_docker)
    if status["ready"]:
        T.success(_("cli_sandbox_ready"))
        return
    T.warning(_escape(status["problem"]))
    if status["action_command"]:
        T.console.print(f"  [bold]{_escape(status['action_command'])}[/bold]")


async def _pull_sandbox_image() -> None:
    from . import docker_sandbox

    docker = docker_sandbox.find_docker_bin()
    if not docker:
        await _report_docker()
        return
    image = sandbox_config.get_sandbox_image()
    # In this terminal, so Docker shows its own progress and Ctrl+C stops it.
    code = await asyncio.to_thread(subprocess.call, [docker, "pull", image])
    if code:
        T.error(_("cli_sandbox_pull_failed", image=_escape(image), code=code))
    else:
        T.success(_("cli_sandbox_pulled", image=_escape(image)))


@_registry.register(
    "/sandbox", usage=_SANDBOX_USAGE, cli_only=True,
    description="Run the agent's commands in a Docker container (experimental)",
    details="Examples:\n  /sandbox                          the settings, and whether Docker is ready\n"
            "  /sandbox on                       run the agent's commands in the container\n"
            "  /sandbox image python:3.12-slim   the image to use\n"
            "  /sandbox pull                     download the image\n"
            "  /sandbox network none             no network inside it (bridge: with network)\n"
            "  /sandbox recreate                 discard this project's container and what was\n"
            "                                    installed in it\n\n"
            "Applies to every project, from the next command. While it is on and Docker is not\n"
            "ready, the agent's commands fail; they never run on this machine instead.",
)
async def cmd_sandbox(state: REPLState, args: list[str]) -> str:
    action, _sep, value = " ".join(args).strip().partition(" ")
    action, value = action.lower(), value.strip()
    if not action:
        config = sandbox_config.load_config()
        _row("sandbox", _on_off(config["enabled"]))
        _row("image", sandbox_config.get_sandbox_image())
        _row("network", sandbox_config.get_sandbox_network())
        await _report_docker()
    elif action in ("on", "off") and not value:
        sandbox_config.save_config({"enabled": action == "on"})
        T.success(_("cli_setting_set", setting="sandbox", value=action))
        if action == "on":
            await _report_docker()
    elif action == "image" and value and not value.startswith("-") and len(value.split()) == 1:
        sandbox_config.save_config({"image": value})
        T.success(_("cli_setting_set", setting="image", value=_escape(value)))
        await _report_docker()
    elif action == "network" and value.lower() in sandbox_config.NETWORKS:
        sandbox_config.save_config({"network": value.lower()})
        T.success(_("cli_setting_set", setting="network", value=value.lower()))
    elif action == "pull" and not value:
        await _pull_sandbox_image()
    elif action == "recreate" and not value:
        from . import docker_sandbox

        ok, message = await asyncio.to_thread(
            docker_sandbox.recreate_project_container, state.project.project_path or "")
        (T.success if ok else T.error)(_escape(message))
    else:
        T.error(_escape(f"/sandbox {_SANDBOX_USAGE}"))
    return "continue"


# ── /image-gen ───────────────────────────────────────────────────────────────

_IMAGE_USAGE = "[on | off | model [<id> | none] | size <WxH> | folder <dir> | route <name> | route default]"


def _save_image_setting(state: REPLState, key: str, value) -> None:
    image_gen_config.save_config({**image_gen_config.load_config(), key: value})
    state.invalidate_memgpt()
    stored = image_gen_config.load_config()[key]
    shown = _on_off(stored) if key == "enabled" else str(stored) or _("cli_setting_none")
    T.success(_("cli_setting_set", setting=f"image-gen {key}", value=_escape(shown)))


async def _pick_image_model(current: str) -> str | None:
    from .models_store import list_image_generation_models

    models = list_image_generation_models()
    if not models:
        T.warning(_escape(_("cli_image_gen_no_models")))
        return None
    choice = await T.achoose(_("cli_image_gen_pick"), [(m["id"], m["id"]) for m in models], current=current)
    if choice is None:
        T.warning(_("cli_action_cancelled"))
    return choice


@_registry.register(
    "/image-gen", "/image_gen", usage=_IMAGE_USAGE, cli_only=True,
    description="Choose the model that generates images, their size and folder",
    details="Examples:\n  /image-gen                   the current settings\n"
            "  /image-gen model             pick among the models that generate images\n"
            "  /image-gen model openai/gpt-image-1\n"
            "  /image-gen size 1024x1024    the default size\n"
            "  /image-gen folder figures    where the files go, inside the project\n"
            "  /image-gen route default     how the model is called: its own route\n"
            "  /image-gen off\n\n"
            "The model must be marked: /models set <id> supports_image_generation=true.\n"
            "The chat's model needs the images tools: /features +images. Applies to every project.",
)
async def cmd_image_gen(state: REPLState, args: list[str]) -> str:
    from agenticblocks.blocks.image.adapters import available_image_routes

    from .models_store import get_model

    action, _sep, value = " ".join(args).strip().partition(" ")
    action, value = action.lower(), value.strip()
    config = image_gen_config.load_config()
    if not action:
        none = _("cli_setting_none")
        _row("image-gen", _on_off(config["enabled"]))
        _row("model", config["model"] or none)
        _row("size", config["size"])
        _row("folder", config["output_dir"])
        _row("route", image_gen_config.resolve_route(config["model"]))
        if config["enabled"] and not config["model"]:
            T.warning(_escape(_("cli_image_gen_no_model")))
    elif action in ("on", "off") and not value:
        _save_image_setting(state, "enabled", action == "on")
    elif action == "model":
        if not value:
            value = await _pick_image_model(config["model"])
            if value is None:
                return "continue"
        if value.lower() == "none":
            value = ""
        else:
            entry = get_model(value)
            if entry is None:
                T.error(_escape(_("cli_model_unknown", model=value)))
                return "continue"
            if not entry.get("supports_image_generation"):
                T.error(_escape(_("cli_image_gen_not_marked", model=value)))
                return "continue"
        _save_image_setting(state, "model", value)
    elif action == "size" and len(value.split()) == 1:
        _save_image_setting(state, "size", value)
    elif action == "folder" and value:
        _save_image_setting(state, "output_dir", value)
    elif action == "route" and value:
        if value != "default" and value not in available_image_routes():
            T.error(_escape(_("cli_image_gen_unknown_route", route=value,
                              routes=", ".join(["default", *available_image_routes()]))))
            return "continue"
        _save_image_setting(state, "route", "" if value == "default" else value)
    else:
        T.error(_escape(f"/image-gen {_IMAGE_USAGE}"))
    return "continue"


# ── /prompt-prefix ───────────────────────────────────────────────────────────


@_registry.register(
    "/prompt-prefix", "/prompt_prefix", usage="[<text> | clear]", cli_only=True,
    description="Show or set the text put before your messages in this project",
    details="Examples:\n  /prompt-prefix                              show it\n"
            "  /prompt-prefix Answer in English, briefly.  set it (it may span several lines)\n"
            "  /prompt-prefix clear                        remove it\n\n"
            "Sent with every request of this project's agents, from the next message, and\n"
            "never written into the conversation. It takes tokens each time, so keep it short.",
)
async def cmd_prompt_prefix(state: REPLState, args: list[str]) -> str:
    text = " ".join(args)
    if not text.strip():
        current = state.project.user_prompt_prefix
        if current:
            T.console.print(current, markup=False, highlight=False)
        else:
            T.info(_("cli_prompt_prefix_empty"))
        return "continue"
    clear = text.strip().lower() == "clear"
    state.project.user_prompt_prefix = "" if clear else text
    state.store.save(state.project)
    state.invalidate_memgpt()
    T.success(_("cli_prompt_prefix_cleared" if clear else "cli_prompt_prefix_set"))
    return "continue"


# ── /memory ──────────────────────────────────────────────────────────────────

_MEMORY_USAGE = "[off | read | write | add <text> | edit <id> <text> | forget <id>]"


def _print_memory(state: REPLState, store) -> None:
    from .cli_commands import catalog_entry, main_agent_model
    from .user_memory import render_entry

    mode = state.project.user_memory_mode
    T.console.print(f"[dim]{_escape(_(f'cli_memory_mode_{mode}'))}[/dim]")
    entries = store.list()
    if not entries:
        T.info(_("cli_memory_empty"))
    for entry in entries:
        T.console.print(render_entry(entry), markup=False, highlight=False)
    if entries:
        usage = store.usage(entries)
        T.console.print(f"[dim]{_escape(_('cli_memory_usage', used=usage['used_chars'], max=usage['max_chars']))}[/dim]")
    if mode != "off":
        model = catalog_entry(main_agent_model(state.project) or "")
        if model and "memory" not in (model.get("prompt_features") or []):
            T.warning(_escape(_("cli_memory_feature_off", model=model["id"])))


@_registry.register(
    "/memory", usage=_MEMORY_USAGE, cli_only=True,
    description="What the agent remembers about you, and whether this project uses it",
    details="Examples:\n  /memory                          the entries, and what this project may do with them\n"
            "  /memory read                     this project's agent sees them\n"
            "  /memory write                    it also records new ones, asking you each time\n"
            "  /memory off                      this project neither sees nor changes them (the default)\n"
            "  /memory add I prefer short answers.\n"
            "  /memory edit 3 I prefer long answers.\n"
            "  /memory forget 3\n\n"
            "The entries are shared by every project that is on read or write. The chat's model\n"
            "needs the memory tools: /features +memory.",
)
async def cmd_memory(state: REPLState, args: list[str]) -> str:
    from .user_memory import AUTHOR_USER, USER_MEMORY_MODES, UserMemoryError, UserMemoryStore

    action, _sep, value = " ".join(args).strip().partition(" ")
    action, value = action.lower(), value.strip()
    store = UserMemoryStore(state.store.db_path)
    try:
        if not action:
            _print_memory(state, store)
            return "continue"
        if action in USER_MEMORY_MODES and not value:
            state.project.user_memory_mode = action
            state.store.save(state.project)
            state.invalidate_memgpt()
            _print_memory(state, store)
            return "continue"
        if action == "add" and value:
            entry = store.add(value, author=AUTHOR_USER, source_project=state.project.name)
            T.success(_("cli_memory_saved", id=entry["id"]))
        elif action == "edit" and len(value.split(maxsplit=1)) == 2:
            entry_id, text = value.split(maxsplit=1)
            entry = store.update(entry_id.lstrip("#"), text)
            T.success(_("cli_memory_saved", id=entry["id"]))
        elif action == "forget" and len(value.split()) == 1:
            entry = store.remove(value.lstrip("#"))
            T.success(_escape(_("cli_memory_forgotten", id=entry["id"], content=entry["content"])))
        else:
            T.error(_escape(f"/memory {_MEMORY_USAGE}"))
            return "continue"
    except UserMemoryError as exc:
        T.error(_escape(str(exc)))
        return "continue"
    state.invalidate_memgpt()
    return "continue"


# ── /web-search ──────────────────────────────────────────────────────────────

_WEB_USAGE = "[on | off | engines | model | mcp <url> [<tool>] | mcp-key]"
#: What the user types, for the provider ids the settings file stores.
_WEB_PROVIDERS = {"engines": "duckduckgo", "model": "llm_rag"}


async def _check_search_server(config: dict) -> None:
    from .web_search_config import test_mcp

    result = await test_mcp(config["mcp_url"], config["mcp_tool"], config["mcp_api_key"])
    if result["ok"]:
        T.success(_("cli_web_search_mcp_ok"))
    else:
        T.warning(_escape(result["error"]))


@_registry.register(
    # No `/web_search`: that is the name of the agent's tool.
    "/web-search", usage=_WEB_USAGE, cli_only=True,
    description="Turn the agent's web search on or off, and choose what answers it",
    details="Examples:\n  /web-search                             the current settings\n"
            "  /web-search off\n"
            "  /web-search engines                     search engines (the default); when they\n"
            "                                          fail, the chat's model answers instead\n"
            "  /web-search model                       always the chat's model, with sources\n"
            "                                          indexed on this machine\n"
            "  /web-search mcp http://localhost:8080/mcp web_search\n"
            "                                          a tool of an MCP server\n"
            "  /web-search mcp-key                     that server's key, typed without echo\n\n"
            "Applies to every project. The chat's model needs the web tools: /features +web.",
)
async def cmd_web_search(state: REPLState, args: list[str]) -> str:
    from . import web_search_config as web
    from .cli_catalog import _WizardCancelled, _prompt_line

    words = " ".join(args).split()
    action, rest = (words[0].lower(), words[1:]) if words else ("", [])
    config = web.load_config()
    if not action:
        _row("search", _on_off(config["enabled"]))
        names = {stored: typed for typed, stored in _WEB_PROVIDERS.items()}
        uses_server = config["provider"] == "mcp" and config["mcp_url"]
        _row("answers", f"mcp {config['mcp_url']} {config['mcp_tool']}" if uses_server
             else names.get(config["provider"], "engines"))
    elif action in ("on", "off") and not rest:
        web.save_config({**config, "enabled": action == "on"})
        T.success(_("cli_setting_set", setting="web-search", value=action))
    elif action in _WEB_PROVIDERS and not rest:
        web.save_config({**config, "provider": _WEB_PROVIDERS[action]})
        T.success(_("cli_setting_set", setting="web-search", value=action))
    elif action == "mcp" and 1 <= len(rest) <= 2 and rest[0].startswith(("http://", "https://")):
        # A key belongs to the server it was given for.
        key = config["mcp_api_key"] if rest[0] == config["mcp_url"] else ""
        config.update(provider="mcp", mcp_url=rest[0], mcp_api_key=key,
                      mcp_tool=rest[1] if len(rest) == 2 else "web_search")
        web.save_config(config)
        T.success(_escape(_("cli_setting_set", setting="web-search", value=f"mcp {rest[0]}")))
        await _check_search_server(config)
    elif action == "mcp-key" and not rest:
        if not config["mcp_url"]:
            T.error(_escape(_("cli_web_search_no_server")))
            return "continue"
        try:
            config["mcp_api_key"] = _prompt_line(_("cli_web_search_key", url=config["mcp_url"]), secret=True)
        except _WizardCancelled as exc:
            T.warning(str(exc))
            return "continue"
        web.save_config(config)
        await _check_search_server(config)
    else:
        T.error(_escape(f"/web-search {_WEB_USAGE}"))
    return "continue"
