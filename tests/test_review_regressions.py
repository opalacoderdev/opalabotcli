"""Regression tests for plan authority."""
import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize("command", ["pwd", "echo ok ; touch marker", "find . -delete", "echo $(touch marker)"])
def test_plan_blocks_all_shell_even_with_remembered_permission(monkeypatch, command):
    import opalabotcli.tools as tools
    monkeypatch.setattr(tools, "_PROJECT_SESSION", SimpleNamespace(mode="plan", results={"allowed_tools": ["run_command"]}))
    monkeypatch.setattr(tools.subprocess, "run", lambda *a, **kw: pytest.fail("Shell must not execute in plan mode"))
    assert "Execution blocked" in asyncio.run(tools.run_command._func(command))


def test_plan_blocks_remembered_file_write_but_allows_persistent_memory(tmp_path, monkeypatch):
    import opalabotcli.tools as tools
    saved = []
    project = SimpleNamespace(mode="plan", results={"allowed_tools": ["write_file"]}, use_shared_memory=True, core_memory="")
    monkeypatch.setattr(tools, "_PROJECT_SESSION", project)
    monkeypatch.setattr(tools, "_PROJECT_STORE", SimpleNamespace(save=lambda p: saved.append(p.core_memory)))
    result = asyncio.run(tools.write_file._func(str(tmp_path / "blocked"), "content"))
    assert "Execution blocked" in result
    assert not (tmp_path / "blocked").exists()
    asyncio.run(tools.append_core_memory._func("Remember this finding"))
    assert saved == ["- Remember this finding"]


def test_plan_catalog_changes_only_after_explicit_approval(tmp_path, monkeypatch):
    from opalabotcli.memgpt_runtime import build_chat_orchestrator
    from opalabotcli.project import ProjectData
    import opalabotcli.tools as tools
    import opalabotcli.agent_stdin as bridge
    project = ProjectData(name="review", project_path=str(tmp_path), mode="plan", model="ollama/test")
    agent = build_chat_orchestrator(project)
    names = {tool.name for tool in agent.tools}
    assert not names.intersection({tool.name for tool in tools.get_workspace_action_tools()} | {"run_skill"})
    assert {"append_core_memory", "inspect_git", "inspect_project", "read_document", "create_plan"} <= names
    def approve(event, data):
        if event == "input_request":
            bridge._gui_input_pending[data["id"]].set_result('yes')
    monkeypatch.setattr(bridge, "print_event", approve)
    monkeypatch.setattr(tools, "_persist_approved_plan", lambda text: None)
    monkeypatch.setattr(tools, "_record_mode_event", lambda text: None)
    plan_tool = next(tool for tool in agent.tools if tool.name == "create_plan")
    plan_input = plan_tool.input_schema()(plan_content="Approved work")
    asyncio.run(plan_tool.run(plan_input))
    assert project.mode == "auto"
    names = {tool.name for tool in agent.tools_provider()}
    assert {"write_file", "run_python_script", "run_command", "run_skill"} <= names
    assert "create_plan" not in names
    assert "Mode**: auto" in agent.system_prompt


@pytest.mark.parametrize("outcome", ["timeout", "cancel", "no"])
def test_unapproved_plan_never_enables_execution(monkeypatch, outcome):
    import opalabotcli.tools as tools
    import opalabotcli.agent_stdin as bridge
    project = SimpleNamespace(mode="plan", results={}, plan_text="")
    monkeypatch.setattr(tools, "_PROJECT_SESSION", project)
    records = []
    monkeypatch.setattr(tools, "_record_mode_event", records.append)
    monkeypatch.setattr(tools, "_persist_approved_plan", lambda _: pytest.fail("Unapproved plan was persisted"))
    futures = []
    def event(name, data):
        if name == "input_request":
            futures.append(bridge._gui_input_pending[data["id"]])
    monkeypatch.setattr(bridge, "print_event", event)
    async def wait(future, **kw):
        if outcome == "timeout":
            raise asyncio.TimeoutError()
        if outcome == "cancel":
            raise asyncio.CancelledError()
        return "no"
    monkeypatch.setattr(asyncio, "wait_for", wait)
    with pytest.raises((ValueError, asyncio.CancelledError)):
        asyncio.run(tools.create_plan._func("Never approved"))
    assert project.mode == "plan"
    assert not any("[PLAN APPROVED]" in record for record in records)
    assert futures and all(future.done() for future in futures)
    assert all(future not in bridge._gui_input_pending.values() for future in futures)


