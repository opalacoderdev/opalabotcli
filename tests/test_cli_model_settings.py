"""Short commands for this chat's model: /profile, /num-ctx, /thinking, /features, /temperature.

Each acts on the catalog entry of the model the chat runs on, validates like
/set-model-field, says the change reaches every chat on that model, and, with
no argument, opens a menu with the current value marked (as /effort does).
"""

import asyncio

import pytest

import opalabotcli.terminal as T
from opalabotcli import models_store
from opalabotcli.cli_commands import REPLState, _registry
from opalabotcli.project import ProjectStore

MODEL = "ollama/small"


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models.json")
    models_store._invalidate_models_cache()
    models_store.add_or_update_connection({"id": "c", "label": "Local", "provider": "ollama",
                                           "api_key": "", "api_base": ""})
    models_store.add_or_update_model({"id": MODEL, "connection_id": "c", "name": "small",
                                      "prompt_profile": "concise", "prompt_features": ["web", "commands", "ask"],
                                      "num_ctx": 32768})
    store = ProjectStore(db_path=str(tmp_path / "p.db"))
    store.create(name="p", mode="auto", model=MODEL, project_name="P", project_path=str(tmp_path))
    store.create_chat("p", "c1", "Chat")
    said = []
    for level in ("info", "success", "warning", "error"):
        monkeypatch.setattr(T, level, lambda msg, level=level: said.append((level, str(msg))))
    menus = []

    async def fake_achoose(title, options, current=None):
        menus.append((title, [o[0] for o in options], current))
        return menus_answers.pop(0) if menus_answers else None

    menus_answers: list = []
    monkeypatch.setattr(T, "achoose", fake_achoose)
    state = REPLState(store.load("p", chat_id="c1"), store, renderer=object())
    yield state, said, menus, menus_answers
    models_store._invalidate_models_cache()
    import opalabotcli.tools as tools
    tools._PROJECT_SESSION = None


def run(state, command, *args):
    return asyncio.run(_registry.dispatch(state, command, list(args)))


def entry():
    models_store._invalidate_models_cache()
    return models_store.get_model(MODEL)


def levels(said):
    return [level for level, _msg in said]


def test_profile_switches_and_says_it_reaches_every_chat_on_the_model(cli):
    state, said, _menus, _answers = cli
    state.memgpt = "built under the old profile"
    assert run(state, "/profile", "detailed") == "continue"
    assert entry()["prompt_profile"] == "detailed"
    assert state._memgpt is None
    assert said[0][0] == "success" and MODEL in said[0][1]
    # The other fields are kept.
    assert entry()["num_ctx"] == 32768 and entry()["prompt_features"] == ["web", "commands", "ask"]


def test_profile_without_an_argument_opens_a_menu_on_the_current_value(cli):
    state, _said, menus, answers = cli
    answers.append("detailed")
    run(state, "/profile")
    title, options, current = menus[0]
    assert options == ["detailed", "concise"] or set(options) == {"detailed", "concise"}
    assert current == "concise"
    assert entry()["prompt_profile"] == "detailed"


def test_a_cancelled_menu_changes_nothing(cli):
    state, said, _menus, _answers = cli
    run(state, "/profile")
    assert entry()["prompt_profile"] == "concise"
    assert levels(said) == ["warning"]


def test_an_unknown_profile_is_refused(cli):
    state, said, _menus, _answers = cli
    run(state, "/profile", "huge")
    assert entry()["prompt_profile"] == "concise"
    assert levels(said) == ["error"] and "concise" in said[0][1]


@pytest.mark.parametrize("raw, stored", [("65536", 65536), ("64k", 65536), ("auto", None)])
def test_num_ctx_takes_tokens_k_or_auto(cli, raw, stored):
    state, said, _menus, _answers = cli
    run(state, "/num-ctx", raw)
    assert entry()["num_ctx"] == stored
    assert "success" in levels(said)


@pytest.mark.parametrize("raw", ["0", "-5", "lots"])
def test_num_ctx_refuses_what_is_not_a_window(cli, raw):
    state, said, _menus, _answers = cli
    run(state, "/num-ctx", raw)
    assert entry()["num_ctx"] == 32768
    assert levels(said) == ["error"]


def test_a_window_below_what_the_prompt_needs_is_stored_with_a_warning(cli):
    state, said, _menus, _answers = cli
    run(state, "/num-ctx", "4096")
    assert entry()["num_ctx"] == 4096
    assert levels(said)[-1] == "warning" and "/num-ctx" in said[-1][1]


def test_the_underscore_spelling_works_too(cli):
    state, _said, _menus, _answers = cli
    run(state, "/num_ctx", "16k")
    assert entry()["num_ctx"] == 16384


def test_thinking_on_and_off(cli):
    state, _said, menus, answers = cli
    run(state, "/thinking", "on")
    assert entry()["supports_thinking"] is True
    answers.append("off")
    run(state, "/thinking")
    assert menus[-1][2] == "on"
    assert entry()["supports_thinking"] is False


def test_features_edits_and_whole_lists(cli):
    state, said, _menus, _answers = cli
    run(state, "/features", "+read", "+catalog", "-web")
    assert entry()["prompt_features"] == ["read", "commands", "catalog", "ask"]
    run(state, "/features", "web,ask")
    assert entry()["prompt_features"] == ["web", "ask"]
    run(state, "/features", "none")
    assert entry()["prompt_features"] == []
    said.clear()
    run(state, "/features", "+nope")
    assert levels(said) == ["error"] and entry()["prompt_features"] == []
    run(state, "/features", "web", "+read")
    assert levels(said) == ["error", "error"]


def test_features_without_an_argument_lists_the_groups(cli, monkeypatch):
    state, _said, _menus, _answers = cli
    printed = []
    monkeypatch.setattr(T.console, "print", lambda *a, **k: printed.append(" ".join(map(str, a))))
    run(state, "/features")
    text = "\n".join(printed)
    assert "catalog" in text and "commands" in text
    assert entry()["prompt_features"] == ["web", "commands", "ask"]


def test_temperature_and_its_default(cli):
    state, said, _menus, _answers = cli
    run(state, "/temperature", "0,3")
    assert entry()["temperature"] == pytest.approx(0.3)
    run(state, "/temperature", "default")
    assert entry().get("temperature") in (None, "")
    said.clear()
    run(state, "/temperature", "5")
    assert levels(said) == ["error"]


def test_a_model_outside_the_catalog_is_said(cli):
    state, said, _menus, _answers = cli
    models_store.delete_model(MODEL)
    run(state, "/profile", "detailed")
    assert levels(said) == ["error"] and MODEL in said[0][1] and "/add-model" in said[0][1]


def test_the_commands_are_listed_with_the_model_commands():
    from opalabotcli.cli_commands import COMMAND_GROUPS

    for name in ("/profile", "/num-ctx", "/thinking", "/features", "/temperature"):
        assert name in COMMAND_GROUPS["help_group_models"]
