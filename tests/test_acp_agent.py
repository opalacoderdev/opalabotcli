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
import sqlite3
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
    server = asyncio.ensure_future(acp.run_agent(agent, agent_writer, agent_reader, use_unstable_protocol=True))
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
        agent_stdin.print_event("reflection", {"content": "Hello"})  # shown already
        agent_stdin.print_event("info", {"message": " and retrying"})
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
    assert client.texts("agent_thought_chunk") == "planning and retrying"
    start = next(u for u in client.updates if u.session_update == "tool_call")
    assert (start.tool_call_id, start.kind, start.status) == ("c1", "read", "in_progress")
    assert (start.name, start.title) == ("read_file", "read_file(main.tex)")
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

server = MCPServer("window", instructions="Call open_file to show a file.")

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
    from opalabotcli.connectors.agent_tools import build_connector_tools, connectors_prompt_block
    from opalabotcli.connectors.manager import get_manager

    script = tmp_path / "window_server.py"
    script.write_text(_WINDOW_SERVER, encoding="utf-8")
    during = {}

    async def script_turn(data):
        connectors = store.list_connectors()
        during["ids"] = [c.id for c in connectors]
        during["tools"] = [getattr(t, "name", "") for t in build_connector_tools()]
        during["prompt"] = connectors_prompt_block()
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
    assert "> Call open_file to show a file." in during["prompt"]
    # Outside its session the server is gone, and it was never written down.
    assert store.list_connectors() == []
    assert not (connector_home / "mcp_connectors.json").exists()


def test_sessions_opened_at_once_and_during_a_turn_keep_their_servers(
        agent, project_dir, connector_home, monkeypatch, tmp_path):
    from opalabotcli.connectors import store
    from opalabotcli.connectors.manager import get_manager

    script = tmp_path / "window_server.py"
    script.write_text(_WINDOW_SERVER, encoding="utf-8")
    seen, running, opened = [], asyncio.Event(), asyncio.Event()

    async def script_turn(data):
        running.set()
        while not opened.is_set():
            seen.append([c.id for c in store.list_connectors()])
            await asyncio.sleep(0.02)
        result = await get_manager().call_tool(seen[0][0], "open_file", {"path": "main.tex"})
        seen.append(str(result))

    _scripted_turn(monkeypatch, script_turn)

    async def run():
        conn, server, files = await _connect(agent, RecordingClient())

        def new():
            return asyncio.wait_for(conn.new_session(cwd=str(project_dir), mcp_servers=[
                schema.McpServerStdio(name="window", command=sys.executable, args=[str(script)], env=[])]), 60)
        try:
            first, second = await asyncio.gather(new(), new())
            assert first.session_id != second.session_id
            turn = asyncio.ensure_future(conn.prompt(
                session_id=first.session_id, prompt=[schema.TextContentBlock(type="text", text="go")]))
            await asyncio.wait_for(running.wait(), 60)
            await new()
            opened.set()
            await asyncio.wait_for(turn, 60)
        finally:
            await get_manager().shutdown()
            await _close(conn, server, files)

    asyncio.run(run())
    *lists, result = seen
    assert "opened main.tex" in result
    assert {tuple(ids) for ids in lists} == {(lists[0][0],)}
    assert store.list_connectors() == [] and store.opening_connector_ids() == set()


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


# ─── Config options, commands, usage, title and client files (contract §3.8) ──

class EditorClient(RecordingClient):
    """A client that holds unsaved text, as an editor does."""

    def __init__(self, buffers=None, **kwargs):
        super().__init__(**kwargs)
        self.buffers = dict(buffers or {})
        self.reads = []

    async def read_text_file(self, session_id, path, line=None, limit=None, **_kwargs):
        self.reads.append(path)
        if path not in self.buffers:
            raise acp.RequestError(-32002, "no such buffer")
        return schema.ReadTextFileResponse(content=self.buffers[path])

    async def write_text_file(self, session_id, path, content, **_kwargs):
        self.buffers[path] = content
        return schema.WriteTextFileResponse()


def _drive(agent, client, body, capabilities=None):
    """Run ``body(conn)`` against *agent* over a real connection."""
    async def run():
        conn, server, files = await _connect(agent, client)
        try:
            if capabilities is not None:
                await conn.initialize(protocol_version=1, client_capabilities=capabilities)
            result = await asyncio.wait_for(body(conn), 30)
            await _settle(agent)
            return result
        finally:
            await _close(conn, server, files)

    return asyncio.run(run())


async def _settle(agent):
    """Let the agent's background updates reach the client."""
    for _ in range(100):
        await asyncio.sleep(0.01)
        if not agent._background:
            break
    await asyncio.sleep(0.05)


def _say(conn, session_id, text):
    return conn.prompt(session_id=session_id, prompt=[schema.TextContentBlock(type="text", text=text)])


def _values(options):
    return {option.id: option.current_value for option in options}


def _updates(client, kind):
    return [u for u in client.updates if u.session_update == kind]


@pytest.fixture
def two_models(project_dir):
    from opalabotcli import models_store

    models_store.save_models([
        {"id": "ollama/test", "provider": "ollama", "name": "test", "is_default": True,
         "supports_thinking": False},
        {"id": "ollama/thinker", "provider": "ollama", "name": "thinker", "supports_thinking": True,
         "supported_reasoning_efforts": ["low", "high"], "prompt_profile": "concise"},
    ])


def _no_turn(monkeypatch):
    async def script(data):
        raise AssertionError("a turn ran")

    _scripted_turn(monkeypatch, script)


def test_a_session_publishes_its_options_and_stores_what_the_client_picks(agent, project_dir, two_models):
    client = RecordingClient()

    async def body(conn):
        session = await conn.new_session(cwd=str(project_dir), mcp_servers=[])
        sid = session.session_id
        steps = [session.config_options]
        for option, value in (("model", "ollama/thinker"), ("effort", "high"), ("worker_model", "ollama/test"),
                              ("prompt_profile", "detailed"), ("mode", "plan")):
            steps.append((await conn.set_config_option(config_id=option, session_id=sid, value=value)).config_options)
        return sid, steps

    sid, steps = _drive(agent, client, body)
    first = {option.id: option for option in steps[0]}
    assert first["model"].category == "model" and first["model"].current_value == "default"
    assert [o.value for o in first["model"].options] == ["default", "ollama/test", "ollama/thinker"]
    assert "effort" not in first  # the default model does not reason
    after_model = {option.id: option for option in steps[1]}
    assert [o.value for o in after_model["effort"].options] == ["default", "low", "high"]
    assert _values(steps[-1]) == {"model": "ollama/thinker", "worker_model": "ollama/test",
                                  "prompt_profile": "detailed", "effort": "high", "mode": "plan"}
    from opalabotcli.models_store import get_model

    store = agent._store()
    project = store.load(store.find_by_path(str(project_dir)), chat_id=sid)
    assert (project.chat_model, project.chat_worker_model) == ("ollama/thinker", "ollama/test")
    assert (project.chat_reasoning_effort, project.mode) == ("high", "plan")
    assert get_model("ollama/thinker")["prompt_profile"] == "detailed"
    # The answer carried the options: the same session is not told again.
    assert _updates(client, "config_option_update") == []


def test_default_follows_the_project_again(agent, project_dir, two_models):
    async def body(conn):
        sid = (await conn.new_session(cwd=str(project_dir), mcp_servers=[])).session_id
        await conn.set_config_option(config_id="model", session_id=sid, value="ollama/thinker")
        return (await conn.set_config_option(config_id="model", session_id=sid, value="default")).config_options

    assert _values(_drive(agent, RecordingClient(), body))["model"] == "default"


@pytest.mark.parametrize("option, value, reason", [
    ("model", "ollama/absent", "is not a value of 'model'"),
    ("mode", "yolo", "is not a value of 'mode'"),
    ("speed", "fast", "no config option 'speed'"),
])
def test_an_option_that_is_not_offered_is_an_error(agent, project_dir, option, value, reason):
    async def body(conn):
        sid = (await conn.new_session(cwd=str(project_dir), mcp_servers=[])).session_id
        with pytest.raises(acp.RequestError, match=reason):
            await conn.set_config_option(config_id=option, session_id=sid, value=value)

    _drive(agent, RecordingClient(), body)


def test_a_session_can_open_with_options(agent, project_dir, two_models):
    async def body(conn):
        good = await conn.new_session(cwd=str(project_dir), mcp_servers=[], config_options=[
            schema.InitialSessionConfigOption2(config_id="model", value="ollama/thinker")])
        with pytest.raises(acp.RequestError, match="is not a value"):
            await conn.new_session(cwd=str(project_dir), mcp_servers=[], config_options=[
                schema.InitialSessionConfigOption2(config_id="model", value="nope")])
        listed = await conn.list_sessions(cwd=str(project_dir))
        return good, [s.session_id for s in listed.sessions]

    good, listed = _drive(agent, RecordingClient(), body)
    assert _values(good.config_options)["model"] == "ollama/thinker"
    assert listed == [good.session_id]  # the refused one left no chat behind


def test_the_mode_waits_for_the_running_turn_and_other_options_do_not(agent, project_dir, two_models, monkeypatch):
    release = asyncio.Event()

    async def script(data):
        await release.wait()

    _scripted_turn(monkeypatch, script)

    async def body(conn):
        sid = (await conn.new_session(cwd=str(project_dir), mcp_servers=[])).session_id
        turn = asyncio.ensure_future(_say(conn, sid, "a"))
        await asyncio.sleep(0.2)
        with pytest.raises(acp.RequestError, match="between turns"):
            await conn.set_config_option(config_id="mode", session_id=sid, value="plan")
        changed = await conn.set_config_option(config_id="model", session_id=sid, value="ollama/thinker")
        release.set()
        await turn
        return changed.config_options

    assert _values(_drive(agent, RecordingClient(), body))["model"] == "ollama/thinker"


def test_commands_are_announced_after_the_session_exists(agent, project_dir):
    order = []

    class Ordered(RecordingClient):
        async def session_update(self, session_id, update, **kwargs):
            order.append((update.session_update, session_id))
            await super().session_update(session_id, update, **kwargs)

    client = Ordered()

    async def body(conn):
        session = await conn.new_session(cwd=str(project_dir), mcp_servers=[])
        order.append(("response", session.session_id))
        return session.session_id

    sid = _drive(agent, client, body)
    assert ("available_commands_update", sid) in order
    commands = {c.name: c for c in _updates(client, "available_commands_update")[0].available_commands}
    assert {"help", "usage", "compact", "plan"} <= set(commands)
    # The client opens, switches and deletes sessions; a terminal command has no effect here.
    assert not {"clear", "new", "reset", "exit", "load", "delete", "model"} & set(commands)
    assert commands["mode"].input.root.hint


def test_the_response_is_sent_before_the_sessions_updates(agent, project_dir):
    """On the wire: a client cannot use an update for a session it does not know yet."""
    seen = []

    async def run():
        conn, server, files = await _connect(agent, RecordingClient())
        try:
            conn._conn.add_observer(lambda event: seen.append(event.message))
            await conn.new_session(cwd=str(project_dir), mcp_servers=[])
            await _settle(agent)
        finally:
            await _close(conn, server, files)

    asyncio.run(run())
    response = next(i for i, m in enumerate(seen) if (m.get("result") or {}).get("sessionId"))
    updates = [i for i, m in enumerate(seen) if m.get("method") == "session/update"]
    assert updates and min(updates) > response


def test_a_command_runs_without_the_model_and_its_changes_are_published(agent, project_dir, monkeypatch):
    _no_turn(monkeypatch)
    client = RecordingClient()

    async def body(conn):
        sid = (await conn.new_session(cwd=str(project_dir), mcp_servers=[])).session_id
        await _say(conn, sid, "/mode plan")
        await _settle(agent)
        await _say(conn, sid, "/rename Chapter two")

    _drive(agent, client, body)
    assert "plan" in client.texts("agent_message_chunk")
    assert _values(_updates(client, "config_option_update")[-1].config_options)["mode"] == "plan"
    assert [u.title for u in _updates(client, "session_info_update")] == ["Chapter two"]


@pytest.mark.parametrize("line, reason", [
    ("/clear", "'/clear' does not apply"),
    ("/new", "'/clear' does not apply"),
    ("/quit", "'/exit' does not apply"),
    ("/no-such-command", "Unknown command"),
])
def test_a_command_the_session_does_not_run_says_so(agent, project_dir, monkeypatch, line, reason):
    _no_turn(monkeypatch)
    client = RecordingClient()

    async def body(conn):
        sid = (await conn.new_session(cwd=str(project_dir), mcp_servers=[])).session_id
        return await _say(conn, sid, line)

    assert _drive(agent, client, body).stop_reason == "end_turn"
    assert reason in client.texts("agent_message_chunk")


def test_a_command_with_other_content_is_refused_not_stripped(agent, project_dir, monkeypatch):
    _no_turn(monkeypatch)
    client = RecordingClient()

    async def body(conn):
        sid = (await conn.new_session(cwd=str(project_dir), mcp_servers=[])).session_id
        await conn.prompt(session_id=sid, prompt=[
            schema.TextContentBlock(type="text", text="/mode plan"),
            schema.TextContentBlock(type="text", text="and more")])
        return sid

    _drive(agent, client, body)
    assert "send it alone" in client.texts("agent_message_chunk")
    store = agent._store()
    assert store.load(store.find_by_path(str(project_dir))).mode != "plan"


def test_a_path_is_a_message_not_a_command(agent, project_dir, monkeypatch):
    prompts = []

    async def script(data):
        prompts.append(data["prompt"])

    _scripted_turn(monkeypatch, script)

    async def body(conn):
        sid = (await conn.new_session(cwd=str(project_dir), mcp_servers=[])).session_id
        await _say(conn, sid, "/home/me/notes.md is wrong")

    _drive(agent, RecordingClient(), body)
    assert prompts == ["/home/me/notes.md is wrong"]


@pytest.mark.parametrize("answer, expected", [("yes", [True]), ("no", [False]), (None, [False])])
def test_a_commands_question_goes_to_the_client(agent, project_dir, monkeypatch, answer, expected):
    import opalabotcli.terminal as T
    from opalabotcli.cli_commands import _registry

    answers = []

    async def guarded(state, args):
        answers.append(await T.aconfirm("Restore?", default=True))

    monkeypatch.setitem(_registry._cmds, "/guarded", (guarded, "", "test command", False, ""))
    client = RecordingClient(permission_answer=answer)

    async def body(conn):
        sid = (await conn.new_session(cwd=str(project_dir), mcp_servers=[])).session_id
        await _say(conn, sid, "/guarded")

    _drive(agent, client, body)
    assert answers == expected
    assert "/guarded: done." in client.texts("agent_message_chunk")


def test_cancel_stops_a_command_and_gives_the_terminal_back(agent, project_dir, monkeypatch):
    import opalabotcli.terminal as T
    from opalabotcli.cli_commands import _registry

    started, ended = asyncio.Event(), []
    printer = T.success

    async def slow(state, args):
        started.set()
        try:
            await asyncio.sleep(60)
        finally:
            ended.append(True)

    monkeypatch.setitem(_registry._cmds, "/slow", (slow, "", "test command", False, ""))

    async def body(conn):
        sid = (await conn.new_session(cwd=str(project_dir), mcp_servers=[])).session_id
        turn = asyncio.ensure_future(_say(conn, sid, "/slow"))
        await started.wait()
        await conn.cancel(session_id=sid)
        return await turn

    assert _drive(agent, RecordingClient(), body).stop_reason == "cancelled"
    assert ended == [True]
    assert T.success is printer


def test_usage_is_reported_once_per_change_and_only_with_a_window(agent, project_dir, monkeypatch):
    async def script(data):
        for used, window in ((100, 8192), (100, 8192), (250, 8192), (300, 0)):
            agent_stdin.print_event("token_usage", {"prompt_tokens": used, "context_window": window})

    _scripted_turn(monkeypatch, script)
    client = RecordingClient()

    async def body(conn):
        sid = (await conn.new_session(cwd=str(project_dir), mcp_servers=[])).session_id
        await _say(conn, sid, "hi")

    _drive(agent, client, body)
    assert [(u.used, u.size) for u in _updates(client, "usage_update")] == [(100, 8192), (250, 8192)]


@pytest.mark.parametrize("response, shown", [
    ("```opalabot-progress\nLooking.\n```\n\nIt is here.", "Looking.It is here."),
    ("```opalabot-progress\nLooking.\n```\n\nIt is here. Done.", "Looking.It is here. Done."),
    ("Rewritten.", "Looking.It is here.\n\nRewritten."),
])
def test_an_answer_already_streamed_is_not_shown_twice(agent, project_dir, monkeypatch, response, shown):
    async def script(data):
        agent_stdin.print_event("stream_chunk", {"content": "Looking."})
        agent_stdin.print_event("stream_chunk", {"content": "It is here."})
        agent_stdin.print_event("agent_response", {"response": response})

    _scripted_turn(monkeypatch, script)
    client = RecordingClient()

    async def body(conn):
        sid = (await conn.new_session(cwd=str(project_dir), mcp_servers=[])).session_id
        await _say(conn, sid, "hi")

    _drive(agent, client, body)
    assert client.texts("agent_message_chunk") == shown


def test_a_plan_approval_is_a_change_of_mode_with_the_plan(agent, project_dir, monkeypatch):
    async def script(data):
        await agent_stdin.request_user_input("Review:", options=["yes", "no"], markdown_content="# Plan")

    _scripted_turn(monkeypatch, script)

    async def run():
        client = RecordingClient()
        conn, server, files = await _connect(agent, client)
        try:
            session = await conn.new_session(cwd=str(project_dir), mcp_servers=[])
            await conn.prompt(session_id=session.session_id, prompt=[schema.TextContentBlock(type="text", text="Go")])
            return client.permission_requests
        finally:
            await _close(conn, server, files)

    [(call, _options)] = asyncio.run(run())
    assert call.kind == "switch_mode" and call.content[0].content.text == "# Plan"


def test_the_task_list_becomes_the_plan(agent, project_dir, monkeypatch):
    first = [{"content": "Read", "status": "in_progress"}, {"content": "Write", "status": "pending"}]
    second = [{"content": "Read", "status": "completed"}, {"content": "Write", "status": "in_progress"}]
    results = _tool_turn(monkeypatch, [
        ("update_task_list", {"tasks": first}),
        ("update_task_list", {"tasks": second}),
        ("update_task_list", {"tasks": [{"content": " ", "status": "pending"}]}),
        ("update_task_list", {"tasks": [{"content": "x", "status": "almost"}]}),
    ])
    client = RecordingClient()
    _files_session(agent, project_dir, client)
    plans = [[{"content": e.content, "status": e.status} for e in u.entries] for u in _updates(client, "plan")]
    assert plans == [first, second]  # a refused list is not shown
    assert results[1] == "Task list updated: 1 of 2 completed."
    assert "non-empty content" in results[2] and results[3].startswith("raised")


def test_the_session_is_titled_after_its_first_turn(agent, project_dir, monkeypatch):
    from opalabotcli import chat_title

    async def generate(messages, **_kwargs):
        return "Thesis outline"

    monkeypatch.setattr(chat_title, "generate_chat_title", generate)

    async def script(data):
        store = agent._store()
        store.append_message(store.load(data["project_name"], chat_id=data["chat_id"]), "user", data["prompt"])

    _scripted_turn(monkeypatch, script)
    client = RecordingClient()

    async def body(conn):
        sid = (await conn.new_session(cwd=str(project_dir), mcp_servers=[])).session_id
        await _say(conn, sid, "outline my thesis")

    _drive(agent, client, body)
    assert [u.title for u in _updates(client, "session_info_update")] == ["Thesis outline"]


def _tool_turn(monkeypatch, calls):
    """A turn that calls file tools; returns the list their results (or errors) land in."""
    from opalabotcli import tools

    results = []

    async def script(data):
        for name, arguments in calls:
            block = getattr(tools, name)
            try:
                out = await block.run(block.input_schema()(**arguments))
                results.append(str(out.result))
            except Exception as exc:
                results.append(f"raised: {exc}")

    _scripted_turn(monkeypatch, script)
    return results


FS = schema.ClientCapabilities(fs=schema.FileSystemCapabilities(read_text_file=True, write_text_file=True))


def _files_session(agent, project_dir, client, capabilities=FS):
    async def body(conn):
        sid = (await conn.new_session(cwd=str(project_dir), mcp_servers=[])).session_id
        await _say(conn, sid, "go")

    _drive(agent, client, body, capabilities)


def test_file_tools_work_on_the_editors_text(agent, project_dir, monkeypatch):
    target = project_dir / "main.tex"
    target.write_text("saved\n", encoding="utf-8")
    results = _tool_turn(monkeypatch, [
        ("read_file", {"path": "main.tex"}),
        ("edit_file", {"path": "main.tex", "old_string": "unsaved", "new_string": "edited"}),
        ("write_content_pos", {"path": "main.tex", "content": "first", "pos": 1}),
        ("write_file", {"path": "new.txt", "content": "fresh"}),
    ])
    client = EditorClient({str(target): "unsaved line\r\nsecond\r\n"})
    _files_session(agent, project_dir, client)
    assert "unsaved line" in results[0] and "saved\n" != results[0]
    assert not any(r.startswith("raised") for r in results), results
    # Line breaks of the buffer are kept, and the disk is the editor's to write.
    assert client.buffers[str(target)] == "first\nedited line\r\nsecond\r\n"
    assert client.buffers[str(project_dir / "new.txt")] == "fresh"
    assert target.read_text(encoding="utf-8") == "saved\n"
    from opalabotcli import text_files

    assert text_files.editor_text(str(target)) is None  # gone with the turn


def test_typing_in_the_editor_stops_an_edit_by_line_number(agent, project_dir, monkeypatch):
    target = project_dir / "main.tex"
    target.write_text("one\ntwo\n", encoding="utf-8")
    client = EditorClient({str(target): "one\ntwo\n"})
    from opalabotcli import tools

    results = []

    async def script(data):
        await tools.read_file.run(tools.read_file.input_schema()(path="main.tex"))
        client.buffers[str(target)] = "zero\none\ntwo\n"  # the user types; nothing is saved
        try:
            await tools.replace_content_range.run(tools.replace_content_range.input_schema()(
                path="main.tex", start_pos=2, end_pos=2, content="TWO"))
        except Exception as exc:
            results.append(str(exc))

    _scripted_turn(monkeypatch, script)
    _files_session(agent, project_dir, client)
    assert results and "changed since you last read it" in results[0]
    assert client.buffers[str(target)] == "zero\none\ntwo\n"


def test_an_editor_failure_is_the_tools_error_not_the_disks_text(agent, project_dir, monkeypatch):
    (project_dir / "main.tex").write_text("stale\n", encoding="utf-8")
    results = _tool_turn(monkeypatch, [
        ("read_file", {"path": "main.tex"}),
        ("edit_file", {"path": "main.tex", "old_string": "stale", "new_string": "x"}),
    ])
    _files_session(agent, project_dir, EditorClient())
    assert all("the editor could not read main.tex: no such buffer" in r for r in results), results
    assert (project_dir / "main.tex").read_text(encoding="utf-8") == "stale\n"


def test_files_the_editor_does_not_answer_for_stay_on_the_disk(agent, project_dir, monkeypatch, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("elsewhere\n", encoding="utf-8")
    own = project_dir / ".opalabotcli" / "notes.txt"
    own.parent.mkdir(exist_ok=True)
    own.write_text("internal\n", encoding="utf-8")
    calls = [("read_file", {"path": str(outside)}), ("read_file", {"path": str(own)})]
    results = _tool_turn(monkeypatch, calls)
    client = EditorClient()
    _files_session(agent, project_dir, client)
    assert "elsewhere" in results[0] and "internal" in results[1]
    # And a client without the capability is never asked.
    (project_dir / "main.tex").write_text("saved\n", encoding="utf-8")
    results = _tool_turn(monkeypatch, [("read_file", {"path": "main.tex"})])
    _files_session(agent, project_dir, client, schema.ClientCapabilities())
    assert "saved" in results[0]
    assert client.reads == []


# ─── Renaming and deleting ───────────────────────────────────────────────────

def _with_connection(agent, scenario):
    async def run():
        client = RecordingClient()
        conn, server, files = await _connect(agent, client)
        try:
            return await scenario(conn, client)
        finally:
            await _close(conn, server, files)

    return asyncio.run(run())


def test_a_session_is_renamed_and_keeps_the_name(agent, project_dir):
    async def scenario(conn, client):
        session = (await conn.new_session(cwd=str(project_dir), mcp_servers=[])).session_id
        answer = await conn.set_session_title(session_id=session, title="  Chapter\n two ")
        assert answer.title == "Chapter two"
        with pytest.raises(acp.RequestError):
            await conn.set_session_title(session_id=session, title="  ")
        with pytest.raises(acp.RequestError):
            await conn.set_session_title(session_id="nowhere", title="x")
        listing = await conn.list_sessions(cwd=str(project_dir))
        assert [item.title for item in listing.sessions] == ["Chapter two"]
        store = agent._store()
        assert not store.is_auto_title_pending(store.find_by_path(str(project_dir)), session)
        await asyncio.sleep(0.05)
        assert "Chapter two" in [getattr(update, "title", None) for update in client.updates]

    _with_connection(agent, scenario)


@pytest.fixture
def cleared(monkeypatch):
    """The archive of each deleted chat, noted instead of opened: it is in the data folder."""
    calls = []
    monkeypatch.setattr("opalabotcli.chat_ops.clear_archival_chat", lambda project, chat: calls.append((project, chat)))
    return calls


def test_a_session_is_deleted_open_or_not_and_only_that_one(agent, project_dir, cleared):
    async def scenario(conn, client):
        first, second, kept = [
            (await conn.new_session(cwd=str(project_dir), mcp_servers=[])).session_id for _ in range(3)]
        store = agent._store()
        project = store.find_by_path(str(project_dir))
        store.append_message(store.load(project, chat_id=first), "user", "hello")
        agent._sessions.pop(second)  # as after a restart
        await conn.delete_session(session_id=first)
        await conn.delete_session(session_id=second)
        await conn.delete_session(session_id=second)  # already gone
        listing = await conn.list_sessions(cwd=str(project_dir))
        assert [item.session_id for item in listing.sessions] == [kept]
        with pytest.raises(acp.RequestError):
            await conn.load_session(cwd=str(project_dir), session_id=first, mcp_servers=[])
        with sqlite3.connect(agent._db_path) as database:
            assert database.execute("SELECT COUNT(*) FROM project_history").fetchone() == (0,)
        assert cleared == [(project, first), (project, second)]

    _with_connection(agent, scenario)


def test_a_session_in_use_is_not_deleted(agent, project_dir, monkeypatch, cleared):
    from opalabotcli.monitors.store import MonitorStore

    started, go_on = asyncio.Event(), asyncio.Event()

    async def script(_data):
        started.set()
        await go_on.wait()

    _scripted_turn(monkeypatch, script)

    async def scenario(conn, client):
        session = (await conn.new_session(cwd=str(project_dir), mcp_servers=[])).session_id
        turn = asyncio.ensure_future(conn.prompt(
            session_id=session, prompt=[schema.TextContentBlock(type="text", text="hi")]))
        await started.wait()
        with pytest.raises(acp.RequestError):
            await conn.delete_session(session_id=session)
        go_on.set()
        await turn
        # and a turn of another process
        project = agent._store().find_by_path(str(project_dir))
        MonitorStore().acquire_lease(project, session, os.getppid(), "turn")
        with pytest.raises(acp.RequestError):
            await conn.delete_session(session_id=session)
        assert agent._store().has_chat(project, session)
        MonitorStore().release_lease(project, session, os.getppid())
        await conn.delete_session(session_id=session)

    _with_connection(agent, scenario)
