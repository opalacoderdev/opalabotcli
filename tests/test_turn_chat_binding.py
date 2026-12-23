"""A running turn stays bound to the chat it started in.

Traced in a real database: "Continue" was pressed in a secondary chat, and the
turn's reply, all 745 of its activity rows and its working memory were written
into the project's main chat instead -- overwriting the main chat's own saved
memory. `/api/opalabot/update-project` loads the project's *default* chat and
used to swap it in for the live project, rebinding a turn in flight; a slash
command reloads the project the same way.

The same trace showed the second half of the cost: the resumed turn started from
the visible chat bubbles instead of its restored working memory, because the
front-end sent them and the backend replaced the orchestrator's history with
them, so the turn re-ran the compilations and re-read the files the stopped turn
had already handled.
"""
import asyncio
import json
import types
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import opalabotcli.agent_stdin as stdin_mod
from opalabotcli.project import PROJECT_SETTINGS_FIELDS, ProjectData, ProjectStore


def test_settings_are_copied_without_the_chat_view():
    live = ProjectData(name="p", current_chat_id="second-chat", history=[{"role": "user", "content": "hi"}],
                       core_memory="this chat's memory")
    edited = ProjectData(name="p", current_chat_id="main_p", description="after", model="m2",
                         model_params={"max_heartbeats": 80}, core_memory="the main chat's memory")

    live.apply_settings_from(edited)

    assert (live.description, live.model, live.model_params) == ("after", "m2", {"max_heartbeats": 80})
    assert live.current_chat_id == "second-chat"
    assert live.history == [{"role": "user", "content": "hi"}]
    assert live.core_memory == "this chat's memory"
    assert not {"current_chat_id", "history", "chats", "core_memory"} & set(PROJECT_SETTINGS_FIELDS)


@pytest.mark.asyncio
async def test_client_messages_do_not_replace_the_orchestrators_restored_memory(tmp_path, monkeypatch):
    store = ProjectStore(db_path=str(tmp_path / "projects.db"))
    store.create(name="proj", mode="auto", model="fake/model", project_name="Proj", project_path=str(tmp_path))
    store.create_chat("proj", "chat-proj", "Chat")
    project = store.load("proj")

    restored = [
        {"role": "user", "content": "build the slides"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "run_command", "arguments": "{}"}},
        ]},
        {"role": "tool", "tool_call_id": "c1", "name": "run_command", "content": "compiled"},
    ]
    seen = {}

    class FakeMemGPT:
        model = "fake/model"
        model_kargs = {}
        internal_history = list(restored)
        _current_worker_messages = []
        _last_worker_summary = ""

        async def _acompletion(self, *args, **kwargs):
            return None

        async def run(self, _agent_input):
            seen["history"] = list(self.internal_history)
            return SimpleNamespace(response="done")

    monkeypatch.setattr(stdin_mod, "print_event", lambda *a, **k: None)
    monkeypatch.setattr(stdin_mod, "current_memgpt", FakeMemGPT())
    monkeypatch.setattr(stdin_mod, "current_project", project)
    monkeypatch.setattr(stdin_mod, "current_store", store)

    await stdin_mod.handle_run({
        "agent": "chat_orchestrator",
        "prompt": "Continue",
        "chat_id": project.current_chat_id,
        "messages": [
            {"role": "assistant", "content": "Hello! I'm ready to assist you."},
            {"role": "assistant", "content": "truncated bubble"},
        ],
    })

    assert seen["history"] == restored, "the tool calls and results the resume needs survive"


def _function_body(source, signature):
    start = source.index(signature)
    return source[start:source.index("\n  };\n", start)]


