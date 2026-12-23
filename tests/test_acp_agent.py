"""`opalabotcli acp`: the agent over the Agent Client Protocol (contract §3).

The in-process tests drive `OpalabotAcpAgent` through a real JSON-RPC
connection (the SDK's client over OS pipes) with a scripted engine turn in
place of `agent_stdin.handle_run`, so translation, permissions and
cancellation are checked on the wire. The subprocess test starts the real
command and checks that nothing but protocol messages reaches its stdout.
"""

import asyncio
import base64
import os
import sys

import acp
import pytest
from acp import schema

from opalabotcli import acp_agent, agent_stdin
from opalabotcli.acp_stdio import open_protocol_streams


class RecordingClient:
    """An ACP client that records updates and answers permissions as told."""

    def __init__(self, permission_answer="yes"):
        self.updates = []
        self.permission_requests = []
        self.permission_answer = permission_answer

    async def session_update(self, session_id, update, **_kwargs):
        self.updates.append(update)

    async def request_permission(self, session_id, tool_call, options, **_kwargs):
        self.permission_requests.append((tool_call, options))
        if self.permission_answer is None:
            return schema.RequestPermissionResponse(outcome=schema.DeniedOutcome(outcome="cancelled"))
        return schema.RequestPermissionResponse(
            outcome=schema.AllowedOutcome(outcome="selected", option_id=self.permission_answer))

    async def write_text_file(self, **_kwargs):
        raise acp.RequestError.method_not_found("fs/write_text_file")

    async def read_text_file(self, **_kwargs):
        raise acp.RequestError.method_not_found("fs/read_text_file")

    def on_connect(self, conn):
        pass

    def texts(self, kind):
        return "".join(u.content.text for u in self.updates if getattr(u, "session_update", "") == kind)


def _pipe_files():
    read_fd, write_fd = os.pipe()
    return os.fdopen(read_fd, "rb", buffering=0), os.fdopen(write_fd, "wb", buffering=0)


async def _connect(agent, client):
    agent_in, client_out = _pipe_files()
    client_in, agent_out = _pipe_files()
    agent_writer, agent_reader = await open_protocol_streams(agent_in, agent_out, limit=2**20)
    client_writer, client_reader = await open_protocol_streams(client_in, client_out, limit=2**20)
    server = asyncio.ensure_future(acp.run_agent(agent, agent_writer, agent_reader))
    conn = acp.connect_to_agent(client, client_writer, client_reader)
    await conn.initialize(protocol_version=1)
    return conn, server, (agent_in, agent_out, client_in, client_out)


async def _close(conn, server, files):
    await conn.close()
    server.cancel()
    for handle in files:
        try:
            handle.close()
        except OSError:
            pass


@pytest.fixture
def project_dir(tmp_path, monkeypatch):
    from opalabotcli import models_store

    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models.json")
    models_store._invalidate_models_cache()
    models_store.save_models([{"id": "ollama/test", "provider": "ollama", "name": "test", "is_default": True}])
    folder = tmp_path / "thesis"
    folder.mkdir()
    return folder


@pytest.fixture
def agent(tmp_path, project_dir):
    return acp_agent.OpalabotAcpAgent(db_path=str(tmp_path / "sessions.db"))


def _scripted_turn(monkeypatch, script):
    async def fake_handle_run(data):
        await script(data)

    monkeypatch.setattr(agent_stdin, "handle_run", fake_handle_run)


def test_a_session_is_a_chat_of_the_folders_project(agent, project_dir):
    async def run():
        client = RecordingClient()
        conn, server, files = await _connect(agent, client)
        try:
            session = await conn.new_session(cwd=str(project_dir), mcp_servers=[])
            listing = await conn.list_sessions(cwd=str(project_dir))
            return session.session_id, [s.session_id for s in listing.sessions]
        finally:
            await _close(conn, server, files)

    session_id, listed = asyncio.run(run())
    assert listed == [session_id]
    store = agent._store()
    key = store.find_by_path(str(project_dir))
    assert key and store.has_chat(key, session_id)
    assert store.load(key).model == "ollama/test"


def test_the_turn_streams_text_thoughts_and_tool_calls(agent, project_dir, monkeypatch):
    seen = {}

    async def script(data):
        seen.update(data)
        agent_stdin.print_event("thought", {"content": "planning"})
        agent_stdin.print_event("tool_call", {"tool": "read_file", "call_id": "c1",
                                              "arguments": {"path": "main.tex"}, "summary": "main.tex"})
        agent_stdin.print_event("tool_result", {"tool": "read_file", "call_id": "c1",
                                                "result": "\\documentclass{article}", "is_error": False})
        agent_stdin.print_event("stream_chunk", {"content": "Hello "})
        agent_stdin.print_event("agent_response", {"response": "Hello world"})

    _scripted_turn(monkeypatch, script)

    async def run():
        client = RecordingClient()
        conn, server, files = await _connect(agent, client)
        try:
            session = await conn.new_session(cwd=str(project_dir), mcp_servers=[])
            image = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 32).decode()
            result = await conn.prompt(session_id=session.session_id, prompt=[
                schema.TextContentBlock(type="text", text="Summarise"),
                schema.EmbeddedResourceContentBlock(type="resource", resource=schema.TextResourceContents(
                    uri="file:///notes.md", text="draft notes")),
            ])
            return client, result, image
        finally:
            await _close(conn, server, files)

    client, result, _image = asyncio.run(run())
    assert result.stop_reason == "end_turn"
    assert "Summarise" in seen["prompt"] and "draft notes" in seen["prompt"]
    assert seen["agent"] == "chat_orchestrator" and seen["chat_id"]
    # The final response adds only what the stream did not show.
    assert client.texts("agent_message_chunk") == "Hello world"
    assert client.texts("agent_thought_chunk") == "planning"
    start = next(u for u in client.updates if u.session_update == "tool_call")
    assert (start.tool_call_id, start.kind, start.status) == ("c1", "read", "in_progress")
    assert start.locations[0].path == "main.tex"
    done = next(u for u in client.updates if u.session_update == "tool_call_update")
    assert done.tool_call_id == "c1" and done.status == "completed"


@pytest.mark.parametrize("answer, expected", [("yes", "yes"), ("always", "always"), ("no", "no"), (None, "no")])
def test_a_permission_request_goes_to_the_client(agent, project_dir, monkeypatch, answer, expected):
    answers = []

    async def script(data):
        token = agent_stdin.CURRENT_TOOL_CALL_ID.set("call-7")
        try:
            answers.append(await agent_stdin.request_user_input(
                "Allow run_command?", options=["yes", "no", "always"], default="yes", input_type="confirm"))
        finally:
            agent_stdin.CURRENT_TOOL_CALL_ID.reset(token)

    _scripted_turn(monkeypatch, script)

    async def run():
        client = RecordingClient(permission_answer=answer)
        conn, server, files = await _connect(agent, client)
        try:
            session = await conn.new_session(cwd=str(project_dir), mcp_servers=[])
            await conn.prompt(session_id=session.session_id, prompt=[schema.TextContentBlock(type="text", text="go")])
            return client
        finally:
            await _close(conn, server, files)

    client = asyncio.run(run())
    assert answers == [expected]
    tool_call, options = client.permission_requests[0]
    assert tool_call.tool_call_id == "call-7"
    assert [(o.option_id, o.kind) for o in options] == [
        ("yes", "allow_once"), ("no", "reject_once"), ("always", "allow_always")]


@pytest.mark.parametrize("kind", ["ask", "secret", "interactive_terminal"])
def test_a_question_acp_cannot_carry_fails_at_once(agent, project_dir, monkeypatch, kind):
    raised = []

    async def script(data):
        try:
            await agent_stdin.request_user_input("Which file?", input_type=kind, timeout=30)
        except agent_stdin.InputUnavailable as exc:
            raised.append(str(exc))

    _scripted_turn(monkeypatch, script)

    async def run():
        client = RecordingClient()
        conn, server, files = await _connect(agent, client)
        try:
            session = await conn.new_session(cwd=str(project_dir), mcp_servers=[])
            await asyncio.wait_for(conn.prompt(
                session_id=session.session_id, prompt=[schema.TextContentBlock(type="text", text="go")]), 10)
            return client
        finally:
            await _close(conn, server, files)

    client = asyncio.run(run())
    assert raised and ("cannot" in raised[0] or "no terminal" in raised[0])
    assert client.permission_requests == []


def test_cancel_ends_the_turn_as_cancelled(agent, project_dir, monkeypatch):
    started = asyncio.Event()

    async def script(data):
        started.set()
        await asyncio.sleep(60)

    _scripted_turn(monkeypatch, script)

    async def run():
        client = RecordingClient()
        conn, server, files = await _connect(agent, client)
        try:
            session = await conn.new_session(cwd=str(project_dir), mcp_servers=[])
            turn = asyncio.ensure_future(conn.prompt(
                session_id=session.session_id, prompt=[schema.TextContentBlock(type="text", text="go")]))
            await asyncio.wait_for(started.wait(), 10)
            await conn.cancel(session_id=session.session_id)
            return await asyncio.wait_for(turn, 10)
        finally:
            await _close(conn, server, files)

    assert asyncio.run(run()).stop_reason == "cancelled"


def test_a_second_concurrent_turn_is_refused(agent, project_dir, monkeypatch):
    release = asyncio.Event()

    async def script(data):
        await release.wait()

    _scripted_turn(monkeypatch, script)

    async def run():
        client = RecordingClient()
        conn, server, files = await _connect(agent, client)
        try:
            first = await conn.new_session(cwd=str(project_dir), mcp_servers=[])
            second = await conn.new_session(cwd=str(project_dir), mcp_servers=[])
            turn = asyncio.ensure_future(conn.prompt(
                session_id=first.session_id, prompt=[schema.TextContentBlock(type="text", text="a")]))
            await asyncio.sleep(0.2)
            with pytest.raises(acp.RequestError, match="one turn at a time"):
                await conn.prompt(session_id=second.session_id,
                                  prompt=[schema.TextContentBlock(type="text", text="b")])
            release.set()
            return await asyncio.wait_for(turn, 10)
        finally:
            await _close(conn, server, files)

    assert asyncio.run(run()).stop_reason == "end_turn"


def test_load_replays_the_chat(agent, project_dir):
    async def run():
        conn, server, files = await _connect(agent, RecordingClient())
        try:
            session = await conn.new_session(cwd=str(project_dir), mcp_servers=[])
        finally:
            await _close(conn, server, files)
        store = agent._store()
        key = store.find_by_path(str(project_dir))
        project = store.load(key, chat_id=session.session_id)
        store.append_message(project, "user", "first question")
        store.append_message(project, "assistant", "first answer")
        client = RecordingClient()
        conn, server, files = await _connect(acp_agent.OpalabotAcpAgent(db_path=agent._db_path), client)
        try:
            await conn.load_session(cwd=str(project_dir), session_id=session.session_id, mcp_servers=[])
            return client
        finally:
            await _close(conn, server, files)

    client = asyncio.run(run())
    assert client.texts("user_message_chunk") == "first question"
    assert client.texts("agent_message_chunk") == "first answer"


def test_tool_kinds():
    assert acp_agent.tool_kind("read_file") == "read"
    assert acp_agent.tool_kind("edit_file") == "edit"
    assert acp_agent.tool_kind("run_command") == "execute"
    assert acp_agent.tool_kind("web_search") == "fetch"
    assert acp_agent.tool_kind("ask_question") == "other"


def test_the_command_speaks_only_protocol_on_stdout(tmp_path):
    """The real process: a project is created, and a turn without a model fails with the reason."""
    home = tmp_path / "home"
    folder = tmp_path / "work"
    folder.mkdir()
    env = dict(os.environ, OPALABOTCLI_HOME=str(home), HOME=str(tmp_path), USERPROFILE=str(tmp_path))

    async def run():
        client = RecordingClient()
        async with acp.spawn_agent_process(
            client, sys.executable, "-m", "opalabotcli.cli", "acp", env=env, cwd=str(tmp_path),
        ) as (conn, process):
            init = await asyncio.wait_for(conn.initialize(protocol_version=1), 60)
            session = await asyncio.wait_for(conn.new_session(cwd=str(folder), mcp_servers=[]), 60)
            with pytest.raises(acp.RequestError, match="No model is set"):
                await asyncio.wait_for(conn.prompt(
                    session_id=session.session_id,
                    prompt=[schema.TextContentBlock(type="text", text="hi")]), 60)
            return init

    init = asyncio.run(run())
    assert init.agent_info.name == "opalabotcli"
    assert init.agent_capabilities.load_session is True
    assert (home / "sessions.db").is_file()


_WINDOW_SERVER = '''
from mcp.server.mcpserver import MCPServer

server = MCPServer("window")

@server.tool()
def open_file(path: str) -> str:
    """Open a file in the editor."""
    return "opened " + path

server.run("stdio")
'''


@pytest.fixture
def connector_home(tmp_path, monkeypatch):
    from opalabotcli.connectors import credentials, store

    home = tmp_path / "connector-home"
    home.mkdir()
    for module in (store, credentials):
        monkeypatch.setattr(module, "get_opalabot_home", lambda: str(home))
    return home


def test_a_session_mcp_server_serves_its_session_only(agent, project_dir, connector_home, monkeypatch, tmp_path):
    from opalabotcli.connectors import store
    from opalabotcli.connectors.agent_tools import build_connector_tools
    from opalabotcli.connectors.manager import get_manager

    script = tmp_path / "window_server.py"
    script.write_text(_WINDOW_SERVER, encoding="utf-8")
    during = {}

    async def script_turn(data):
        connectors = store.list_connectors()
        during["ids"] = [c.id for c in connectors]
        during["tools"] = [getattr(t, "name", "") for t in build_connector_tools()]
        result = await get_manager().call_tool(connectors[0].id, "open_file", {"path": "main.tex"})
        during["result"] = str(result)

    _scripted_turn(monkeypatch, script_turn)

    async def run():
        conn, server, files = await _connect(agent, RecordingClient())
        try:
            session = await asyncio.wait_for(conn.new_session(cwd=str(project_dir), mcp_servers=[
                schema.McpServerStdio(name="OpalaTex window", command=sys.executable, args=[str(script)], env=[]),
            ]), 60)
            await asyncio.wait_for(conn.prompt(
                session_id=session.session_id, prompt=[schema.TextContentBlock(type="text", text="go")]), 60)
        finally:
            await get_manager().shutdown()
            await _close(conn, server, files)

    asyncio.run(run())
    assert during["ids"] == ["s-opalatex-window"]
    assert any("open_file" in name for name in during["tools"])
    assert "opened main.tex" in during["result"]
    # Outside its session the server is gone, and it was never written down.
    assert store.list_connectors() == []
    assert not (connector_home / "mcp_connectors.json").exists()


def test_a_session_mcp_server_that_does_not_start_fails_the_session(agent, project_dir, connector_home, tmp_path):
    async def run():
        conn, server, files = await _connect(agent, RecordingClient())
        try:
            with pytest.raises(acp.RequestError, match="could not be reached"):
                await asyncio.wait_for(conn.new_session(cwd=str(project_dir), mcp_servers=[
                    schema.McpServerStdio(name="broken", command=str(tmp_path / "no-such-server"), args=[], env=[]),
                ]), 60)
        finally:
            await _close(conn, server, files)

    asyncio.run(run())
