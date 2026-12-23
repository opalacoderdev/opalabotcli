"""The session config options of ``opalabotcli acp`` (contract §3.5).

An ACP client shows these as selectors and changes one with
``session/set_config_option``. Each is a setting the REPL already has, stored
where the REPL stores it:

=================  ==============================  =======================
option             what it changes                 REPL command
=================  ==============================  =======================
``model``          this chat's main model          ``/model``
``worker_model``   this chat's helpers' model      (none, per chat)
``prompt_profile`` the main model's catalog entry  ``/profile``
``effort``         this chat's reasoning effort    ``/effort``
``mode``           the project's permission mode   ``/mode``
=================  ==============================  =======================

``default`` clears a per-chat choice. An option that cannot apply is not
published: ``prompt_profile`` needs the model to be in the catalog, and
``effort`` a model that reasons.
"""

from __future__ import annotations

from acp import schema

from .i18n import _

DEFAULT = "default"
MODES = ("auto", "edit", "plan")


class OptionError(ValueError):
    """The option or the value is not one this session offers."""


def _choice(value: str, name: str, description: str = "") -> schema.SessionConfigSelectOption:
    return schema.SessionConfigSelectOption(value=value, name=name, description=description or None)


def _select(option_id: str, category: str, current: str, choices: list) -> schema.SessionConfigOptionSelect:
    if current not in {choice.value for choice in choices}:
        # A stored value that is no longer offered (a model removed from the
        # catalog, a level the new model lacks) is shown as what it is.
        choices = [*choices, _choice(current, current, _("acp_option_unavailable"))]
    return schema.SessionConfigOptionSelect(
        type="select", id=option_id, category=category, current_value=current, options=choices,
        name=_(f"acp_option_{option_id}"), description=_(f"acp_option_{option_id}_hint"),
    )


def build_options(project) -> list:
    """The options of the chat *project* has open, with their current values."""
    from .cli_commands import _model_label, catalog_entry, chat_effort_levels, main_agent_model
    from .config import collect_model_notices
    from .models_store import get_default_model_id, load_models
    from .prompt_profiles import PROFILE_NAMES

    models = [_choice(*_model_pair(_model_label(model))) for model in load_models() if model.get("id")]
    fallback = str(project.model or "").strip() or get_default_model_id() or "—"
    worker_fallback = str(project.worker_model or "").strip()
    # The notices of a file-configured model belong to turns, not to a listing.
    with collect_model_notices():
        entry = catalog_entry(main_agent_model(project))
        levels, reasons = chat_effort_levels(project)

    options = [
        _select("model", "model", project.chat_model or DEFAULT,
                [_choice(DEFAULT, _("cli_model_follow_project", model=fallback)), *models]),
        _select("worker_model", "model_config", project.chat_worker_model or DEFAULT,
                [_choice(DEFAULT, _("cli_model_follow_project", model=worker_fallback) if worker_fallback
                         else _("acp_worker_follows_main")), *models]),
    ]
    if entry is not None and entry.get("prompt_profile"):
        options.append(_select(
            "prompt_profile", "model_config", entry["prompt_profile"],
            [_choice(name, name, _(f"cli_profile_option_{name}")) for name in PROFILE_NAMES],
        ))
    # Every new chat starts with a stored effort, so its presence says nothing.
    if reasons:
        options.append(_select(
            "effort", "thought_level", project.chat_reasoning_effort or DEFAULT,
            [_choice(DEFAULT, _("cli_effort_follow_catalog")), *(_choice(level, level) for level in levels)],
        ))
    options.append(_select(
        "mode", "mode", project.mode, [_choice(mode, mode, _(f"acp_mode_{mode}")) for mode in MODES],
    ))
    return options


def _model_pair(label: tuple[str, str]) -> tuple[str, str, str]:
    model_id, hint = label
    return model_id, model_id, hint


def set_option(store, project, option_id: str, value) -> None:
    """Store *value* for *option_id*; raises `OptionError` with the reason.

    It takes effect on the next turn: a running one keeps what it started with.
    """
    option = next((option for option in build_options(project) if option.id == option_id), None)
    if option is None:
        raise OptionError(f"This session has no config option '{option_id}'.")
    offered = [choice.value for choice in option.options]
    if value not in offered:
        raise OptionError(f"'{value}' is not a value of '{option_id}'. Values: {', '.join(offered)}.")
    if value == option.current_value:
        return
    chat_id = project.current_chat_id
    stored = "" if value == DEFAULT else value
    if option_id == "model":
        store.set_chat_model(project.name, chat_id, "model", stored)
    elif option_id == "worker_model":
        store.set_chat_model(project.name, chat_id, "worker_model", stored)
    elif option_id == "effort":
        store.set_chat_reasoning_effort(project.name, chat_id, stored)
    elif option_id == "prompt_profile":
        from .cli_commands import catalog_entry, main_agent_model
        from .cli_model_settings import store_model_settings

        store_model_settings(catalog_entry(main_agent_model(project)), {"prompt_profile": value})
    elif option_id == "mode":
        previous = project.mode
        project.mode = value
        store.save(project)
        store.record_mode_change(project, previous, "the ACP client")
