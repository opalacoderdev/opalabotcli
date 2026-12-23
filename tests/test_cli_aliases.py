"""Claude Code's command names, and command aliases (PROJECT_DESIGN 2.20.5).

`/clear` starts a new chat (the old erase-everything is `/clear_project_data`),
`/resume` reopens a chat, `/rename` renames the chat, `/model` and `/effort` pick
from a menu. Aliases add names -- Claude Code's built in, the user's own with
`/alias` -- and can never take a command's name or change what it does.
"""

import asyncio
import json
import os

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

import opalabotcli.terminal as T
from opalabotcli import agent_stdin, cli, cli_commands, cli_input, models_store, quickstart
from opalabotcli.cli_commands import CLAUDE_CODE_ALIASES, CommandAlias, REPLState, _registry
from opalabotcli.project import ProjectStore


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("OPALABOTCLI_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(cli_commands, "_user_aliases_stamp", None)
    yield tmp_path / "home"
    # Forget the user aliases this test defined.
    for alias in list(_registry.list_aliases()):
        if alias.source == "user":
            _registry.remove_alias(alias.name)
    cli_commands._user_aliases_stamp = None


@pytest.fixture
def state(tmp_path, home):
    store = ProjectStore(db_path=str(tmp_path / "s.db"))
    project = store.create(name="p", mode="auto", model="", project_name="P", project_path=str(tmp_path))
    store.create_chat("p", "c1", "First")
    store.append_message(store.load("p", chat_id="c1"), "user", "hello")
    return REPLState(store.load("p", chat_id="c1"), store, renderer=object())


@pytest.fixture
def menu(monkeypatch):
    """Answers T.achoose with the next scripted value; records what was offered."""
    offered = []
    answers = []

    async def hook(title, options, current):
        offered.append((title, options, current))
        return answers.pop(0)

    monkeypatch.setattr(T, "_async_choose_hook", hook)
    return offered, answers


def run(state, line):
    cmd, *rest = cli_commands.expand_command_line(line).split(maxsplit=1)
    return asyncio.run(_registry.dispatch(state, cmd, rest))


# ── the Claude Code names ────────────────────────────────────────────────────


def test_clear_opens_a_new_chat_and_keeps_the_old_one(state):
    run(state, "/clear")
    assert state.project.current_chat_id != "c1"
    assert state.switched_chat_id == state.project.current_chat_id
    assert state.project.history == []
    ids = {c["id"] for c in state.store.load("p").chats}
    assert {"c1", state.project.current_chat_id} <= ids
    assert state.store.load("p", chat_id="c1").history[0]["content"] == "hello"


def test_clear_project_data_is_the_old_clear_and_asks_first(state, monkeypatch):
    async def no(prompt, default=True):
        return False

    monkeypatch.setattr(T, "_async_confirm_hook", no)
    run(state, "/clear_project_data")
    assert state.store.load("p", chat_id="c1").history

    async def yes(prompt, default=True):
        return True

    monkeypatch.setattr(T, "_async_confirm_hook", yes)
    run(state, "/clear_project_data")
    assert not state.store.load("p").chats


def test_rename_names_the_chat_and_project_rename_the_project(state):
    run(state, '/rename "Chapter 3"')
    assert [c["name"] for c in state.project.chats if c["id"] == "c1"] == ["Chapter 3"]
    assert state.project.name == "p"

    run(state, "/project rename thesis")
    assert state.project.name == "thesis"
    assert state.store.load("thesis") is not None


def test_resume_reopens_a_chat_by_name_or_from_the_menu(state, menu):
    offered, answers = menu
    state.store.create_chat("p", "c2", "Second")
    state.project = state.store.load("p", chat_id="c1")

    run(state, "/resume sec")
    assert state.project.current_chat_id == "c2"

    answers.append("c1")
    run(state, "/resume")
    assert state.project.current_chat_id == "c1"
    title, options, current = offered[-1]
    assert current == "c2" and {value for value, _label in options} == {"c1", "c2"}

    answers.append(None)  # Esc
    run(state, "/resume")
    assert state.project.current_chat_id == "c1"


def test_continue_is_the_interrupted_turn_command(state):
    assert run(state, "/continue") == "continue"  # nothing interrupted


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models.json")
    models_store._invalidate_models_cache()
    first = quickstart.register_local_ollama_model("tiny:1b")["id"]
    second = quickstart.register_local_ollama_model("other:2b")["id"]
    yield first, second
    models_store._invalidate_models_cache()


def test_model_picks_this_chats_model_from_the_catalog(state, catalog, menu):
    first, second = catalog
    offered, answers = menu

    answers.append(second)
    run(state, "/model")
    _title, options, _current = offered[-1]
    assert options[0][0] == "" and {first, second} <= {o[0] for o in options}
    assert state.project.chat_model == second
    assert state.store.load("p", chat_id="c1").chat_model == second

    run(state, f"/model {first}")
    assert state.project.chat_model == first

    run(state, "/model default")
    assert state.project.chat_model == ""

    run(state, "/model nowhere/none")
    assert state.project.chat_model == ""


def test_effort_without_an_argument_opens_a_menu(state, menu):
    offered, answers = menu
    answers.append("high")
    run(state, "/effort")
    assert state.store.get_chat_reasoning_effort("p", "c1") == "high"
    _title, options, current = offered[-1]
    assert current in {value for value, _label in options}

    answers.append(None)
    run(state, "/effort")
    assert state.store.get_chat_reasoning_effort("p", "c1") == "high"


# ── aliases ──────────────────────────────────────────────────────────────────


def test_claude_codes_names_never_shadow_a_command():
    for name, target, _description in CLAUDE_CODE_ALIASES:
        assert name not in _registry, name
        assert target.split()[0] in _registry, target
    assert _registry.expand("/new") == "/clear"
    assert _registry.expand("/plan") == "/mode plan"
    assert _registry.expand("/login openrouter") == "/providers login openrouter"


def test_plan_switches_to_plan_mode(state):
    run(state, "/plan")
    assert state.project.mode == "plan"


def test_an_alias_cannot_take_a_commands_or_an_aliases_name(home):
    with pytest.raises(ValueError):
        _registry.define_alias(CommandAlias("/clear", "/help"))
    with pytest.raises(ValueError):
        _registry.define_alias(CommandAlias("/new", "/help"))


def test_a_command_wins_over_a_stale_alias_of_the_same_name(home):
    _registry._aliases["/help"] = CommandAlias("/help", "/clear", source="user")
    try:
        assert _registry.expand("/help") == "/help"
    finally:
        del _registry._aliases["/help"]


def test_user_aliases_are_saved_expanded_and_removed(state, home):
    run(state, "/alias /s /mode plan")
    run(state, "/alias /cm /commit {args} --quiet")
    saved = json.loads((home / "command_aliases.json").read_text(encoding="utf-8"))
    assert {"name": "/s", "target": "/mode plan"} in saved["aliases"]

    assert cli_commands.expand_command_line("/s") == "/mode plan"
    assert cli_commands.expand_command_line("/cm fix typo") == "/commit fix typo --quiet"

    # Another process (the desktop) sees it from the file.
    _registry.remove_alias("/s")
    cli_commands._user_aliases_stamp = None
    assert cli_commands.expand_command_line("/s") == "/mode plan"

    run(state, "/alias remove /s")
    assert cli_commands.expand_command_line("/s") == "/s"
    run(state, "/alias remove /new")  # built in: refused
    assert _registry.alias("/new") is not None


def test_an_alias_must_stand_for_a_command_and_must_not_loop(state, home):
    run(state, "/alias /x hello there")  # becomes "/hello there": no such command
    assert _registry.alias("/x") is None
    run(state, "/alias /a /new")
    assert _registry.expand("/a") == "/clear"
    _registry._aliases["/b"] = CommandAlias("/b", "/c", source="user")
    _registry._aliases["/c"] = CommandAlias("/c", "/b", source="user")
    with pytest.raises(ValueError):
        _registry.expand("/b")


def test_a_saved_alias_that_a_command_took_over_is_reported(home, monkeypatch):
    os.makedirs(home, exist_ok=True)
    (home / "command_aliases.json").write_text(
        json.dumps({"aliases": [{"name": "/help", "target": "/clear"}, {"name": "/ok", "target": "/help"}]}),
        encoding="utf-8",
    )
    warnings = []
    monkeypatch.setattr(T, "warning", warnings.append)
    cli_commands.load_user_aliases()
    assert _registry.alias("/ok") is not None
    assert _registry.alias("/help") is None
    assert any("/help" in w for w in warnings)


def test_the_cli_dispatches_an_alias(state):
    asyncio.run(cli._dispatch_line(state, "/plan", None, None))
    assert state.project.mode == "plan"


def test_the_desktops_command_list_offers_aliases_it_can_run(home):
    names = {c["name"]: c for c in agent_stdin.list_slash_commands()}
    assert names["/new"]["kind"] == "alias"
    assert "/mcp" not in names  # /connectors is terminal-only


def test_help_lists_the_aliases(state, capsys):
    run(state, "/help")
    run(state, "/help /plan")
    out = capsys.readouterr().out
    assert "/reset" in out and "/mode plan" in out


# ── the menu ─────────────────────────────────────────────────────────────────


def choose(keys, options, current=None):
    async def scenario():
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
            pipe.send_text(keys)
            return await asyncio.wait_for(cli_input.choose("Pick", options, current), 5)

    return asyncio.run(scenario())


def test_the_menu_moves_with_the_arrows_and_starts_on_the_current_option():
    options = [("a", "A"), ("b", "B", "hint"), ("c", "C")]
    assert choose("\r", options) == "a"
    assert choose("\x1b[B\r", options) == "b"
    assert choose("\x1b[B\r", options, current="b") == "c"
    assert choose("\x1b[A\r", options) == "c"  # wraps
    assert choose("3", options) == "c"
    assert choose("\x1b", options) is None


def test_without_a_menu_the_options_are_numbered(monkeypatch):
    monkeypatch.setattr(T, "_async_choose_hook", None)
    answers = iter(["9", "2"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    assert asyncio.run(T.achoose("Pick", [("a", "A"), ("b", "B")])) == "b"
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert asyncio.run(T.achoose("Pick", [("a", "A")])) is None


# ── the desktop's door ───────────────────────────────────────────────────────


@pytest.fixture
def gui_command(monkeypatch, home):
    """A throwaway command the desktop may run, recording its arguments."""
    seen = []

    async def handler(state, args):
        seen.append(args)
        state.switched_chat_id = "chat-2"

    monkeypatch.setitem(_registry._cmds, "/probe", (handler, "", "probe", False, ""))
    monkeypatch.setattr(agent_stdin, "current_project", None, raising=False)
    monkeypatch.setattr(agent_stdin, "current_store", None, raising=False)
    return seen


def test_the_desktop_runs_an_alias_and_follows_a_chat_switch(gui_command, home):
    os.makedirs(home, exist_ok=True)
    (home / "command_aliases.json").write_text(
        json.dumps({"aliases": [{"name": "/pr", "target": "/probe {args} end"}]}), encoding="utf-8",
    )
    result = asyncio.run(agent_stdin.handle_slash_command({"prompt": "/pr start"}))
    assert result["status"] == "done"
    assert gui_command == [["start", "end"]]
    assert result["switch_chat"] == "chat-2"


def test_the_desktop_refuses_an_alias_of_a_terminal_only_command(home):
    result = asyncio.run(agent_stdin.handle_slash_command({"prompt": "/mcp"}))
    assert result["status"] == "error"
    assert "command-line interface" in result["messages"][0]


# ── tokens spent per chat (2.20.6) ───────────────────────────────────────────


def test_the_spend_of_a_chat_adds_up_per_agent_and_from_threads(state):
    import threading

    store = state.store
    store.add_chat_token_spend("p", "c1", "chat_orchestrator", {"prompt_tokens": 100, "completion_tokens": 20})
    workers = [
        threading.Thread(target=store.add_chat_token_spend,
                         args=("p", "c1", "worker", {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}))
        for _ in range(20)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    store.add_chat_token_spend("p", "c1", "worker", {})  # no usage reported: not a request

    spend = store.get_chat_token_spend("p", "c1")
    assert (spend["prompt_tokens"], spend["completion_tokens"], spend["total_tokens"], spend["requests"]) == (300, 120, 420, 21)
    assert spend["by_agent"]["worker"]["requests"] == 20
    assert store.get_chat_token_spend("p", "missing") == {}


def test_usage_prints_the_spend_and_a_new_chat_starts_from_zero(state, capsys):
    state.store.add_chat_token_spend("p", "c1", "chat_orchestrator", {"prompt_tokens": 1234, "completion_tokens": 56})
    state.store.add_chat_token_spend("p", "c1", "worker", {"prompt_tokens": 10, "completion_tokens": 1})
    run(state, "/usage")
    out = capsys.readouterr().out
    assert "1,301" in out and "chat_orchestrator" in out and "worker" in out

    run(state, "/clear")
    run(state, "/usage")
    assert "No tokens spent" in capsys.readouterr().out


def test_format_tokens_is_short():
    assert [cli_commands.format_tokens(n) for n in (999, 12345, 2_500_000)] == ["999", "12.3k", "2.5M"]


def test_the_status_line_shows_the_chats_spend(state, monkeypatch):
    from opalabotcli.cli_render import TerminalEventRenderer

    state.renderer = TerminalEventRenderer()
    state.store.add_chat_token_spend("p", "c1", "chat_orchestrator", {"prompt_tokens": 12000, "completion_tokens": 345})
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        repl = cli.InteractiveRepl(state, type("A", (), {"db": ""})())
        monkeypatch.setattr(repl, "_active_model", lambda: "m")
        text = "".join(part for _style, part in repl.toolbar())
    assert "12.3k" in text

