"""The REPL's interactive input line (PROJECT_DESIGN 2.20.4).

Driven through prompt_toolkit's pipe input, so the key bindings are the ones a
terminal would send: Enter sends, `\\` + Enter / Alt+Enter add a line, Esc
interrupts a running turn, Shift+Tab cycles the mode. A line sent while a turn
runs goes to that turn's inbox, or opens the next turn when the inbox closed.
"""

import asyncio
import contextlib

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.document import Document
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

import opalabotcli.terminal as T
from opalabotcli import agent_stdin, cli, cli_input, cli_render
from opalabotcli.cli_commands import REPLState
from opalabotcli.project import ProjectStore


class Controls(cli_input.ReplControls):
    def __init__(self):
        self.is_busy = False
        self.interrupts = 0
        self.mode_cycles = 0

    def busy(self):
        return self.is_busy

    def interrupt(self):
        self.interrupts += 1

    def cycle_mode(self):
        self.mode_cycles += 1


@contextlib.contextmanager
def terminal(tmp_path, controls=None):
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        session = cli_input.build_session(
            controls or Controls(),
            history_path=str(tmp_path / "history"),
            commands=lambda: [("/help", "Show help"), ("/quickstart", "Ready model")],
            project_root=lambda: str(tmp_path),
        )
        yield pipe, cli_input.TerminalPrompt(session)


def read(tmp_path, keys, controls=None):
    async def scenario():
        with terminal(tmp_path, controls) as (pipe, prompt):
            pipe.send_text(keys)
            return await asyncio.wait_for(prompt.read_line(), 5)

    return asyncio.run(scenario())


# ── keys ─────────────────────────────────────────────────────────────────────


def test_enter_sends_the_line(tmp_path):
    assert read(tmp_path, "hello\r") == "hello"


def test_backslash_enter_and_alt_enter_add_a_line(tmp_path):
    assert read(tmp_path, "one\\\rtwo\x1b\rthree\r") == "one\ntwo\nthree"


def test_ctrl_c_clears_typed_text_and_on_an_empty_line_raises(tmp_path):
    assert read(tmp_path, "discard me\x03kept\r") == "kept"
    with pytest.raises(KeyboardInterrupt):
        read(tmp_path, "\x03")


def test_ctrl_c_on_an_empty_line_interrupts_a_running_turn(tmp_path):
    controls = Controls()
    controls.is_busy = True
    assert read(tmp_path, "\x03message\r", controls) == "message"
    assert controls.interrupts == 1


def test_escape_interrupts_only_while_a_turn_runs(tmp_path):
    idle = Controls()
    read(tmp_path, "\x1bx\r", idle)
    assert idle.interrupts == 0

    async def busy_scenario():
        controls = Controls()
        controls.is_busy = True
        with terminal(tmp_path, controls) as (pipe, prompt):
            task = asyncio.ensure_future(prompt.read_line())
            pipe.send_text("\x1b")
            await asyncio.sleep(0.4)  # past the Alt+key timeout
            pipe.send_text("go on\r")
            return await asyncio.wait_for(task, 5), controls.interrupts

    line, interrupts = asyncio.run(busy_scenario())
    assert (line, interrupts) == ("go on", 1)


def test_alt_enter_during_a_turn_adds_a_line_instead_of_interrupting(tmp_path):
    controls = Controls()
    controls.is_busy = True
    assert read(tmp_path, "a\x1b\rb\r", controls) == "a\nb"
    assert controls.interrupts == 0


def test_shift_tab_cycles_the_mode(tmp_path):
    controls = Controls()
    assert read(tmp_path, "\x1b[Zx\r", controls) == "x"
    assert controls.mode_cycles == 1


def test_next_mode_cycles_edit_auto_plan():
    assert [cli_input.next_mode(m) for m in ("edit", "auto", "plan", "weird")] == ["auto", "plan", "edit", "edit"]


# ── a question borrows the keyboard ──────────────────────────────────────────


def test_a_question_suspends_the_prompt_and_gives_the_draft_back(tmp_path):
    async def scenario():
        with terminal(tmp_path) as (pipe, prompt):
            main = asyncio.ensure_future(prompt.read_line())
            pipe.send_text("dra")
            await asyncio.sleep(0.3)

            async def question():
                async with prompt.exclusive():
                    return await prompt.ask("? ")

            asked = asyncio.ensure_future(question())
            await asyncio.sleep(0.3)
            pipe.send_text("yes\r")
            answer = await asyncio.wait_for(asked, 5)
            await asyncio.sleep(0.3)
            pipe.send_text("ft\r")
            return answer, await asyncio.wait_for(main, 5)

    assert asyncio.run(scenario()) == ("yes", "draft")


def test_ctrl_c_in_a_question_cancels_it(tmp_path):
    async def scenario():
        with terminal(tmp_path) as (pipe, prompt):
            async with prompt.exclusive():
                pipe.send_text("\x03")
                await prompt.ask("? ")

    with pytest.raises(T.UserCancelled):
        asyncio.run(scenario())


def test_an_abandoned_permission_question_answers_no_never_the_default(monkeypatch):
    def cancelled_reader(_message):
        raise T.UserCancelled()

    monkeypatch.setattr(cli_render, "_line_reader", cancelled_reader)
    request = {"type": "confirm", "prompt": "Run rm?", "options": ["yes", "no"], "default": "yes"}
    assert asyncio.run(cli_render.terminal_input_transport(request)) == "no"
    assert cli_render._cancelled_answer({"type": "interactive_terminal"}) == "cancel"
    assert cli_render._cancelled_answer({"type": "ask"}) == ""


# ── completion and output ────────────────────────────────────────────────────


def completions(completer, text):
    return [c.text for c in completer.get_completions(Document(text), None)]


def test_completion_offers_commands_at_the_start_and_paths_after_an_at(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("")
    (tmp_path / ".git").mkdir()
    (tmp_path / "notes.md").write_text("")
    completer = cli_input.ReplCompleter(lambda: [("/help", "h"), ("/quickstart", "q")], lambda: str(tmp_path))

    assert completions(completer, "/qu") == ["/quickstart"]
    assert completions(completer, "please /qu") == []
    assert completions(completer, "look at @") == ["@src/", "@notes.md"]
    assert completions(completer, "look at @src/m") == ["@src/main.py"]


def test_the_writer_passes_whole_lines_and_keeps_the_rest():
    written = []

    class Target:
        def write(self, text):
            written.append(text)

        def flush(self):
            pass

    changes = []
    writer = cli_input.LineBufferedWriter(lambda: Target(), width=lambda: 80, on_change=lambda: changes.append(1))
    writer.write("Hel")
    assert writer.pending() == "Hel" and changes  # shown live, above the input line
    writer.write("lo\nwor")
    writer.flush()
    assert written == ["Hello\n"]
    assert writer.pending() == "wor"
    writer.flush_partial()
    assert written == ["Hello\n", "wor\x1b[0m\n"]
    assert writer.pending() == ""
    assert writer.can_erase is False


class Collect:
    def __init__(self):
        self.written = []

    def write(self, text):
        self.written.append(text)

    def flush(self):
        pass


def test_a_long_line_goes_up_a_screen_row_at_a_time():
    """Reasoning streams as one long line: it must not wait for its newline."""
    target = Collect()
    writer = cli_input.LineBufferedWriter(lambda: target, width=lambda: 10)
    for char in "abcdefghijklmnopqrst":
        writer.write(char)
    # Rows of width-1 columns, so no terminal wraps a row and its newline in two.
    assert target.written == ["abcdefghi\x1b[0m\n", "jklmnopqr\x1b[0m\n"]
    assert writer.pending() == "st"


def test_a_styled_line_keeps_its_style_on_the_next_row():
    target = Collect()
    writer = cli_input.LineBufferedWriter(lambda: target, width=lambda: 10)
    writer.write("\x1b[2;3m" + "x" * 12 + "\x1b[0m")
    assert target.written == ["\x1b[2;3m" + "x" * 9 + "\x1b[0m\n"]
    assert writer.pending() == "\x1b[2;3mxxx\x1b[0m"


def test_text_still_pending_can_be_taken_back():
    writer = cli_input.LineBufferedWriter(lambda: Collect(), width=lambda: 80)
    writer.write("answer <think")
    assert writer.erase_tail(" <think")
    assert writer.pending() == "answer"
    assert not writer.erase_tail("nope")


def test_the_prompt_draws_the_pending_line_above_the_input(tmp_path):
    with terminal(tmp_path) as (_pipe, prompt):
        assert prompt._render_message() == "› "
        prompt.live = lambda: "\x1b[3mthinking"
        rendered = prompt._render_message()
    text = "".join(fragment[1] for fragment in rendered)
    assert text == "thinking\n› "
    assert any("italic" in fragment[0] for fragment in rendered)


def test_the_readline_history_is_imported_once(tmp_path):
    old = tmp_path / "cli_history"
    old.write_text("first\nsecond\n", encoding="utf-8")
    new = tmp_path / "cli_prompt_history"
    cli_input.import_readline_history(str(old), str(new))
    from prompt_toolkit.history import FileHistory

    assert list(FileHistory(str(new)).load_history_strings()) == ["second", "first"]
    old.write_text("third\n", encoding="utf-8")
    cli_input.import_readline_history(str(old), str(new))
    assert "third" not in new.read_text(encoding="utf-8")


# ── the REPL around it ───────────────────────────────────────────────────────


@pytest.fixture
def repl(tmp_path, monkeypatch):
    monkeypatch.setenv("OPALABOTCLI_HOME", str(tmp_path / "home"))
    store = ProjectStore(db_path=str(tmp_path / "s.db"))
    project = store.create(name="p", mode="auto", model="m", project_name="P", project_path=str(tmp_path))
    store.create_chat("p", "c1", "Chat 1")
    project.current_chat_id = "c1"
    state = REPLState(project, store, renderer=object())
    args = type("Args", (), {"db": str(tmp_path / "s.db")})()
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        yield cli.InteractiveRepl(state, args)


def test_a_line_typed_during_a_turn_goes_to_its_inbox(repl, monkeypatch):
    sent = []
    monkeypatch.setattr(agent_stdin, "submit_chat_message", lambda content, **kw: sent.append(content) or {})
    monkeypatch.setattr(repl, "busy", lambda: True)

    asyncio.run(repl.handle_line("also check the tests"))
    asyncio.run(repl.handle_line("/mode plan"))  # commands wait for the turn

    assert sent == ["also check the tests"]
    assert repl.state.project.mode == "auto"
    assert repl.queued == []


def test_a_line_the_closing_turn_cannot_take_opens_the_next_turn(repl, monkeypatch):
    from agenticblocks.blocks.llm.inbox import InboxClosedError

    turns = []
    release = None

    async def fake_run_turn(state, prompt, *, db_path, resume_interrupted=False):
        turns.append(prompt)
        if len(turns) == 1:
            await release.wait()

    def closed(content, **kw):
        raise InboxClosedError("closing")

    monkeypatch.setattr(cli, "run_turn", fake_run_turn)
    monkeypatch.setattr(agent_stdin, "submit_chat_message", closed)

    async def scenario():
        nonlocal release
        release = asyncio.Event()
        await repl.handle_line("first question")
        await asyncio.sleep(0)
        assert repl.busy()
        await repl.handle_line("one more thing")
        await repl.handle_line("and another")
        assert repl.queued == ["one more thing", "and another"]
        release.set()
        for _ in range(50):
            await asyncio.sleep(0.01)
            if len(turns) == 2 and not repl.busy():
                break

    asyncio.run(scenario())
    assert turns == ["first question", "one more thing\n\nand another"]
    assert repl.queued == []


def test_shift_tab_stores_the_next_mode_only_between_turns(repl, monkeypatch):
    recorded = []
    monkeypatch.setattr(repl.state.store, "record_mode_change",
                        lambda project, previous, source: recorded.append((previous, project.mode, source)))
    repl.cycle_mode()
    assert repl.state.project.mode == "plan"
    assert repl.state.store.load("p").mode == "plan"
    assert recorded == [("auto", "plan", "the CLI's Shift+Tab")]

    monkeypatch.setattr(repl, "busy", lambda: True)
    repl.cycle_mode()
    assert repl.state.project.mode == "plan"


def test_escape_reaches_the_running_turns_cancel(repl):
    calls = []
    repl.state.cancel_turn = lambda: calls.append(1)
    repl.interrupt()
    assert calls == [1]


def test_the_toolbar_names_project_mode_and_model(repl, monkeypatch):
    monkeypatch.setattr(repl, "_active_model", lambda: "ollama/x")
    text = "".join(part for _style, part in repl.toolbar())
    assert "P" in text and "auto" in text and "ollama/x" in text


def test_a_message_the_turn_hands_back_unread_opens_the_next_turn(repl, monkeypatch):
    receipts = iter([{"item_id": "i1"}, {"item_id": "i2"}])
    monkeypatch.setattr(agent_stdin, "submit_chat_message", lambda content, **kw: next(receipts))
    monkeypatch.setattr(repl, "busy", lambda: True)

    asyncio.run(repl.handle_line("read by the agent"))
    asyncio.run(repl.handle_line("missed the last step"))
    repl._on_inbox_event("delivered", ["i1"])
    repl._on_inbox_event("backlog", ["i2"])

    assert repl.queued == ["missed the last step"]
    assert repl._in_inbox == {}


def test_the_renderer_reports_inbox_events():
    seen = []
    renderer = cli_render.TerminalEventRenderer()
    renderer.on_inbox_event = lambda kind, ids: seen.append((kind, ids))
    renderer.handle({"event": "user_message_delivered", "item_id": "a"})
    renderer.handle({"event": "user_message_backlog", "items": [{"item_id": "b"}, {"item_id": "c"}]})
    assert seen == [("delivered", ["a"]), ("backlog", ["b", "c"])]


def test_the_history_folder_is_created_on_a_first_run(tmp_path):
    history = tmp_path / "fresh-home" / "cli_prompt_history"
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        session = cli_input.build_session(
            Controls(), history_path=str(history), commands=lambda: [], project_root=lambda: str(tmp_path),
        )
        pipe.send_text("first line\r")
        assert asyncio.run(asyncio.wait_for(cli_input.TerminalPrompt(session).read_line(), 5)) == "first line"
    assert "first line" in history.read_text(encoding="utf-8")
