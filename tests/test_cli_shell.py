"""`!command` in the REPL, and the terminal's status signals (PROJECT_DESIGN 2.20.7).

The shell commands run for real, in the shell the REPL uses on this platform
(PowerShell on Windows, ``$SHELL`` elsewhere): ``echo`` and ``exit <n>`` mean
the same in both.
"""

import asyncio
import io

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.document import Document
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

import opalabotcli.terminal as T
from opalabotcli import cli, cli_input, cli_render, cli_shell
from opalabotcli.cli_commands import REPLState
from opalabotcli.project import ProjectStore


@pytest.fixture
def console(monkeypatch):
    buffer = io.StringIO()
    monkeypatch.setattr(T, "console", Console(file=buffer, width=200, no_color=True, highlight=False))
    return buffer


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("OPALABOTCLI_HOME", str(tmp_path / "home"))
    store = ProjectStore(db_path=str(tmp_path / "s.db"))
    project = store.create(name="p", mode="auto", model="m", project_name="P", project_path=str(tmp_path))
    store.create_chat("p", "c1", "Chat 1")
    project.current_chat_id = "c1"
    return REPLState(project, store, renderer=cli_render.TerminalEventRenderer())


# ── running the command ──────────────────────────────────────────────────────


def test_a_command_streams_its_output_and_reports_its_exit_code(tmp_path):
    written = []
    run = cli_shell.run_shell_command("echo shell-says-hi", str(tmp_path), write=written.append)
    assert run.exit_code == 0
    assert "shell-says-hi" in run.output
    assert "".join(written) == run.output


def test_a_failing_command_keeps_its_exit_code(tmp_path):
    run = cli_shell.run_shell_command("exit 3", str(tmp_path), write=lambda text: None)
    assert run.exit_code == 3


def test_a_command_runs_in_the_project_folder(tmp_path):
    (tmp_path / "marker-file.txt").write_text("x")
    command = "Get-ChildItem -Name" if cli_shell.os.name == "nt" else "ls"
    run = cli_shell.run_shell_command(command, str(tmp_path), write=lambda text: None)
    assert "marker-file.txt" in run.output


def test_the_bang_runs_the_command_and_starts_no_turn(state, console):
    turns = []

    async def start_turn(prompt, resume=False):
        turns.append(prompt)

    asyncio.run(cli._dispatch_line(state, "!echo from-the-shell", None, start_turn))

    assert turns == []
    assert "from-the-shell" in console.getvalue()
    assert [run.command for run in state.shell_context] == ["echo from-the-shell"]


def test_a_bare_bang_explains_itself(state, console):
    async def start_turn(prompt, resume=False):
        raise AssertionError("no turn")

    asyncio.run(cli._dispatch_line(state, "!", None, start_turn))
    assert state.shell_context == []
    assert "!git status" in console.getvalue()


def test_the_next_message_carries_the_command_and_its_output(state, console):
    turns = []

    async def start_turn(prompt, resume=False):
        turns.append(prompt)

    asyncio.run(cli._dispatch_line(state, "!echo the-word-is-pitanga", None, start_turn))
    asyncio.run(cli._dispatch_line(state, "which word?", None, start_turn))
    asyncio.run(cli._dispatch_line(state, "and now?", None, start_turn))

    first, second = turns
    assert "<user-shell-command" in first and "$ echo the-word-is-pitanga" in first
    assert "the-word-is-pitanga\n" in first and 'status="exit code 0"' in first
    assert first.endswith("which word?")
    # Given once: it is stored with that message, and the history carries it on.
    assert second == "and now?"


# ── what reaches the agent ───────────────────────────────────────────────────


def _run(command="ls", output="a\nb\n", chat_id="c1", **kw):
    return cli_shell.ShellRun(command, "/proj", 0, output, chat_id, **kw)


def test_commands_run_in_another_chat_are_dropped(state):
    state.shell_context += [_run("pwd", chat_id="other"), _run("ls")]
    prompt = cli_shell.take_context(state, "hi")
    assert "$ ls" in prompt and "$ pwd" not in prompt
    assert state.shell_context == []


def test_a_command_that_could_not_start_is_not_context(state):
    state.shell_context.append(_run(error="not found"))
    assert cli_shell.take_context(state, "hi") == "hi"


def test_long_output_keeps_its_start_and_its_end():
    output = "START" + "x" * 50_000 + "END"
    block = cli_shell.context_block(_run(output=output))
    assert "START" in block and "END" in block
    assert "characters omitted" in block
    assert len(block) < cli_shell.CONTEXT_OUTPUT_LIMIT + 500


def test_an_interrupted_command_says_so():
    assert 'status="interrupted"' in cli_shell.context_block(_run(interrupted=True))


# ── the interactive prompt ───────────────────────────────────────────────────


@pytest.fixture
def repl(state, tmp_path):
    args = type("Args", (), {"db": str(tmp_path / "s.db")})()
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        yield cli.InteractiveRepl(state, args)


def _text(fragments):
    return "".join(part for _style, part in fragments)


def test_a_shell_command_waits_for_the_running_turn(repl, monkeypatch, console):
    monkeypatch.setattr(repl, "busy", lambda: True)
    asyncio.run(repl.handle_line("!echo no"))
    assert repl.state.shell_context == []
    assert "Shell commands wait" in console.getvalue() or "Comandos de shell" in console.getvalue()


def test_the_status_line_switches_to_shell_mode_on_a_bang(repl):
    buffer = repl.prompt.session.default_buffer
    assert "auto" in _text(repl.toolbar())

    async def type_a_bang():
        # Typing starts completion, which needs a running loop.
        buffer.document = Document("!git status")
        return _text(repl.toolbar()), repl._prompt_message()

    status, message = asyncio.run(type_a_bang())
    assert "shell" in status and cli_shell.shell_name() in status
    assert ("class:prompt-mark.shell", "> ") in message


def test_the_spinner_says_what_the_turn_is_doing(repl, monkeypatch):
    monkeypatch.setattr(repl, "busy", lambda: True)
    repl._turn_started = cli_input.monotonic()
    renderer = repl.state.renderer
    renderer({"event": "tool_call", "tool": "read_file", "arguments": {}})
    line = _text(repl.spinner_line())
    assert "read_file" in line and "esc" in line
    # The spinner sits above the rule and the `>`.
    message = _text(repl._prompt_message())
    assert message.index("read_file") < message.index("> ")


def test_the_echo_puts_the_sent_line_in_the_scrollback(repl, console):
    repl.echo("first line\nsecond line")
    out = console.getvalue()
    assert "> first line" in out and "  second line" in out


def test_the_lexer_marks_the_bang():
    get_line = cli_input.ShellPrefixLexer().lex_document(Document("!ls\nmore"))
    assert get_line(0)[0] == ("class:shell-mark", "!")
    assert get_line(1) == [("", "more")]


# ── the renderer's signals ───────────────────────────────────────────────────


def _render(events):
    buffer = io.StringIO()
    renderer = cli_render.TerminalEventRenderer()
    original, T.console = T.console, Console(file=buffer, width=200, no_color=True, highlight=False)
    try:
        renderer.begin_turn()
        for event in events:
            renderer(event)
    finally:
        T.console = original
    return buffer.getvalue(), renderer


def test_the_activity_follows_the_turn():
    _out, renderer = _render([])
    assert renderer.activity == ("waiting", "")
    renderer({"event": "thought", "content": "hmm"})
    assert renderer.activity == ("thinking", "")
    renderer({"event": "tool_call", "tool": "run_command", "arguments": {}})
    assert renderer.activity == ("tool", "run_command")
    assert "run_command" in renderer.activity_label()
    renderer({"event": "tool_result", "result": "ok"})
    assert renderer.activity == ("waiting", "")


def test_the_answer_opens_with_its_marker_once():
    out, renderer = _render([
        {"event": "stream_chunk", "content": "\n\nHello"},
        {"event": "stream_chunk", "content": " world"},
    ])
    assert out.count(cli_render.ANSWER_MARKER) == 1
    assert cli_render.ANSWER_MARKER + "Hello world" in out
    assert renderer.activity == ("writing", "")


def test_a_tool_result_is_hung_under_its_call():
    out, _ = _render([
        {"event": "tool_call", "tool": "read_file", "arguments": {"path": "a.tex"}},
        {"event": "tool_result", "result": "[x] read"},
    ])
    assert "⏺ read_file" in out
    # Escaped: a tool's `[x]` is text, not Rich markup.
    assert "⎿  [x] read" in out


def test_a_retracted_run_takes_its_marker_with_it():
    writer = cli_input.LineBufferedWriter(lambda: io.StringIO(), width=lambda: 200)
    renderer = cli_render.TerminalEventRenderer()
    original, T.console = T.console, Console(file=writer, width=200, no_color=True, highlight=False)
    try:
        renderer.begin_turn()
        renderer({"event": "stream_chunk", "content": "maybe X"})
        renderer({"event": "stream_retract", "content": "maybe X"})
    finally:
        T.console = original
    assert writer.pending() == ""
