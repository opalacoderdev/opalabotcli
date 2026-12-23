"""The REPL opens its prompt before the agent stack is loaded (PROJECT_DESIGN 2.20.8).

The agent stack -- LiteLLM above all -- takes seconds to import, so a worker
thread imports it while the prompt is open. Two threads importing the same
modules can deadlock on the import locks or hand one of them a half-initialised
module, so the prompt must import nothing new while the loader runs. That is
checked in a fresh interpreter, where nothing of the stack is loaded yet.
"""

import asyncio
import json
import subprocess
import sys
import textwrap

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

import opalabotcli.terminal as T
from opalabotcli import cli, cli_render, turn_markers
from opalabotcli.cli_commands import REPLState
from opalabotcli.project import ProjectStore

_PROBE = textwrap.dedent(
    """
    import asyncio, json, os, sys
    from prompt_toolkit.application import create_app_session
    from prompt_toolkit.document import Document
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    from opalabotcli import cli, cli_render
    from opalabotcli.cli_commands import REPLState
    from opalabotcli.project import ProjectStore

    root = sys.argv[1]
    store = ProjectStore(db_path=os.path.join(root, "s.db"))
    project = store.create(name="p", mode="auto", model="m", project_name="P", project_path=root)
    state = REPLState(project, store, renderer=cli_render.TerminalEventRenderer())
    args = type("Args", (), {"db": os.path.join(root, "s.db")})()

    class NeverReady:
        ready = False

    async def scenario(repl):
        before = set(sys.modules)
        repl.loader = NeverReady()
        buffer = repl.prompt.session.default_buffer
        for text in ("", "hello", "!git status", "/he", "@"):
            buffer.document = Document(text)
            repl.toolbar()
            repl._prompt_message()
            list(buffer.completer.get_completions(buffer.document, None))
        repl._commands()
        repl.cycle_mode()
        return sorted(set(sys.modules) - before)

    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        repl = cli.InteractiveRepl(state, args)
        new = asyncio.run(scenario(repl))
    print(json.dumps({"stack_loaded": "litellm" in sys.modules, "new": new}))
    """
)


def test_the_open_prompt_imports_nothing_while_the_stack_loads(tmp_path):
    result = subprocess.run(
        [sys.executable, "-c", _PROBE, str(tmp_path)],
        capture_output=True, text=True, timeout=120,
        env={**__import__("os").environ, "OPALABOTCLI_HOME": str(tmp_path / "home")},
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout.strip().splitlines()[-1])
    # The prompt itself does not need the stack...
    assert report["stack_loaded"] is False
    # ...and imports nothing the loader thread could be importing at the same time.
    assert report["new"] == []


def test_the_loader_imports_the_stack_in_a_thread():
    loader = cli.AgentStackLoader()
    loader.MODULES = ("json",)
    asyncio.run(loader.start().wait())
    assert loader.ready


def test_a_failed_load_is_reported_to_whoever_waits():
    loader = cli.AgentStackLoader()
    loader.MODULES = ("opalabot.no_such_module",)
    with pytest.raises(ModuleNotFoundError):
        asyncio.run(loader.start().wait())
    assert not loader.ready


@pytest.fixture
def repl(tmp_path, monkeypatch):
    monkeypatch.setenv("OPALABOTCLI_HOME", str(tmp_path / "home"))
    store = ProjectStore(db_path=str(tmp_path / "s.db"))
    project = store.create(name="p", mode="auto", model="m", project_name="P", project_path=str(tmp_path))
    state = REPLState(project, store, renderer=cli_render.TerminalEventRenderer())
    args = type("Args", (), {"db": str(tmp_path / "s.db")})()
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        yield cli.InteractiveRepl(state, args)


class _Pending:
    ready = False


def test_the_status_line_says_the_agent_is_loading(repl):
    repl.loader = _Pending()
    text = "".join(part for _style, part in repl.toolbar())
    assert "loading the agent" in text or "carregando o agente" in text


def test_the_mode_waits_for_the_agent(repl):
    repl.loader = _Pending()
    repl.cycle_mode()
    assert repl.state.project.mode == "auto"


#: `/exit` and Enter, as the terminal sends them.
EXIT_LINE = "/exit\r"


def test_the_first_line_waits_for_the_load_then_attaches(repl, monkeypatch):
    from opalabotcli import agent_stdin

    attached = []
    monkeypatch.setattr(cli, "attach_agent_stack", lambda state: attached.append(state))
    # `detach` hands the keyboard back to the terminal transport; `repl_loop`
    # then uninstalls it. Without that step here, later tests would inherit it.
    monkeypatch.setattr(agent_stdin, "_input_transport", agent_stdin._input_transport)
    loader = cli.AgentStackLoader()
    loader.MODULES = ("json",)
    repl.loader = loader.start()
    try:
        asyncio.run(repl.attach())
        asyncio.run(repl.attach())  # once
        assert attached == [repl.state] and repl.attached
    finally:
        repl.detach()


def test_exit_needs_no_agent(tmp_path, monkeypatch):
    monkeypatch.setenv("OPALABOTCLI_HOME", str(tmp_path / "home"))
    store = ProjectStore(db_path=str(tmp_path / "s.db"))
    project = store.create(name="p", mode="auto", model="m", project_name="P", project_path=str(tmp_path))
    state = REPLState(project, store, renderer=cli_render.TerminalEventRenderer())
    args = type("Args", (), {"db": str(tmp_path / "s.db")})()
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        repl = cli.InteractiveRepl(state, args)
        repl.loader = _Pending()

        async def never_attach():
            raise AssertionError("the agent was loaded only to exit")

        monkeypatch.setattr(repl, "attach", never_attach)
        pipe.send_text(EXIT_LINE)
        asyncio.run(asyncio.wait_for(repl.run(), 10))
    assert not repl.attached


def test_agent_stdin_still_exports_the_turn_markers():
    from opalabotcli import agent_stdin

    assert agent_stdin.TURN_MARKERS is turn_markers.TURN_MARKERS
    assert agent_stdin.unfinished_turn_content is turn_markers.unfinished_turn_content
