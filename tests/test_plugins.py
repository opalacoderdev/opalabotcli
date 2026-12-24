"""Plugins in Claude Code's layout: hooks, MCP servers and skills (PROJECT_DESIGN 2.28.1)."""
import asyncio
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from opalabotcli import agent_plugins as plugins
from opalabotcli import cli_plugins, hooks, skills
from opalabotcli.connectors import agent_tools, manager, plugin_servers, store
from opalabotcli.skill_invocation import invocable_skills, resolve_skill_invocation

SERVER = """
import os, sys
from mcp.server.mcpserver import MCPServer
server = MCPServer("window", instructions="Call where first.")

@server.tool()
def where() -> str:
    "Where it runs"
    return "|".join([os.getcwd(), os.environ["CLAUDE_PROJECT_DIR"], os.environ["CLAUDE_PLUGIN_ROOT"], *sys.argv[1:]])

server.run()
"""


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("OPALABOTCLI_HOME", str(folder))
    monkeypatch.setattr(store, "get_opalabot_home", lambda: str(folder))
    for remembered in (plugins._reported, plugin_servers._reported, plugin_servers._gave_up):
        remembered.clear()
    yield folder
    store.set_plugin_connectors([])


@pytest.fixture
def source(tmp_path):
    """Writes a plugin's folder; every part is optional."""
    def write(name="demo", *, manifest=None, events=None, servers=None, skill=None, files=None):
        root = tmp_path / "src" / name
        parts = {
            ".claude-plugin/plugin.json": {"name": name, "version": "1.0", **(manifest or {})},
            "hooks/hooks.json": events and {"hooks": events},
            ".mcp.json": servers and {"mcpServers": servers},
        }
        texts = {path: json.dumps(data) for path, data in parts.items() if data}
        if skill:
            texts["skills/greet/SKILL.md"] = f"---\nname: greet\ndescription: Greets\n---\n{skill}"
        for path, text in {**texts, **(files or {})}.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
        return str(root)

    return write


def _hook(code):
    return [{"hooks": [{"type": "command", "command": sys.executable, "args": ["-c", code, "${CLAUDE_PLUGIN_ROOT}/x"]}]}]


def test_a_plugins_hooks_run_after_the_users_with_its_folder(home, source, tmp_path):
    plugins.install(source(events={"Stop": _hook("import os,sys; print(sys.argv[1], os.path.isdir(os.environ['CLAUDE_PLUGIN_DATA']))")}))
    (home / "hooks.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"command": "echo mine"}]}]}}))

    def run():
        return asyncio.run(hooks.run_hooks("Stop", "", {}, cwd=str(tmp_path)))

    mine, theirs = run()
    assert mine.output == "mine"
    assert theirs.output == f"{home / 'plugins' / 'demo' / 'x'} True"
    assert theirs.command.startswith("plugin demo: ")
    plugins.set_enabled("demo", False)
    assert [r.output for r in run()] == ["mine"]


def test_its_skills_are_active_everywhere_under_its_name(home, source, tmp_path):
    plugins.install(source(skill="Run ${CLAUDE_PLUGIN_ROOT}/hi.sh for $ARGUMENTS"))
    project = str(tmp_path)
    [skill] = [s for s in invocable_skills(project) if s["plugin"]]
    assert skill["name"] == "demo:greet"
    assert skills.find_skill_dir("demo:greet", project) == skill["dir"]
    invocation = resolve_skill_invocation(project, "/demo:greet Ana")
    assert f"Run {home / 'plugins' / 'demo'}/hi.sh for Ana" in invocation.prompt
    plugins.set_enabled("demo", False)
    assert resolve_skill_invocation(project, "/demo:greet Ana") is None


def test_its_servers_reach_every_model_with_the_project_and_plugin_folders(home, source, tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_WORD", "from-env")
    plugins.install(source(
        servers={"window": {"command": sys.executable,
                            "args": ["${CLAUDE_PLUGIN_ROOT}/server.py", "${DEMO_WORD}", "${DEMO_MISSING:-fallback}"]}},
        files={"server.py": SERVER},
    ))
    project = tmp_path / "project"
    project.mkdir()
    reports = []

    async def turn():
        await plugin_servers.sync(str(project), reports.append)
        [connector] = store.plugin_connectors()
        tools = agent_tools.build_connector_tools(registered=False)
        prompt = agent_tools.connectors_prompt_block(registered=False)
        result = await manager.get_manager().call_tool(connector.id, "where", {})
        bridge = manager.get_manager()._bridges[connector.id]
        await plugin_servers.sync(str(project), reports.append)
        kept = manager.get_manager()._bridges[connector.id] is bridge and bool(store.plugin_connectors()[0].tools)
        with pytest.raises(store.ConnectorError, match="/plugins"):
            store.delete_connector(connector.id)
        plugins.set_enabled("demo", False)
        await plugin_servers.sync(str(project), reports.append)
        state = manager.get_manager().state(connector.id)["status"]
        return connector, [t.name for t in tools], prompt, result.text(), kept, state

    connector, names, prompt, text, kept, state = asyncio.run(turn())
    assert reports == []
    assert connector.id == "demo-window" and connector.approval == "always"
    assert names == ["mcp__demo-window__where"]
    assert "from the plugin demo" in prompt and "> Call where first." in prompt
    assert text == "|".join([str(project), str(project), str(home / "plugins" / "demo"), "from-env", "fallback"])
    assert kept, "an open server is not started again at every turn"
    assert state == "disconnected" and store.plugin_connectors() == []
    assert not os.path.exists(store.connectors_path())


def test_a_server_that_cannot_start_is_reported_once_and_the_others_work(source, tmp_path):
    plugins.install(source(servers={
        "gone": {"command": "no-such-program-here"}, "unset": {"command": "x", "args": ["${DEMO_UNSET}"]},
        "old": {"type": "sse", "url": "https://example.com/sse"},
    }))
    reports = []

    async def turns():
        for _ in range(2):
            await plugin_servers.sync(str(tmp_path), reports.append)

    asyncio.run(turns())
    assert len(reports) == 3
    text = "\n".join(reports)
    assert "DEMO_UNSET" in text and "'sse'" in text and "no-such-program-here" in text
    assert agent_tools.build_connector_tools(registered=False) == []


def test_a_server_the_session_already_has_is_not_opened_twice(source, tmp_path):
    plugins.install(source(servers={"window": {"command": "win-mcp", "args": ["a"]}}))
    session = store.Connector(id="s", name="s", transport="stdio", command="win-mcp", args=["a"])
    reports = []

    async def turn():
        with store.use_session_connectors([session]):
            await plugin_servers.sync(str(tmp_path), reports.append)

    asyncio.run(turn())
    assert reports == [] and store.plugin_connectors() == []


def test_the_manifest_adds_places_and_what_is_not_used_is_named(source):
    plugin = plugins.read_plugin(source(
        manifest={"skills": "./more", "hooks": {"PreToolUse": [], "Stop": _hook("0")},
                  "mcpServers": {"b": {"command": "b"}}, "dependencies": ["x"]},
        servers={"a": {"command": "a"}}, skill="hi",
        files={"more/extra/SKILL.md": "---\nname: extra\n---\nx", "agents/r.md": "x"},
    ))
    assert sorted(plugin.servers) == ["a", "b"] and list(plugin.hooks) == ["Stop"]
    assert [os.path.basename(d) for d in plugin.skill_dirs] == ["greet", "extra"]
    assert plugin.unused == ["PreToolUse hooks", "agents", "dependencies"]


@pytest.mark.parametrize("kwargs, message", [
    ({"manifest": {"hooks": "./../../outside.json"}}, "outside the plugin"),
    ({"manifest": {"hooks": "hooks.json"}}, "must start with"),
    ({"manifest": {"name": "a b"}}, "not a valid plugin name"),
    ({"servers": {"a": {"command": "x", "args": ["${user_config.key}"]}}}, "user_config"),
    ({"events": {"Stop": [{"hooks": [{"command": "x", "async": True}]}]}}, "'async' is not supported"),
    ({}, "no hooks, MCP servers or skills"),
])
def test_what_cannot_be_honoured_is_refused_at_installation(source, tmp_path, kwargs, message):
    (tmp_path / "outside.json").write_text("{}")
    with pytest.raises(plugins.PluginError, match=message):
        plugins.install(source(**kwargs))
    assert plugins.installed() == ([], {})


def test_installing_again_replaces_the_files_and_keeps_the_choices(home, source):
    plugins.install(source(skill="one", files={"old.txt": "x"}))
    plugins.set_approval("demo", "mode")
    os.remove(os.path.join(source(skill="two"), "old.txt"))
    plugins.install(source(skill="two"))
    [plugin] = plugins.active()
    assert plugin.approval == "mode"
    assert sorted(os.listdir(home / "plugins")) == ["demo"]
    assert not (home / "plugins" / "demo" / "old.txt").exists()
    with pytest.raises(plugins.PluginError, match="another folder"):
        plugins.install(plugin.dir)


def test_a_plugin_broken_after_installation_is_reported_once_and_not_used(home, source):
    plugins.install(source(skill="hi"))
    (home / "plugins" / "demo" / ".mcp.json").write_text("{nope")
    reports = []
    plugins.report_broken(reports.append)
    plugins.report_broken(reports.append)
    assert len(reports) == 1 and ".mcp.json" in reports[0]
    assert plugins.active() == []


def test_the_shell_command_shows_what_runs_and_needs_consent(source, capsys, monkeypatch):
    folder = source(events={"Stop": _hook("0")}, servers={"w": {"command": "win-mcp", "args": ["--x"]}})
    monkeypatch.setattr(sys, "stdin", open(os.devnull))
    assert cli_plugins.main(["install", folder]) == 1
    shown = capsys.readouterr().out
    assert "win-mcp --x" in shown and "on Stop runs" in shown and plugins.installed() == ([], {})
    assert cli_plugins.main(["install", folder, "--yes", "--approval", "mode"]) == 0
    capsys.readouterr()
    assert cli_plugins.main(["list", "--json"]) == 0
    [entry] = json.loads(capsys.readouterr().out)["plugins"]
    assert entry["name"] == "demo" and entry["approval"] == "mode" and entry["hooks"] == ["Stop"]
    assert cli_plugins.main(["remove", "demo"]) == 0
    assert cli_plugins.main(["remove", "../home"]) == 1
