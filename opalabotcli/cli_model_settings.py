"""Short commands for the settings of the model this chat runs on.

`/set-model-field <id> key=value` changes any catalog field, but it needs the
model id and the field's exact name. The settings changed most often get a
command each, in the shape of `/effort` and `/model` (and of the model and
effort commands of other agent CLIs): with no argument a menu opens with the
current value marked; with one, it is applied at once.

* ``/profile [concise | detailed]``: how much guidance the main agent gets.
* ``/num-ctx [<tokens> | auto]``: the context window (``32768``, ``32k``).
* ``/thinking [on | off]``: whether the model reasons (``supports_thinking``).
* ``/features [<group>,... | +<group> -<group> | none]``: the tool groups.
* ``/temperature [<value> | default]``.

They act on the catalog entry of this chat's main model, resolved as the chat
resolves it, so they change it for every chat and project that uses that
model; each says so. The values are validated by the catalog's own parser
(`cli_catalog.parse_pairs`), and the change applies from the next message.
"""

from __future__ import annotations

from rich.markup import escape as _escape

from . import terminal as T
# The module, not its names: cli_catalog imports cli_commands, which imports this
# module at its end, so with cli_catalog imported first its names do not exist yet.
from . import cli_catalog
from .cli_commands import REPLState, _registry
from .i18n import _

#: The windows the `/num-ctx` menu offers besides "auto".
NUM_CTX_CHOICES = (8192, 16384, 32768, 65536, 131072)


def chat_model_entry(state: REPLState) -> dict | None:
    """The catalog entry of the model this chat's main agent runs on, or None (reported)."""
    from .config import get_agent_model
    from .models_store import get_model, get_model_by_runtime_id, resolve_runtime_model_id

    if not state.project.current_chat_id:
        T.info(_("cli_no_chats"))
        return None
    # Resolved as `build_chat_orchestrator` (and /effort) resolve it.
    model = get_agent_model(
        "memgpt",
        get_agent_model("chat_agent", state.project.active_model or "", purpose="the chat agent"),
        purpose="the chat agent",
    )
    if not model:
        T.error(_("cli_model_settings_no_model"))
        return None
    entry = get_model(model) or get_model_by_runtime_id(resolve_runtime_model_id(model))
    if entry is None:
        T.error(_("cli_model_settings_not_in_catalog", model=model))
        return None
    return entry


def _value(field: str, raw: str):
    """*raw* as the catalog stores *field*; raises ArgumentError with the reason."""
    return cli_catalog._coerce(field, raw, cli_catalog._MODEL_FIELDS[field])


def apply_model_settings(state: REPLState, entry: dict, values: dict) -> dict | None:
    """Store *values* in *entry*; the updated entry, or None when the catalog refused (reported)."""
    from .models_store import add_or_update_model, get_model

    payload = {k: v for k, v in entry.items() if k not in cli_catalog._CONNECTION_OWNED}
    payload.update(values)
    payload["previous_id"] = entry["id"]
    try:
        add_or_update_model(payload)
    except ValueError as exc:
        T.error(str(exc))
        return None
    state.invalidate_memgpt()
    return get_model(entry["id"]) or payload


def _report(entry: dict, setting: str, value: str) -> None:
    T.success(_("cli_model_setting_set", setting=setting, value=value, model=entry["id"]))
    T.console.print(f"[dim]{_escape(_('cli_model_setting_scope', model=entry['id']))}[/dim]")


def _warn_if_window_is_small(entry: dict) -> None:
    """Say so when the window is below what the profile and features need."""
    from .config import auto_num_ctx
    from .prompt_profiles import min_context_tokens

    window = entry.get("num_ctx")
    if not window:
        window, _source = auto_num_ctx(entry.get("id"), allow_network=False)
    needed = min_context_tokens(entry.get("prompt_profile"), entry.get("prompt_features"))
    if window and needed and int(window) < needed:
        T.warning(_("cli_model_setting_window_small", window=window, needed=needed))


async def _pick(title: str, options: list[tuple], current: str) -> str | None:
    choice = await T.achoose(title, options, current=current)
    if choice is None:
        T.warning(_("cli_action_cancelled"))
    return choice


@_registry.register(
    "/profile", usage="[concise | detailed]", cli_only=True,
    description="Choose how much guidance this chat's model gets (prompt profile)",
    details="Examples:\n  /profile             pick from a menu (the current one is marked)\n"
            "  /profile concise     one line of guidance per tool group: a smaller prompt\n"
            "  /profile detailed    the full guidance: a larger prompt, for capable models\n\n"
            "Changes the model's catalog entry, so every chat that uses the model gets it,\n"
            "from the next message.",
)
async def cmd_profile(state: REPLState, args: list[str]) -> str:
    from .prompt_profiles import PROFILE_NAMES

    entry = chat_model_entry(state)
    if entry is None:
        return "continue"
    raw = " ".join(args).strip()
    if not raw:
        options = [(name, _(f"cli_profile_option_{name}")) for name in PROFILE_NAMES]
        raw = await _pick(_("cli_profile_pick", model=entry["id"]), options, str(entry.get("prompt_profile") or ""))
        if raw is None:
            return "continue"
    try:
        profile = _value("prompt_profile", raw)
    except cli_catalog.ArgumentError as exc:
        T.error(str(exc))
        return "continue"
    updated = apply_model_settings(state, entry, {"prompt_profile": profile})
    if updated:
        _report(updated, "prompt_profile", profile)
        _warn_if_window_is_small(updated)
    return "continue"


def _parse_num_ctx(raw: str) -> int | None:
    """``32768``, ``32k`` (x1024) or ``auto`` (None); raises ArgumentError."""
    low = raw.strip().lower().replace("_", "")
    if low in ("auto", "default"):
        return None
    if low.endswith("k") and low[:-1].isdigit():
        value = int(low[:-1]) * 1024
    else:
        value = _value("num_ctx", low)
    if value <= 0:
        raise cli_catalog.ArgumentError(f"'num_ctx' takes a positive number of tokens or auto, not '{raw}'.")
    return value


@_registry.register(
    "/num-ctx", "/num_ctx", usage="[<tokens> | auto]", cli_only=True,
    description="Set the context window of this chat's model",
    details="Examples:\n  /num-ctx             pick from a menu (the current value is marked)\n"
            "  /num-ctx 32768       a 32,768-token window\n"
            "  /num-ctx 64k         the same as 65536\n"
            "  /num-ctx auto        detect it (the provider's report, or the local default)\n\n"
            "A window below what the prompt profile and tool groups need is stored, with a\n"
            "warning. Changes the model's catalog entry, from the next message.",
)
async def cmd_num_ctx(state: REPLState, args: list[str]) -> str:
    entry = chat_model_entry(state)
    if entry is None:
        return "continue"
    raw = " ".join(args).strip()
    if not raw:
        options = [("auto", _("cli_num_ctx_option_auto"))] + [(str(n), f"{n:,}") for n in NUM_CTX_CHOICES]
        current = str(entry.get("num_ctx") or "auto")
        T.info(_("cli_num_ctx_current", value=cli_catalog._describe_num_ctx(entry)))
        raw = await _pick(_("cli_num_ctx_pick", model=entry["id"]), options, current)
        if raw is None:
            return "continue"
    try:
        value = _parse_num_ctx(raw)
    except cli_catalog.ArgumentError as exc:
        T.error(str(exc))
        return "continue"
    updated = apply_model_settings(state, entry, {"num_ctx": value})
    if updated:
        _report(updated, "num_ctx", cli_catalog._describe_num_ctx(updated))
        _warn_if_window_is_small(updated)
    return "continue"


@_registry.register(
    "/thinking", usage="[on | off]", cli_only=True,
    description="Turn reasoning on or off for this chat's model",
    details="Examples:\n  /thinking            pick from a menu (the current value is marked)\n"
            "  /thinking on         the model reasons before answering (supports_thinking)\n"
            "  /thinking off        it answers directly\n\n"
            "How hard it reasons is /effort. Changes the model's catalog entry.",
)
async def cmd_thinking(state: REPLState, args: list[str]) -> str:
    entry = chat_model_entry(state)
    if entry is None:
        return "continue"
    raw = " ".join(args).strip()
    if not raw:
        options = [("on", _("cli_thinking_option_on")), ("off", _("cli_thinking_option_off"))]
        raw = await _pick(_("cli_thinking_pick", model=entry["id"]), options,
                          "on" if entry.get("supports_thinking") else "off")
        if raw is None:
            return "continue"
    try:
        value = _value("supports_thinking", raw)
    except cli_catalog.ArgumentError as exc:
        T.error(str(exc))
        return "continue"
    updated = apply_model_settings(state, entry, {"supports_thinking": value})
    if updated:
        _report(updated, "supports_thinking", "on" if value else "off")
    return "continue"


def _features_after(current: list[str], raw: str) -> list[str]:
    """The groups after *raw*: a full list (``web,read``, ``none``) or ``+group -group`` edits."""
    from .prompt_profiles import FEATURE_IDS

    parts = raw.replace(",", " ").split()
    if parts and all(part[0] in "+-" for part in parts):
        selected = set(current)
        for part in parts:
            group = part[1:].lower()
            if group not in FEATURE_IDS:
                raise cli_catalog.ArgumentError(f"Unknown tool group '{group}'. Groups: {', '.join(FEATURE_IDS)}.")
            (selected.add if part[0] == "+" else selected.discard)(group)
        return [fid for fid in FEATURE_IDS if fid in selected]
    if any(part[0] in "+-" for part in parts):
        raise cli_catalog.ArgumentError("Give either the whole list (web,read) or +group/-group changes, not both.")
    return _value("prompt_features", ",".join(parts))


@_registry.register(
    "/features", usage="[<group>,... | +<group> -<group> | none]", cli_only=True,
    description="Show or change the tool groups this chat's model holds",
    details="Examples:\n  /features                    each group, on or off\n"
            "  /features +read +write       add groups, keep the others\n"
            "  /features -web               remove one\n"
            "  /features web,commands,ask   exactly these\n"
            "  /features none               a plain chat, no tools\n\n"
            "Each group adds its tools and their guidance to every request. Changes the\n"
            "model's catalog entry, from the next message.",
)
async def cmd_features(state: REPLState, args: list[str]) -> str:
    from .prompt_profiles import FEATURE_OFFERS, PROMPT_FEATURES

    entry = chat_model_entry(state)
    if entry is None:
        return "continue"
    current = list(entry.get("prompt_features") or [])
    raw = " ".join(args).strip()
    if not raw:
        T.console.print(f"\n[bold]{_escape(_('cli_features_header', model=entry['id']))}[/bold]")
        for feature in PROMPT_FEATURES:
            mark = "[green]●[/green]" if feature.id in current else "[dim]○[/dim]"
            T.console.print(f"  {mark} {feature.id:<16} [dim]{_escape(FEATURE_OFFERS[feature.id])}[/dim]")
        T.console.print(f"[dim]{_escape(_('cli_features_hint'))}[/dim]")
        return "continue"
    try:
        features = _features_after(current, raw)
    except cli_catalog.ArgumentError as exc:
        T.error(str(exc))
        return "continue"
    updated = apply_model_settings(state, entry, {"prompt_features": features})
    if updated:
        _report(updated, "prompt_features", ",".join(features) or "none")
        _warn_if_window_is_small(updated)
    return "continue"


@_registry.register(
    "/temperature", usage="[<value> | default]", cli_only=True,
    description="Set the sampling temperature of this chat's model",
    details="Examples:\n  /temperature         show the current value\n"
            "  /temperature 0.2     steadier answers\n"
            "  /temperature default the provider's own default\n\n"
            "Between 0 and 2. Changes the model's catalog entry, from the next message.",
)
async def cmd_temperature(state: REPLState, args: list[str]) -> str:
    entry = chat_model_entry(state)
    if entry is None:
        return "continue"
    raw = " ".join(args).strip()
    if not raw:
        current = entry.get("temperature")
        T.info(_("cli_temperature_current", model=entry["id"],
                 value=current if current not in (None, "") else _("cli_temperature_default")))
        return "continue"
    if raw.lower() == "default":
        value = None
    else:
        try:
            value = _value("temperature", raw)
        except cli_catalog.ArgumentError as exc:
            T.error(str(exc))
            return "continue"
    updated = apply_model_settings(state, entry, {"temperature": value})
    if updated:
        _report(updated, "temperature", str(value) if value is not None else _("cli_temperature_default"))
    return "continue"
