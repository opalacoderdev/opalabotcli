"""The main agent registers and connects MCP servers itself (PROJECT_DESIGN 2.25.1).

Same rules as the catalog tools (tests/test_catalog_agent_tools.py): the agent
never receives or returns a secret (it is asked in a `secret` request), every
change asks the user even in `auto`, plan mode refuses, and a definition is
validated before anything is asked. Plus two rules of their own: the agent cannot
change a connector's approval policy, and cannot repoint an existing connector.
"""

import asyncio
import json
import sys

import pytest

from opalabotcli.connectors import admin_tools, store
from opalabotcli.connectors.manager import get_manager
from opalabotcli.project import ProjectStore

SECRET = "ghp_test_0123456789abcdef"


@pytest.fixture
def env(tmp_path, monkeypatch):
    import opalabotcli.agent_stdin as agent_stdin
    import opalabotcli.tools as tools_module

    monkeypatch.setenv("OPALABOTCLI_HOME", str(tmp_path / "home"))
    store_ = ProjectStore(db_path=str(tmp_path / "s.db"))
    project = store_.create(name="p", mode="auto", model="", project_name="P", project_path=str(tmp_path))
    store_.create_chat("p", "c1", "Chat 1")
    project.current_chat_id = "c1"

    record = {"requests": [], "answers": []}

    async def fake_request_user_input(prompt, **kwargs):
        record["requests"].append((kwargs.get("input_type", "confirm"), prompt))
        return record["answers"].pop(0) if record["answers"] else "yes"

    monkeypatch.setattr(agent_stdin, "request_user_input", fake_request_user_input)
    monkeypatch.setattr(agent_stdin, "unattended_turn", lambda: None)
    monkeypatch.setattr(tools_module, "_PROJECT_SESSION", project)
    monkeypatch.setattr(tools_module, "_PROJECT_STORE", store_)
    tools_module._DENIED_TOOLS.clear()
    read_tools, change_tools = admin_tools.build_connector_admin_tools()
    record.update(tools={t.name: t for t in [*read_tools, *change_tools]}, project=project)
    return record


def call(env, tool_name, **arguments):
    tool = env["tools"][tool_name]
    output = asyncio.run(tool.run(tool.input_schema()(**arguments)))
    return str(output.result)


def test_a_bearer_connector_asks_first_then_reads_the_token_in_a_secret_field(env):
    env["answers"] = ["yes", SECRET]
    result = call(env, "add_connector", connector_id="api", url="https://example.com/mcp", auth="bearer")

    assert [kind for kind, _ in env["requests"]] == ["confirm", "secret"]
    connector = store.get_connector("api")
    assert connector.bearer_token == SECRET
    assert connector.approval == "always"
    assert SECRET not in result
    assert SECRET not in call(env, "list_connectors")


def test_no_tool_takes_a_secret_as_an_argument(env):
    for tool in env["tools"].values():
        fields = tool.input_schema().model_json_schema().get("properties", {})
        for name in fields:
            assert not any(word in name for word in ("token", "password", "bearer")) or name.startswith("secret_"), (
                tool.name, name,
            )


def test_a_refused_change_stores_nothing_and_asks_no_secret(env):
    env["answers"] = ["no"]
    result = call(env, "add_connector", connector_id="api", url="https://example.com/mcp", auth="bearer")
    assert "denied" in result.lower() or "blocked" in result.lower()
    assert [kind for kind, _ in env["requests"]] == ["confirm"]
    assert store.list_connectors() == []


def test_an_invalid_definition_is_refused_before_anything_is_asked(env):
    with pytest.raises(Exception, match="(?i)https|tls|loopback|http"):
        call(env, "add_connector", connector_id="api", url="http://example.com/mcp")
    assert env["requests"] == []


def test_a_stdio_server_shows_the_exact_command_line_it_will_run(env):
    env["answers"] = ["yes", SECRET]
    call(env, "add_connector", connector_id="fs", transport="stdio", command="npx",
         args=["-y", "some-server", "C:\\notes"], secret_env="API_KEY")
    kind, question = env["requests"][0]
    assert kind == "confirm" and "npx -y some-server C:\\notes" in question
    connector = store.get_connector("fs")
    assert connector.env == {"API_KEY": SECRET}
    assert connector.approval == "always"


def test_plan_mode_refuses_every_change(env):
    store.create_connector({"id": "a", "name": "A", "url": "https://example.com/mcp"})
    env["project"].mode = "plan"
    for name, args in [
        ("add_connector", dict(connector_id="b", url="https://example.com/mcp")),
        ("add_connector_preset", dict(preset="fetch")),
        ("connect_connector", dict(connector_id="a")),
        ("remove_connector", dict(connector_id="a")),
    ]:
        result = call(env, name, **args)
        assert "[BLOCKED]" in result and "create_plan" in result, name
        env["requests"].clear()
    assert [c.id for c in store.list_connectors()] == ["a"]


def test_the_agent_cannot_change_the_approval_policy_or_the_address(env):
    store.create_connector({"id": "a", "name": "A", "url": "https://example.com/mcp"})
    fields = env["tools"]["update_connector"].input_schema().model_json_schema()["properties"]
    assert not {"approval", "url", "auth", "command", "args"} & set(fields)
    with pytest.raises(Exception):
        call(env, "update_connector", connector_id="a", approval="mode")


def test_a_preset_asks_for_its_secret_and_takes_plain_values_as_arguments(env):
    env["answers"] = ["yes", SECRET]
    call(env, "add_connector_preset", preset="github")
    assert [kind for kind, _ in env["requests"]] == ["confirm", "secret"]
    assert store.get_connector("github").bearer_token == SECRET

    env["requests"].clear()
    env["answers"] = ["yes"]
    call(env, "add_connector_preset", preset="filesystem", values="folder=C:\\notes")
    assert store.get_connector("files").args[-1] == "C:\\notes"

    with pytest.raises(Exception, match="(?i)secret"):
        call(env, "add_connector_preset", preset="github", connector_id="g2", values=f"bearer={SECRET}")


def test_update_limits_the_tools_to_names_the_server_listed(env):
    store.create_connector({"id": "a", "name": "A", "url": "https://example.com/mcp"})
    with pytest.raises(Exception, match="(?i)connect_connector first"):
        call(env, "update_connector", connector_id="a", tools="x")
    store.save_catalog("a", [{"name": "x", "description": "d", "input_schema": {"type": "object"}},
                             {"name": "y", "description": "d", "input_schema": {"type": "object"}}])
    with pytest.raises(Exception, match="(?i)unknown tools"):
        call(env, "update_connector", connector_id="a", tools="z")
    call(env, "update_connector", connector_id="a", tools="x")
    assert store.get_connector("a").enabled_tools == ["x"]
    call(env, "update_connector", connector_id="a", tools="all")
    assert store.get_connector("a").enabled_tools is None


def test_remove_deletes_the_connector(env):
    store.create_connector({"id": "a", "name": "A", "url": "https://example.com/mcp"})
    call(env, "remove_connector", connector_id="a")
    assert store.list_connectors() == []


def test_connecting_a_real_stdio_server_lists_its_tools(env, tmp_path):
    server = tmp_path / "server.py"
    server.write_text(
        "from mcp.server.mcpserver import MCPServer\n"
        "app = MCPServer('t')\n"
        "@app.tool()\n"
        "def ping() -> str:\n    return 'pong'\n"
        "app.run('stdio')\n",
        encoding="utf-8",
    )
    env["answers"] = ["yes", "yes"]

    async def scenario():
        # One loop: the connection manager belongs to the running loop.
        async def run(name, **arguments):
            tool = env["tools"][name]
            return str((await tool.run(tool.input_schema()(**arguments))).result)

        await run("add_connector", connector_id="t", transport="stdio", command=sys.executable, args=[str(server)])
        result = await run("connect_connector", connector_id="t")
        listing = await run("list_connectors", connector_id="t")
        await get_manager().disconnect("t")
        return result, listing

    result, listing = asyncio.run(scenario())
    assert "Connected to 't': 1 tools" in result, result
    assert "ping" in listing
    assert json.loads(json.dumps(store.get_connector("t").tools))[0]["name"] == "ping"
