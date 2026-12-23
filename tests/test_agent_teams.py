"""Agent teams (`start_team`) and the live agent panel (PROJECT_DESIGN 2.35).

The team runs end to end through `opalabotcli.teams.run_team` with real
`LLMAgentBlock`s whose provider call is scripted per agent, so the team tools,
the member toolsets, the write confinement, the approval, the events and the
report the main agent receives are all exercised as a turn would exercise them.
"""
import asyncio
import json
import os
from types import SimpleNamespace

import pytest

import opalabotcli.agent_stdin as agent_stdin
import opalabotcli.teams as teams
import opalabotcli.tools as tools
from agenticblocks.blocks.llm.agent import LLMAgentBlock
from opalabotcli import agent_activity
from opalabotcli.project import ProjectData, ProjectStore, validated_team_model


def _call(call_id, name, arguments):
    return SimpleNamespace(id=call_id, type="function",
                           function=SimpleNamespace(name=name, arguments=json.dumps(arguments)))


def _response(content="", tool_calls=None):
    message = SimpleNamespace(content=content, tool_calls=tool_calls, reasoning_content=None)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)


class ScriptedAgent(LLMAgentBlock):
    """An LLMAgentBlock whose provider answers from SCRIPTS[agent name]."""

    SCRIPTS: dict = {}

    async def _acompletion(self, messages, **kwargs):
        await asyncio.sleep(0)
        script = ScriptedAgent.SCRIPTS[self.name]
        item = script.pop(0) if isinstance(script, list) else script
        return await item(messages) if callable(item) else item


@pytest.fixture
def env(tmp_path, monkeypatch):
    from opalabotcli import models_store
    import opalabotcli.litellm_compat as compat
    import opalabotcli.token_usage as usage

    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models_store.json")
    events = []
    monkeypatch.setattr(agent_stdin, "print_event", lambda event, data: events.append((event, data)))
    monkeypatch.setattr(teams, "LLMAgentBlock", ScriptedAgent)
    monkeypatch.setattr(compat, "wrap_agent_litellm_compat", lambda agent: agent)
    monkeypatch.setattr(usage, "attach_usage_tracking", lambda agent: agent)
    answers = {"approval": "yes", "asked": []}

    async def fake_request_user_input(prompt, **kwargs):
        answers["asked"].append(prompt)
        return answers["approval"]

    monkeypatch.setattr(agent_stdin, "request_user_input", fake_request_user_input)
    path = tmp_path / "proj"
    path.mkdir()
    (path / "main.tex").write_text("Original text.\n", encoding="utf-8")
    project = ProjectData(name="t", project_name="t", project_path=str(path),
                          model="ollama/main-model", worker_model="ollama/small-model", mode="auto")
    tools.set_project_context(project)
    agent_activity.REGISTRY.reset()
    ScriptedAgent.SCRIPTS = {}
    yield SimpleNamespace(project=project, path=path, events=events, answers=answers)
    tools.set_project_context(None)


def _started(env):
    return next(data for event, data in env.events if event == "team_started")


def _review_team(**overrides):
    spec = dict(
        title="Review",
        goal="A paragraph with no critical error.",
        consensus="Done when the reviewer reports no critical error.",
        coordinator={"id": "chief", "role": "Editor-in-chief", "persona": "Decides."},
        members=[
            {"id": "writer", "role": "Writer", "persona": "Writes.", "tools": "draft"},
            {"id": "reviewer", "role": "Reviewer", "persona": "Finds errors.", "tools": "read"},
        ],
        workspace_files=["main.tex"],
    )
    spec.update(overrides)
    return spec


def test_a_review_team_drafts_in_the_workspace_and_never_touches_the_project(env):
    async def writer_writes(messages):
        workspace_copy = os.path.join(env.path, _started(env)["path"], "work", "main.tex")
        assert "Fix the paragraph." in messages[1]["content"]
        return _response("", [_call("w1", "write_file", {"path": workspace_copy, "content": "Fixed text.\n"})])

    async def writer_tries_the_project(messages):
        return _response("", [_call("w2", "write_file", {"path": "main.tex", "content": "Hijacked.\n"})])

    ScriptedAgent.SCRIPTS = {
        "team_chief": [
            _response("", [_call("d1", "dispatch", {
                "assignments": [{"member": "writer", "brief": "Fix the paragraph."},
                                {"member": "reviewer", "brief": "Review the writer's copy."}],
                "board_view": "latest",
            })]),
            _response("", [_call("f1", "finish", {"result": "The paragraph is fixed.", "consensus_reached": True})]),
        ],
        "team_writer": [
            writer_writes,
            writer_tries_the_project,
            _response("I rewrote the workspace copy."),
        ],
        "team_reviewer": [_response("No critical error.")],
    }

    report = asyncio.run(teams.run_team(env.project, **_review_team()))

    assert report.startswith("[team 'Review' ended: finished]")
    assert "Consensus reached: yes" in report and "The paragraph is fixed." in report
    team_dir = env.path / _started(env)["path"]
    assert (team_dir / "work" / "main.tex").read_text(encoding="utf-8") == "Fixed text.\n"
    assert (env.path / "main.tex").read_text(encoding="utf-8") == "Original text.\n"
    assert "Failures inside the team: writer — write_file" in report
    assert "team members change only the team's workspace" in report
    assert (team_dir / "board.md").is_file() and (team_dir / "result.json").is_file()
    assert len((team_dir / "board.jsonl").read_text(encoding="utf-8").splitlines()) >= 5

    # The approval named the topology, the team model and the workspace.
    asked = env.answers["asked"][0]
    assert "Editor-in-chief" in asked and "ollama/small-model" in asked and "work" in asked

    names = [e for e, _ in env.events]
    assert names.index("team_started") < names.index("team_round") < names.index("team_finished")
    kinds = {}
    for event, data in env.events:
        if event == "agent_activity" and data.get("op") == "upsert":
            state = data["agent_state"]
            kinds[state["id"]] = (state["kind"], state["status"])
    assert sorted(k for k, _ in kinds.values()) == ["team_coordinator", "team_member", "team_member"]
    assert all(status == "done" for _, status in kinds.values())


def test_ending_the_team_hands_over_the_partial_result(env):
    member_started = asyncio.Event()

    async def hangs(messages):
        member_started.set()
        await asyncio.sleep(60)

    ScriptedAgent.SCRIPTS = {
        "team_chief": [
            _response("", [_call("d1", "dispatch", {"assignments": [
                {"member": "phil", "brief": "Ideas, please."}]})]),
            _response("", [_call("f1", "finish", {"result": "Only two ideas so far.", "consensus_reached": False})]),
        ],
        "team_phil": [hangs],
    }

    async def run_and_end():
        task = asyncio.ensure_future(teams.run_team(env.project, **_review_team(
            title="Brainstorm",
            members=[{"id": "phil", "role": "Philosopher"}],
            workspace_files=[],
        )))
        await asyncio.wait_for(member_started.wait(), 5)
        team_id = _started(env)["team_id"]
        assert teams.has_team_to_end()
        assert teams.request_end(team_id)
        assert not teams.request_end(team_id)
        return await asyncio.wait_for(task, 5)

    report = asyncio.run(run_and_end())

    assert "ended: ended_early" in report
    assert "Only two ideas so far." in report
    assert "present its result as partial" in report
    assert teams.active_teams() == []
    member = [d["agent_state"] for e, d in env.events
              if e == "agent_activity" and d.get("op") == "upsert" and d["agent_state"]["kind"] == "team_member"][-1]
    assert member["status"] == "cancelled"


def test_without_a_coordinator_result_the_report_carries_the_members_posts(env):
    ScriptedAgent.SCRIPTS = {
        "team_chief": [
            _response("", [_call("d1", "dispatch", {"assignments": [{"member": "phil", "brief": "Go."}]})]),
            _response("I stop here."),
        ],
        "team_phil": [_response("Idea: deliberative AI councils.")],
    }

    report = asyncio.run(teams.run_team(env.project, **_review_team(
        members=[{"id": "phil", "role": "Philosopher"}], workspace_files=[],
    )))

    assert "ended: no_finish" in report
    assert "Result written by the coordinator: no" in report
    assert "PARTIAL RESULT" in report and "deliberative AI councils" in report


def test_a_declined_team_does_not_start(env):
    env.answers["approval"] = "no"

    report = asyncio.run(teams.run_team(env.project, **_review_team()))

    assert report.startswith("[TEAM DECLINED]")
    assert not (env.path / ".opalabotcli" / "teams").exists()
    assert not any(e == "team_started" for e, _ in env.events)


def test_plan_mode_refuses_a_team_before_asking(env):
    env.project.mode = "plan"

    report = asyncio.run(teams.run_team(env.project, **_review_team()))

    assert report.startswith("[BLOCKED]") and env.answers["asked"] == []


@pytest.mark.parametrize("change, message", [
    ({"members": [{"id": "a", "role": "A", "tools": "write"}]}, "Unknown tools profile"),
    ({"members": [{"id": "Bad Id", "role": "A"}]}, "Invalid team topology"),
    ({"members": [{"id": f"m{i}", "role": "A"} for i in range(9)]}, "at most 8 members"),
    ({"workspace_files": ["../outside.tex"]}, "outside the project"),
    ({"workspace_files": ["missing.tex"]}, "does not exist"),
])
def test_an_invalid_topology_is_refused_before_asking(env, change, message):
    with pytest.raises(ValueError, match=message):
        asyncio.run(teams.run_team(env.project, **_review_team(**change)))
    assert env.answers["asked"] == []


def test_the_team_model_is_the_project_option_else_the_worker_model(env):
    assert teams.team_model_for(env.project) == "ollama/small-model"
    env.project.team_model = "ollama/team-model"
    assert teams.team_model_for(env.project) == "ollama/team-model"


def test_the_team_model_is_stored_with_the_project_and_validated(tmp_path, monkeypatch):
    from opalabotcli import models_store

    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models_store.json")
    monkeypatch.setattr(models_store, "get_model", lambda mid: {"id": mid} if mid == "ollama/known" else None)
    store = ProjectStore(db_path=str(tmp_path / "p.db"))
    project = store.create("p1", "auto", "", project_path=str(tmp_path / "w"))
    project.team_model = "ollama/known"
    store.save(project)

    assert store.load("p1").team_model == "ollama/known"
    assert next(p for p in store.list_projects() if p["name"] == "p1")["team_model"] == "ollama/known"
    assert validated_team_model("") == ""
    with pytest.raises(ValueError, match="not in the model catalog"):
        validated_team_model("ollama/unknown")


def test_a_team_member_writes_only_in_its_workspace(env, tmp_path):
    workspace = env.path / ".opalabotcli" / "teams" / "x" / "work"
    workspace.mkdir(parents=True)
    with tools.team_member_context("m", str(workspace)):
        tools._refuse_helper_project_write(str(workspace / "draft.tex"))
        with pytest.raises(ValueError, match="only the team's workspace"):
            tools._refuse_helper_project_write(str(env.path / "main.tex"))
        with pytest.raises(ValueError, match="only the team's workspace"):
            tools._refuse_helper_project_write(str(workspace / ".." / "escape.tex"))
        assert not tools.caller_has_terminal()
    assert not tools.in_team_member_context()


# ── the activity registry ────────────────────────────────────────────────────

def test_describe_step_names_the_target_and_never_the_content():
    step = agent_activity.describe_step("write_file", json.dumps({"path": "a.tex", "content": "SECRET body"}))
    assert step == {"code": "write_file", "target": "a.tex"}
    assert "SECRET" not in json.dumps(agent_activity.describe_step("edit_file", {"new_text": "SECRET"}))
    assert agent_activity.describe_step("read_content_pos", {"path": "b", "start_line": 3, "end_line": 9})["range"] == "3–9"
    assert agent_activity.describe_step("dispatch", {"assignments": [{"member": "a", "brief": "x"}, {"member": "b"}]})["target"] == "a, b"
    assert agent_activity.describe_step("x", "not json") == {"code": "x"}


def test_the_registry_tracks_each_agent_and_closes_the_turn():
    events = []
    registry = agent_activity.AgentActivityRegistry(emit=lambda e, d: events.append(d))
    registry.register("main", agent_activity.KIND_MAIN)
    registry.register("helper:1", agent_activity.KIND_HELPER, label="web-search")
    registry.tool_start("helper:1", "web_search", {"query": "ai societies"})
    assert registry.get("helper:1")["step"] == {"code": "web_search", "target": "ai societies"}
    registry.tool_end("helper:1", ok=False)
    registry.provider_wait("helper:1", True)
    assert registry.get("helper:1")["status"] == "waiting_provider"
    registry.finish("main")
    registry.tool_start("main", "read_file", {"path": "x"})  # ignored once ended

    summary = registry.end_turn()

    assert registry.get("helper:1")["status"] == "cancelled"
    assert registry.get("helper:1")["tool_errors"] == 1
    assert registry.get("main")["status"] == "done" and registry.get("main")["tool_calls"] == 0
    assert summary["by_kind"] == {"main": 1, "helper": 1}
    assert events[-1]["op"] == "turn_ended"
    with pytest.raises(ValueError):
        registry.register("x", "robot")


def test_concurrent_agents_are_attributed_to_themselves():
    registry = agent_activity.AgentActivityRegistry()

    async def one(agent_id, delay):
        agent = LLMAgentBlock(name=agent_id, model="mock/m", system_prompt="s", tools=[tools.read_file],
                              max_tool_calls=5)
        replies = [
            _response("", [_call(f"{agent_id}-c", "read_file", {"path": f"{agent_id}.txt"})]),
            _response("done"),
        ]

        async def fake(messages, **_kw):
            await asyncio.sleep(delay)
            return replies.pop(0)

        agent._acompletion = fake
        registry.register(agent_id, agent_activity.KIND_SUBAGENT)
        agent_activity.attach(agent, agent_id, registry)
        await agent.run(agent_activity_input())
        registry.finish(agent_id)

    def agent_activity_input():
        from agenticblocks.blocks.llm.agent import AgentInput
        return AgentInput(prompt="go")

    async def main():
        await asyncio.gather(one("a", 0.03), one("b", 0.0), one("c", 0.01))

    asyncio.run(main())

    for agent_id in "abc":
        entry = registry.get(agent_id)
        assert entry["tool_calls"] == 1 and entry["status"] == "done" and entry["steps"] >= 2


def test_attaching_again_replaces_the_earlier_attachment():
    """The main agent is the same object every turn: its tools must count once."""
    registry = agent_activity.AgentActivityRegistry()
    registry.register("main", agent_activity.KIND_MAIN)
    seen = []
    agent = SimpleNamespace(on_iteration=None, on_tool_start=lambda e: seen.append(e.tool),
                            on_tool_end=None, on_response_wait=None)
    for _ in range(3):
        agent_activity.attach(agent, "main", registry)

    agent.on_tool_start(SimpleNamespace(tool="read_file", arguments="{}"))

    assert registry.get("main")["tool_calls"] == 1
    assert seen == ["read_file"]  # the host's own callback still runs, once
