"""Where teams and the agent panel meet the rest of OpalaBot (PROJECT_DESIGN 2.35).

The main agent's tool lists, the tool schema a provider receives, the terminal
renderer, the terminal's Ctrl+C and `/set-team-model`.
"""
import asyncio
import io
from typing import List

import pytest
from pydantic import BaseModel

import opalabotcli.agent_stdin as agent_stdin
import opalabotcli.memgpt_runtime as runtime
from agenticblocks.core.function_block import as_tool
from agenticblocks.tools.a2a_bridge import block_to_tool_schema, inline_schema_refs
from opalabotcli import cli_render, teams
from opalabotcli.cli_commands import REPLState, _registry
from opalabotcli.project import ProjectData, ProjectStore


class _Item(BaseModel):
    name: str


def test_nested_models_reach_the_provider_without_references():
    @as_tool(name="t", description="d")
    def tool(items: List[_Item], one: _Item) -> str:
        return ""

    params = block_to_tool_schema(tool)["function"]["parameters"]

    assert "$defs" not in str(params) and "$ref" not in str(params)
    assert params["properties"]["items"]["items"]["properties"]["name"]["type"] == "string"
    assert params["properties"]["one"]["required"] == ["name"]


def test_a_schema_without_definitions_is_unchanged_and_recursion_is_refused():
    plain = {"type": "object", "properties": {"a": {"type": "string"}}}
    assert inline_schema_refs(plain) is plain
    recursive = {"$defs": {"N": {"properties": {"next": {"$ref": "#/$defs/N"}}}}, "$ref": "#/$defs/N"}
    with pytest.raises(ValueError, match="recursive"):
        inline_schema_refs(recursive)


@pytest.fixture
def project(tmp_path, monkeypatch):
    from opalabotcli import models_store

    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models_store.json")
    monkeypatch.setattr(agent_stdin, "print_event", lambda *_a, **_k: None)
    path = tmp_path / "proj"
    path.mkdir()
    return ProjectData(name="t", project_name="t", project_path=str(path),
                       model="ollama/main-model", worker_model="ollama/small-model", mode="auto")


def test_start_team_is_offered_in_every_mode_and_refuses_to_run_while_planning(project):
    """A model that could not see the tool in plan mode simulated the team instead."""
    memgpt = runtime.build_chat_orchestrator(project)
    assert "start_team" in {t.name for t in memgpt.tools}
    project.mode = "plan"
    assert "start_team" in {t.name for t in memgpt.tools_provider()}
    report = asyncio.run(teams.run_team(project, title="x", goal="g", consensus="c",
                                        coordinator={"id": "c", "role": "C"},
                                        members=[{"id": "a", "role": "A"}]))
    assert report.startswith("[BLOCKED]") and "create_plan" in report


def test_the_main_agent_is_told_to_create_teams_never_to_simulate_them(project):
    prompt = runtime.chat_orchestrator_system_prompt(project, None)
    assert teams.TEAMS_PROMPT_BLOCK in prompt
    assert "Never simulate a team" in prompt and "run_agent" in teams.TEAMS_PROMPT_BLOCK


class _Buffer(io.StringIO):
    def isatty(self):
        return False


def _render(events):
    from rich.console import Console

    import opalabotcli.terminal as T

    renderer = cli_render.TerminalEventRenderer()
    console = Console(file=_Buffer(), width=400, no_color=True, highlight=False)
    original, T.console = T.console, console
    try:
        renderer.begin_turn()
        for event in events:
            renderer(event)
    finally:
        T.console = original
    return console.file.getvalue()


def _state(agent_id, kind, status, **extra):
    return {"event": "agent_activity", "op": "upsert",
            "agent_state": {"id": agent_id, "kind": kind, "status": status, "label": extra.pop("label", agent_id),
                            "model": "m", "tool_calls": extra.pop("tool_calls", 0), "tool_errors": 0, **extra}}


def test_the_terminal_prints_agent_transitions_and_the_team(monkeypatch):
    from opalabotcli import i18n

    monkeypatch.setattr(i18n, "_LANG", "en")
    out = _render([
        _state("main", "main", "starting"),
        _state("helper:1", "helper", "starting", label="web-[search]"),
        _state("helper:1", "helper", "running_tool", label="web-[search]"),
        _state("helper:1", "helper", "done", tool_calls=3, label="web-[search]"),
        {"event": "team_started", "team_id": "x", "title": "Brainstorm", "model": "m",
         "agents": [{"id": "c"}, {"id": "a"}]},
        {"event": "team_round", "team_id": "x", "round": 1, "max_rounds": 4, "members": ["a"]},
        {"event": "team_post", "team_id": "x", "post": {"id": 2, "author": "a", "kind": "contribution", "content": "An idea."}},
        {"event": "team_finished", "team_id": "x", "title": "Brainstorm", "outcome": "ended_early"},
    ])

    assert "main" not in out.split("helper")[0]  # the main agent has no start line
    assert "helper web-[search] started (m)" in out  # model-written label shown literally
    assert out.count("web-[search]") == 2 and "done — 3 tool calls" in out
    assert "Team 'Brainstorm' started: 2 agents on m." in out
    assert "round 1/4: a" in out and "#2 a An idea." in out
    assert "Team 'Brainstorm' ended (ended_early)." in out


def test_the_first_ctrl_c_ends_a_running_team_and_the_second_interrupts(monkeypatch):
    """`cli.run_turn`'s handler: a team to end takes the first Ctrl+C."""
    calls = []
    monkeypatch.setattr(teams, "has_team_to_end", lambda: not calls)
    monkeypatch.setattr(teams, "request_end_all", lambda reason: calls.append(reason) or ["t1"])

    from opalabotcli import cli

    class _Task:
        cancelled = False

        def done(self):
            return False

        def cancel(self):
            _Task.cancelled = True

    handlers = []
    monkeypatch.setattr(cli, "_install_sigint", lambda handler: handlers.append(handler) or (lambda: None))
    monkeypatch.setattr(cli.asyncio, "ensure_future", lambda coro: (coro.close(), _Task())[1])

    async def fake_wait(tasks):
        handlers[0]()          # first Ctrl+C: the team ends
        assert calls and not _Task.cancelled
        handlers[0]()          # second: the turn is interrupted
        assert _Task.cancelled
        raise asyncio.CancelledError

    monkeypatch.setattr(cli.asyncio, "wait", fake_wait)

    class _State:
        renderer = None
        project = type("P", (), {"name": "p", "project_path": "/tmp", "current_chat_id": "c"})()

    monkeypatch.setattr(cli, "_ensure_chat", lambda state: None)
    monkeypatch.setattr(cli, "_adopt_turn_state", lambda state: None)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(cli.run_turn(_State(), "hi", db_path=":memory:"))
    assert "Ctrl+C" in calls[0]


def test_set_team_model_stores_a_catalog_model_and_none_clears_it(tmp_path, monkeypatch):
    from opalabotcli import models_store

    monkeypatch.setattr(models_store, "get_model", lambda mid: {"id": mid} if mid == "ollama/known" else None)
    store = ProjectStore(db_path=str(tmp_path / "s.db"))
    project = store.create(name="p", mode="auto", model="", project_name="P", project_path=str(tmp_path))
    state = REPLState(project, store, renderer=object())

    asyncio.run(_registry.dispatch(state, "/set-team-model", ["ollama/known"]))
    assert store.load("p").team_model == "ollama/known"
    asyncio.run(_registry.dispatch(state, "/set-team-model", ["ollama/unknown"]))
    assert store.load("p").team_model == "ollama/known"
    asyncio.run(_registry.dispatch(state, "/set-team-model", ["none"]))
    assert store.load("p").team_model == ""


