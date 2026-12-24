"""`@path` attachments and pasted images in the terminal (PROJECT_DESIGN 2.20.9)."""
import asyncio
import base64
import io
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from PIL import Image, ImageGrab
from prompt_toolkit.application import create_app_session
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.document import Document
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from opalabotcli import agent_stdin, cli, cli_attachments, cli_input, clipboard_image, config
from opalabotcli.cli_commands import REPLState
from opalabotcli.project import ProjectStore


def _png(color="red"):
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), color).save(buffer, "PNG")
    return buffer.getvalue()


@pytest.fixture
def repl(tmp_path, monkeypatch):
    monkeypatch.setenv("OPALABOTCLI_HOME", str(tmp_path / "home"))
    store = ProjectStore(db_path=str(tmp_path / "s.db"))
    project = store.create(name="p", mode="auto", model="m", project_name="P", project_path=str(tmp_path))
    store.create_chat("p", "c1", "Chat 1")
    project.current_chat_id = "c1"
    args = SimpleNamespace(db=str(tmp_path / "s.db"))
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        yield cli.InteractiveRepl(REPLState(project, store), args)


def test_only_images_and_documents_are_attachments():
    text = 'see @a.png, (@b.py) @"my plot.JPG" me@c.png @dir/d.pdf. @a.png @someone @data.xlsx'
    assert cli_attachments.mentioned_files(text) == ["a.png", "my plot.JPG", "dir/d.pdf"]


def test_files_are_read_from_the_project_and_failures_are_named(tmp_path):
    (tmp_path / "my plot.png").write_bytes(_png())
    (tmp_path / "bad.png").write_text("not an image")
    attachments, problems = cli_attachments.read_attachments('@"my plot.png" @bad.png @gone.png', str(tmp_path))
    assert [(a["type"], a["name"], a["mime"]) for a in attachments] == [("image", "my plot.png", "image/jpeg")]
    assert len(problems) == 2 and "bad.png" in problems[0] and "file not found" in problems[1]


@pytest.mark.parametrize("vision", [True, False])
def test_a_message_carries_its_image_and_a_blind_model_is_announced(repl, tmp_path, monkeypatch, capsys, vision):
    (tmp_path / "a.png").write_bytes(_png())
    sent = []

    async def handle_run(data):
        sent.append(data)

    monkeypatch.setattr(agent_stdin, "handle_run", handle_run)
    monkeypatch.setattr(config, "model_supports_vision", lambda *_a: vision)
    asyncio.run(cli.run_turn(repl.state, "what is @a.png?", db_path=repl.args.db))
    assert sent[0]["prompt"] == "what is @a.png?"
    assert [a["name"] for a in sent[0]["attachments"]] == ["a.png"]
    out = capsys.readouterr().out
    assert "Attached: a.png" in out and ("not known to accept images" in out) is not vision


def test_a_message_sent_during_a_turn_carries_its_image_too(repl, tmp_path, monkeypatch):
    (tmp_path / "a.png").write_bytes(_png())
    sent = []
    monkeypatch.setattr(agent_stdin, "submit_chat_message", lambda text, **kw: sent.append((text, kw)) or {})
    monkeypatch.setattr(repl, "busy", lambda: True)
    asyncio.run(repl.handle_line("and @a.png"))
    [(text, kwargs)] = sent
    assert text == "and @a.png" and kwargs["attachments"][0]["type"] == "image"


def test_a_pasted_image_is_saved_and_mentioned(repl, tmp_path, monkeypatch):
    monkeypatch.setattr(clipboard_image, "read_image_png", _png)
    buffer = Buffer(document=Document("look at"))
    asyncio.run(repl.paste_image(buffer))
    asyncio.run(repl.paste_image(buffer))
    [name] = os.listdir(tmp_path / ".opalabotcli" / "attachments")
    path = f"@.opalabotcli/attachments/{name}"
    assert buffer.text == f"look at {path} {path} "
    attachments, problems = cli_attachments.read_attachments(buffer.text, str(tmp_path))
    assert len(attachments) == 1 and problems == []


@pytest.mark.parametrize("read, message", [
    (lambda: None, "holds no image"),
    (lambda: (_ for _ in ()).throw(clipboard_image.ClipboardImageError("install xclip")), "install xclip"),
])
def test_nothing_to_paste_is_said_and_leaves_the_message_alone(repl, monkeypatch, read, message):
    monkeypatch.setattr(clipboard_image, "read_image_png", read)
    buffer = Buffer(document=Document("text"))
    asyncio.run(repl.paste_image(buffer))
    assert buffer.text == "text" and message in repl._flash[0]


@pytest.mark.parametrize("key", ["\x16", "\x1bv"])
@pytest.mark.parametrize("busy", [False, True])
def test_the_paste_keys_reach_the_controls_and_never_interrupt(tmp_path, key, busy):
    class Controls(cli_input.ReplControls):
        interrupted = False

        def busy(self):
            return busy

        def interrupt(self):
            self.interrupted = True

        async def paste_image(self, buffer):
            buffer.insert_text("IMAGE")

    controls = Controls()

    async def scenario():
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
            prompt = cli_input.TerminalPrompt(cli_input.build_session(
                controls, history_path=str(tmp_path / "h"), commands=lambda: [], project_root=lambda: str(tmp_path)))
            pipe.send_text(key)
            reading = asyncio.ensure_future(prompt.read_line())
            await asyncio.sleep(0.2)
            pipe.send_text("\r")
            return await asyncio.wait_for(reading, 5)

    assert asyncio.run(scenario()) == "IMAGE" and not controls.interrupted


def test_completion_quotes_names_with_spaces(tmp_path):
    (tmp_path / "my figs").mkdir()
    (tmp_path / "my figs" / "a.png").write_text("")
    completer = cli_input.ReplCompleter(lambda: [], lambda: str(tmp_path))

    def offered(text):
        return [(c.text, c.start_position) for c in completer.get_completions(Document(text), None)]

    assert offered("see @my") == [('@"my figs/', -3)]
    assert offered('see @"my figs/a') == [('@"my figs/a.png"', -len('@"my figs/a'))]
    assert offered('see @"my figs/a.png" x') == []


def test_wsl_reads_the_windows_clipboard(monkeypatch):
    calls = []

    def run(argv, **_kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, base64.b64encode(_png()), b"")

    monkeypatch.setattr(clipboard_image, "is_wsl", lambda: True)
    monkeypatch.setattr(clipboard_image.shutil, "which", lambda _name: "powershell.exe")
    monkeypatch.setattr(clipboard_image.subprocess, "run", run)
    assert clipboard_image.read_image_png() == _png()
    assert "-STA" in calls[0]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows reads through Win32")
def test_elsewhere_pillow_reads_it_and_its_failures_are_explained(monkeypatch):
    monkeypatch.setattr(clipboard_image, "is_wsl", lambda: False)
    monkeypatch.setattr(ImageGrab, "grabclipboard", lambda: Image.new("RGB", (2, 2)))
    assert clipboard_image.read_image_png().startswith(b"\x89PNG")
    monkeypatch.setattr(ImageGrab, "grabclipboard", lambda: None)
    assert clipboard_image.read_image_png() is None

    def missing():
        raise NotImplementedError

    monkeypatch.setattr(ImageGrab, "grabclipboard", missing)
    with pytest.raises(clipboard_image.ClipboardImageError, match="xclip"):
        clipboard_image.read_image_png()
