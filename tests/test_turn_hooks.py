"""The `UserPromptSubmit`, `Stop` and `SessionEnd` hooks (PROJECT_DESIGN 2.28).

The hooks are real commands. The turns run through `agent_stdin.handle_run` with
a scripted agent.
"""
import asyncio
import json
import os
import sys
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import opalabotcli.agent_stdin as stdin_mod
from agenticblocks.blocks.llm.agent import AgentOutput
from opalabotcli import cli, hooks, turn_hooks
from opalabotcli.project import ProjectStore

RECORD = "import json,sys; open({log!r},'a').write(json.dumps(json.load(sys.stdin))+chr(10))"


@pytest.fixture
def configure(tmp_path, monkeypatch):
    path = tmp_path / "hooks.json"
    monkeypatch.setattr(hooks, "hooks_file_path", lambda: str(path))

    def write(**events):
        path.write_text(json.dumps({"hooks": {
            event: [{"hooks": [{"type": "command", **hook} for hook in commands]}]
            for event, commands in events.items()
        }}), encoding="utf-8")
        return path

    return write


def _python(code, **extra):
    """A hook in exec form: no shell, so no quoting."""
    return {"command": sys.executable, "args": ["-c", code], **extra}


@pytest.fixture
def chat(tmp_path, monkeypatch):
    store = ProjectStore(db_path=str(tmp_path / "projects.db"))
    store.create(name="proj", mode="edit", model="fake/model", project_name="Proj", project_path=str(tmp_path))
    store.create_chat("proj", "chat-1", "Chat")
    project = store.load("proj")
    events = []

    class Agent:
        model = "fake/model"
        model_kargs = {}
        _current_worker_messages = []
        _last_worker_summary = ""

        def __init__(self):
            self.internal_history = []
            self.inputs = []
            self.answers = ["first answer", "second answer"]

        async def _acompletion(self, *args, **kwargs):
            return None

        async def run(self, agent_input):
            self.inputs.append(agent_input)
            text = self.answers[min(len(self.inputs), len(self.answers)) - 1]
            if isinstance(text, Exception):
                raise text
            return AgentOutput(response=text, final_text=text)

    agent = Agent()
    monkeypatch.setattr(stdin_mod, "print_event", lambda event, data: events.append((event, data)))
    monkeypatch.setattr(stdin_mod, "current_memgpt", agent)
    monkeypatch.setattr(stdin_mod, "current_project", project)
    monkeypatch.setattr(stdin_mod, "current_store", store)

    def send(prompt="hello"):
        asyncio.run(stdin_mod.handle_run({
            "agent": "chat_orchestrator", "prompt": prompt, "chat_id": "chat-1",
        }))
        history = [(m["role"], m["content"]) for m in store.load("proj", chat_id="chat-1").history]
        return history

    return SimpleNamespace(agent=agent, events=events, send=send, store=store, project=project)


def _messages(chat, kind):
    return [data["message"] for event, data in chat.events if event == kind]


def _logged(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


# ── configuration and execution ──────────────────────────────────────────────

@pytest.mark.parametrize("hook, message", [
    ({"command": "x", "args": "y"}, "'args' must be a list"),
    ({"command": "x", "async": True}, "'async' is not supported"),
    ({"command": "x", "onFailure": "block"}, "onFailure"),
])
def test_what_cannot_be_honoured_is_a_configuration_error(configure, hook, message):
    configure(Stop=[hook])
    with pytest.raises(hooks.HookConfigError, match=message):
        hooks.load_hooks()


def test_exec_form_passes_each_argument_as_written(tmp_path, configure):
    configure(Stop=[{
        "command": sys.executable,
        "args": ["-c", "import sys,os; print(sys.argv[1:], os.environ['CLAUDE_PROJECT_DIR'])",
                 "a b; $HOME", "${CLAUDE_PROJECT_DIR}/x"],
    }])
    [result] = asyncio.run(hooks.run_hooks("Stop", "", {}, cwd=str(tmp_path)))
    assert result.output == f"{['a b; $HOME', f'{tmp_path}/x']} {tmp_path}"


def test_a_program_that_does_not_exist_is_reported(tmp_path, configure):
    configure(Stop=[{"command": "no-such-program-here", "args": []}])
    [result] = asyncio.run(hooks.run_hooks("Stop", "", {}, cwd=str(tmp_path)))
    assert result.outcome == "error" and "no-such-program-here" in result.message


@pytest.mark.skipif(os.name == "nt", reason="uses a POSIX shell")
def test_a_timeout_stops_the_command_and_what_it_started(tmp_path, configure):
    late = tmp_path / "late"
    configure(Stop=[{"command": f"(sleep 1.5; touch '{late}') & wait", "timeout": 0.3}])
    started = time.monotonic()
    [result] = asyncio.run(hooks.run_hooks("Stop", "", {}, cwd=str(tmp_path)))
    assert result.outcome == "timeout" and time.monotonic() - started < 1.4
    time.sleep(1.6)
    assert not late.exists()


@pytest.mark.skipif(os.name == "nt", reason="uses a POSIX shell")
def test_interrupting_stops_the_command(tmp_path, configure):
    late = tmp_path / "late"
    configure(UserPromptSubmit=[{"command": f"sleep 1.5; touch '{late}'"}])

    async def interrupted():
        task = asyncio.ensure_future(hooks.run_hooks("UserPromptSubmit", "", {}, cwd=str(tmp_path)))
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(interrupted())
    time.sleep(1.6)
    assert not late.exists()


# ── UserPromptSubmit ─────────────────────────────────────────────────────────

def test_the_prompt_hook_gets_the_message_and_its_output_reaches_only_the_model(tmp_path, configure, chat):
    log = tmp_path / "log"
    configure(UserPromptSubmit=[
        _python(RECORD.format(log=str(log)) + "; print('branch: main')"),
        _python("""print('{"hookSpecificOutput": {"additionalContext": "be brief"}, "systemMessage": "noted"}')"""),
    ])
    history = chat.send("hello there")

    [payload] = _logged(log)
    assert payload["hook_event_name"] == "UserPromptSubmit" and payload["prompt"] == "hello there"
    assert payload["session_id"] == "chat-1" and payload["cwd"] == str(tmp_path)
    assert payload["permission_mode"] == "default"
    sent = chat.agent.inputs[0].prompt
    assert sent.startswith("hello there") and "branch: main" in sent and "be brief" in sent
    assert history == [("user", "hello there"), ("assistant", "first answer")]
    assert _messages(chat, "warning") == ["noted"]


@pytest.mark.parametrize("code", [
    "import sys; sys.stderr.write('no secrets'); sys.exit(2)",
    """print('{"decision": "block", "reason": "no secrets"}')""",
    """print('{"continue": false, "stopReason": "no secrets"}')""",
])
def test_a_refused_message_is_neither_stored_nor_sent(configure, chat, code):
    configure(UserPromptSubmit=[_python(code)])
    assert chat.send() == []
    assert chat.agent.inputs == []
    [error] = _messages(chat, "error")
    assert "no secrets" in error
    assert chat.events[-1][0] == "agent_finished"


def test_a_failing_prompt_hook_is_reported_and_the_turn_goes_on(configure, chat):
    configure(UserPromptSubmit=[_python("raise SystemExit(1)"), _python("print('{broken}')")])
    chat.send()
    assert chat.agent.inputs[0].prompt == "hello"
    warnings = _messages(chat, "warning")
    assert len(warnings) == 2 and "invalid JSON" in warnings[1]


def test_a_broken_file_refuses_the_message_with_its_reason(configure, chat):
    configure().write_text("{nope")
    assert chat.send() == [] and chat.agent.inputs == []
    assert "hooks.json" in _messages(chat, "error")[0]


# ── Stop ─────────────────────────────────────────────────────────────────────

def test_a_stop_hook_sends_the_agent_back_once_and_both_answers_are_kept(tmp_path, configure, chat):
    log = tmp_path / "log"
    code = (
        "import json,sys; d=json.load(sys.stdin); open({log!r},'a').write(json.dumps(d)+chr(10))\n"
        "if not d['stop_hook_active']: sys.stderr.write('run the tests'); sys.exit(2)"
    ).format(log=str(log))
    configure(Stop=[_python(code)])
    history = chat.send()

    first, second = _logged(log)
    assert first["last_assistant_message"] == "first answer" and not first["stop_hook_active"]
    assert second["last_assistant_message"] == "second answer" and second["stop_hook_active"]
    nudge = chat.agent.inputs[1]
    assert nudge.role == "system" and "run the tests" in nudge.prompt
    assert [role for role, _text in history] == ["user", "assistant"]
    assert "first answer" in history[1][1] and history[1][1].endswith("second answer")


def test_a_stop_hook_that_never_lets_go_is_bounded(configure, chat, monkeypatch):
    monkeypatch.setattr(turn_hooks, "MAX_STOP_CONTINUATIONS", 2)
    configure(Stop=[_python("""print('{"decision": "block", "reason": "again"}')""")])
    history = chat.send()
    assert len(chat.agent.inputs) == 3
    assert history[-1][0] == "assistant"
    assert any("2" in message for message in _messages(chat, "warning"))


def test_a_missing_stop_script_does_not_keep_the_agent_working(tmp_path, configure, chat):
    configure(Stop=[{"command": sys.executable, "args": [str(tmp_path / "gone.py")]}])
    assert chat.send()[-1] == ("assistant", "first answer")
    assert len(chat.agent.inputs) == 1
    assert "gone.py" in _messages(chat, "warning")[0]


def test_a_failed_turn_runs_no_stop_hook(tmp_path, configure, chat):
    log = tmp_path / "log"
    configure(Stop=[_python(RECORD.format(log=str(log)))])
    chat.agent.answers = [RuntimeError("provider down")]
    chat.send()
    assert not log.exists()


# ── SessionEnd ───────────────────────────────────────────────────────────────

def test_leaving_a_chat_ends_its_session_with_the_reason(tmp_path, configure, chat):
    log = tmp_path / "log"
    configure(SessionEnd=[_python(RECORD.format(log=str(log)), timeout=20)])
    state = cli.REPLState(chat.project, chat.store)

    async def session():
        await cli._run_command(state, "/hooks", [])  # stays in the chat
        await cli._run_command(state, "/clear", [])
        second = state.project.current_chat_id
        await cli._run_command(state, "/chat", ["switch chat-1"])
        return second

    second = asyncio.run(session())
    assert [(e["session_id"], e["reason"]) for e in _logged(log)] == [("chat-1", "clear"), (second, "resume")]


def test_a_one_shot_run_ends_its_session(tmp_path, configure, chat, monkeypatch):
    log = tmp_path / "log"
    configure(SessionEnd=[_python(RECORD.format(log=str(log)), timeout=20)])

    async def turn(*_args, **_kwargs):
        return True

    monkeypatch.setattr(cli, "run_turn", turn)
    assert asyncio.run(cli.run_once(chat.project, chat.store, "hi", SimpleNamespace(db=""))) == 0
    [event] = _logged(log)
    assert event["session_id"] == "chat-1" and event["reason"] == "other"
