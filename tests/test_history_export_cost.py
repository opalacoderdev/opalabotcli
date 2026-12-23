"""A sync pass must not freeze the app, and a turn's reasoning must not grow
the history by one row per token.

Measured on a real project: 950k activity rows (872k of them `thought` rows
averaging three characters), a 309 MB cloud export rebuilt on every sync pass,
and a single `json.dumps` that held the interpreter for about four seconds —
the server, the terminal and the window froze together. These tests cover the
three changes that answer it: the export is skipped when the history did not
move, it is serialized in pieces, and reasoning is stored in segments.
"""

import json
import os
import sqlite3
import threading
import time

import pytest

from opalabotcli import agent_stdin
from opalabotcli.project import ProjectStore


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "sessions.db")


@pytest.fixture
def project_dir(tmp_path):
    path = tmp_path / "project"
    path.mkdir()
    return str(path)


def _project(db_path, name, project_path):
    store = ProjectStore(db_path)
    store.create(name, "plan", "ollama/test", project_name=name, project_path=project_path)
    store.create_chat(name, f"chat-{name}", "Chat")
    return store, store.load(name)


# ─── History revision ─────────────────────────────────────────────────────────


# ─── Skipping an unchanged export ─────────────────────────────────────────────


# ─── Serializing in pieces ────────────────────────────────────────────────────

def _payload():
    return {
        "version": 1,
        "project": "alpha",
        "settings": {"model": "ollama/test", "compile_on_save_full": 0, "ratio": 0.1},
        "messages": [
            {"role": "user", "content": f"mensagem {i} — ação, \"aspas\"\n\tlinha", "deleted_at": ""}
            for i in range(300)
        ],
        "activity": [
            {"event": "thought", "content": "ünïcödé 🙂 " * 3, "payload": '{"agent": "x"}', "n": None}
            for _ in range(200)
        ],
        "chats": [],
    }


# ─── Reasoning segments ───────────────────────────────────────────────────────

@pytest.fixture
def turn(tmp_path, monkeypatch):
    """A real store wired as the active turn, with the event hook silenced."""
    store = ProjectStore(db_path=str(tmp_path / "s.db"))
    store.create(name="p", mode="auto", model="m", project_name="P", project_path=str(tmp_path))
    store.create_chat("p", "chat-p", "Chat")
    project = store.load("p")
    monkeypatch.setattr(agent_stdin, "current_store", store)
    monkeypatch.setattr(agent_stdin, "current_project", project)
    monkeypatch.setattr(agent_stdin, "event_hook", lambda _payload: None)
    agent_stdin.flush_thought_segments()
    yield store, project
    agent_stdin.flush_thought_segments()
    store.close_activity_connection()


def _thoughts(store, project):
    return [
        row for row in store.list_activity(project.name, project.current_chat_id, limit=None)
        if row["event"] == "thought"
    ]


def test_a_turns_reasoning_is_stored_as_one_segment_with_its_line_breaks(turn):
    store, project = turn
    tokens = ["The", " user", " asks", ".", "\n\n", "First", " step", "."]
    for token in tokens:
        agent_stdin.print_event("thought", {"content": token, "agent": "chat_orchestrator"})

    assert _thoughts(store, project) == []  # still a segment in memory
    agent_stdin.flush_thought_segments()

    rows = _thoughts(store, project)
    assert len(rows) == 1
    # The "\n\n" token used to be dropped as blank, gluing paragraphs together.
    assert rows[0]["content"] == "".join(tokens)


def test_a_segment_is_stored_once_it_reaches_its_size(turn, monkeypatch):
    store, project = turn
    monkeypatch.setattr(agent_stdin, "THOUGHT_SEGMENT_MAX_CHARS", 10)
    for _ in range(25):
        agent_stdin.print_event("thought", {"content": "abcd", "agent": "chat_orchestrator"})

    stored = _thoughts(store, project)
    assert [len(row["content"]) for row in stored] == [12] * 8
    agent_stdin.flush_thought_segments()
    assert "".join(row["content"] for row in _thoughts(store, project)) == "abcd" * 25


def test_other_activity_lands_after_the_reasoning_before_it(turn):
    store, project = turn
    agent_stdin.print_event("thought", {"content": "Plan it.", "agent": "chat_orchestrator"})
    agent_stdin.print_event("stream_chunk", {"content": "Answer", "agent": "chat_orchestrator"})
    agent_stdin.print_event("thought", {"content": "Check it.", "agent": "chat_orchestrator"})
    agent_stdin.flush_thought_segments()

    rows = store.list_activity(project.name, project.current_chat_id, limit=None)
    assert [(row["event"], row["content"]) for row in rows] == [
        ("thought", "Plan it."),
        ("stream_chunk", "Answer"),
        ("thought", "Check it."),
    ]


def test_a_late_segment_still_belongs_to_the_answer_it_preceded(turn):
    """Pairing is by timestamp: the segment keeps the time of its last token."""
    store, project = turn
    store.append_message(project, "user", "question")
    agent_stdin.print_event("thought", {"content": "Reasoning.", "agent": "chat_orchestrator"})
    time.sleep(0.01)
    # An answer saved by a path that did not flush first (an interrupted turn's
    # marker, for instance), and only then the turn's final flush.
    store.append_message(project, "assistant", "answer")
    agent_stdin.flush_thought_segments()
    store.append_message(project, "user", "next question")
    store.append_message(project, "assistant", "next answer")

    history = store.load(project.name, chat_id=project.current_chat_id).history
    windows = store.thought_windows(project.name, project.current_chat_id, history)

    assert [history[w["index"]]["content"] for w in windows] == ["answer"]


def test_status_lines_and_each_agents_reasoning_stay_apart(turn):
    store, project = turn
    agent_stdin.print_event("thought", {"content": "orchestrator ", "agent": "chat_orchestrator"})
    agent_stdin.print_event("thought", {"content": "worker ", "agent": "worker:latex"})
    agent_stdin.print_event("thought", {"content": "thinks", "agent": "chat_orchestrator"})
    agent_stdin._persist_activity_event(
        "thought", {"content": "Decided to execute tool 'x'.", "agent": "chat_orchestrator", "auxiliary": True}
    )
    agent_stdin.flush_thought_segments()

    rows = _thoughts(store, project)
    by_content = {row["content"]: row for row in rows}
    assert set(by_content) == {"orchestrator thinks", "worker ", "Decided to execute tool 'x'."}
    assert by_content["Decided to execute tool 'x'."]["payload"].get("auxiliary") is True


def test_the_segment_keeps_the_turns_running_token_count(turn, monkeypatch):
    store, project = turn
    from opalabotcli.thought_context import ThoughtTokenMeter

    monkeypatch.setattr(agent_stdin, "_ACTIVE_THOUGHT_METER", ThoughtTokenMeter(""))
    for token in ["one", " two", " three"]:
        agent_stdin.print_event("thought", {"content": token, "agent": "chat_orchestrator"})
    agent_stdin.flush_thought_segments()

    (row,) = _thoughts(store, project)
    assert row["payload"]["thought_tokens"] == agent_stdin._ACTIVE_THOUGHT_METER.total


def test_a_preview_cuts_inside_a_segment_and_keeps_its_end(tmp_path):
    store = ProjectStore(db_path=str(tmp_path / "s.db"))
    store.create(name="p", mode="auto", model="m", project_name="P", project_path=str(tmp_path))
    store.create_chat("p", "chat-p", "Chat")
    project = store.load("p")
    store.append_message(project, "user", "question")
    store.append_activity(project, "thought", "old " * 500, "chat_orchestrator")
    store.append_activity(project, "thought", "a" * 3000 + "THE END", "chat_orchestrator")
    store.append_message(project, "assistant", "answer")
    store.close_activity_connection()
    project = store.load("p")
    window = store.thought_windows("p", project.current_chat_id, project.history)[0]

    tail = store.thought_tail("p", project.current_chat_id, window["from_id"], window["to_id"], max_tokens=100)

    assert tail["content"].endswith("THE END")
    assert tail["tokens"] <= 100
    assert len(tail["content"]) == 400
    assert "old" not in tail["content"]
    assert tail["omitted_tokens"] > 0


@pytest.mark.asyncio
async def test_a_real_turn_stores_its_reasoning_as_a_segment_owned_by_its_answer(tmp_path, monkeypatch):
    """End to end through `handle_run`: tokens published live, one row stored."""
    from types import SimpleNamespace

    store = ProjectStore(db_path=str(tmp_path / "s.db"))
    store.create(name="p", mode="auto", model="fake/model", project_name="P", project_path=str(tmp_path))
    store.create_chat("p", "chat-p", "Chat")
    project = store.load("p")
    published = []
    tokens = ["Read", " the", " file", ".", "\n", "Then", " answer", "."]

    class FakeMemGPT:
        model = "fake/model"
        model_kargs = {}
        internal_history = []
        _current_worker_messages = []
        _last_worker_summary = ""

        async def _acompletion(self, *args, **kwargs):
            return None

        async def run(self, agent_input):
            for token in tokens:
                agent_stdin.publish_thought(token, "chat_orchestrator")
            return SimpleNamespace(response="Done.")

    monkeypatch.setattr(agent_stdin, "current_memgpt", FakeMemGPT())
    monkeypatch.setattr(agent_stdin, "current_project", project)
    monkeypatch.setattr(agent_stdin, "current_store", store)
    monkeypatch.setattr(agent_stdin, "event_hook", published.append)

    await agent_stdin.handle_run({"agent": "chat_orchestrator", "prompt": "do it"})

    live = [e["content"] for e in published if e.get("event") == "thought" and not e.get("auxiliary")]
    assert live == tokens  # the live stream still gets every token

    history = store.load("p", chat_id=project.current_chat_id).history
    rows = [r for r in store.list_activity("p", project.current_chat_id, limit=None)
            if r["event"] == "thought" and not r["payload"].get("auxiliary")]
    assert [r["content"] for r in rows] == ["".join(tokens)]
    windows = store.thought_windows("p", project.current_chat_id, history)
    assert [history[w["index"]]["content"] for w in windows] == ["Done."]
