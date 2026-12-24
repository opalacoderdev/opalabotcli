"""The REPL's input line (PROJECT_DESIGN 2.20.4).

The REPL used to read with ``input()``: one line, no history or completion on
Windows (no ``readline`` there), and a keyboard nobody read while a turn ran --
whatever the user typed then was only seen after the answer, as a new question.

This module puts a prompt_toolkit prompt in its place:

* Enter sends; a line ending in ``\\`` + Enter, Alt+Enter or Ctrl+J starts a new
  line. History is kept across sessions, and Tab/typing completes `/commands`
  (with their descriptions), the project's skills, and ``@paths`` in the project.
* The prompt stays open while a turn runs, so a message can be typed for the
  agent at work (``cli.InteractiveRepl`` delivers it through the turn's inbox).
  Output of the turn is written above the input line.
* Esc (or Ctrl+C) interrupts the turn, Shift+Tab cycles the mode, and a toolbar
  shows project, mode, model, context use and what a running turn is doing.

The agent's own questions (permission, plan approval, ``ask_question``) borrow
the keyboard from the main prompt (``TerminalPrompt.exclusive``): the main
prompt is suspended, the draft the user was typing is kept and given back.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
import threading
import time
from typing import Callable, Iterable

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.filters import Condition
from prompt_toolkit.formatted_text import ANSI, to_formatted_text
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.lexers import Lexer
from prompt_toolkit.styles import Style
from prompt_toolkit.utils import get_cwidth

from . import terminal as T

#: The mode cycle of Shift+Tab: asking before changes, acting freely, planning.
MODE_CYCLE = ("edit", "auto", "plan")

#: Directories never offered by `@path` completion.
_SKIPPED_DIRS = frozenset({".git", ".opalabotcli", "node_modules", "__pycache__", ".venv", "venv"})

_MAX_PATH_COMPLETIONS = 60


def next_mode(mode: str) -> str:
    try:
        return MODE_CYCLE[(MODE_CYCLE.index(mode) + 1) % len(MODE_CYCLE)]
    except ValueError:
        return MODE_CYCLE[0]


# ── completion ───────────────────────────────────────────────────────────────


#: The `@path` being typed; one opened with a quote may hold spaces.
_PATH_WORD = re.compile(r'(?:(?<=\s)|^)@(?:"[^"\n]*|[^\s"]*)$')


class ReplCompleter(Completer):
    """`/commands` and skills at the start of the input, `@paths` anywhere.

    ``commands`` returns ``(name, description)`` pairs; ``project_root`` the
    folder `@` paths are relative to. Both are called on every completion, so a
    skill added or a project switched is offered at once.
    """

    def __init__(self, commands: Callable[[], Iterable[tuple[str, str]]], project_root: Callable[[], str]):
        self._commands = commands
        self._project_root = project_root

    def get_completions(self, document, complete_event):
        text = document.text_before_cursor
        if text.startswith("/") and not any(c.isspace() for c in text):
            for name, description in self._commands():
                if name.startswith(text):
                    yield Completion(name, start_position=-len(text), display_meta=description or "")
            return
        match = _PATH_WORD.search(text)
        if match:
            yield from self._path_completions(match.group(0))

    def _path_completions(self, word: str):
        root = self._project_root() or os.getcwd()
        partial = word[1:].lstrip('"').replace("\\", "/")
        folder, _sep, prefix = partial.rpartition("/")
        directory = os.path.join(root, folder) if folder else root
        try:
            entries = sorted(os.scandir(directory), key=lambda e: (not e.is_dir(), e.name.lower()))
        except OSError:
            return
        shown = 0
        for entry in entries:
            name = entry.name
            if not name.lower().startswith(prefix.lower()):
                continue
            if name.startswith(".") and not prefix.startswith("."):
                continue
            is_dir = entry.is_dir()
            if is_dir and name in _SKIPPED_DIRS:
                continue
            relative = f"{folder}/{name}" if folder else name
            if " " in relative or word.startswith('@"'):
                # The quote closes at a file; a folder's stays open for what is in it.
                inserted = f'@"{relative}{"/" if is_dir else chr(34)}'
            else:
                inserted = f"@{relative}{'/' if is_dir else ''}"
            yield Completion(
                inserted,
                start_position=-len(word),
                display=f"{name}{'/' if is_dir else ''}",
            )
            shown += 1
            if shown >= _MAX_PATH_COMPLETIONS:
                return


class ShellPrefixLexer(Lexer):
    """Colours the `!` that makes the line a shell command (`cli_shell`)."""

    def lex_document(self, document):
        lines = document.lines

        def get_line(number: int):
            line = lines[number] if number < len(lines) else ""
            if number == 0 and line.startswith("!"):
                return [("class:shell-mark", "!"), ("", line[1:])]
            return [("", line)]

        return get_line


def is_shell_input(text: str) -> bool:
    return text.startswith("!")


#: The spinner's frames, as Claude Code draws its own.
SPINNER_FRAMES = "·✢✳✶✻✽✻✶✳✢"


def spinner_frame(now: float | None = None) -> str:
    now = time.monotonic() if now is None else now
    return SPINNER_FRAMES[int(now * 8) % len(SPINNER_FRAMES)]


def text_width(fragments) -> int:
    """Screen columns of formatted-text fragments."""
    return sum(get_cwidth(char) for fragment in fragments for char in fragment[1])


# ── output while the prompt is open ──────────────────────────────────────────


class LineBufferedWriter:
    """The console's file while a turn writes above the open prompt.

    prompt_toolkit redraws the input line below whatever is printed, so text
    must reach the terminal a whole line at a time: a partial line -- one
    streamed token -- would leave the cursor mid-line with the prompt drawn
    after it. The line being written is therefore kept here (``pending``) and
    shown live above the input line by `TerminalPrompt`; it goes to the
    terminal when its newline arrives, or as soon as it fills a screen row, so
    a paragraph -- or the reasoning, which streams as one long line -- appears
    as it is written instead of all at once when it ends.

    ``width`` gives the terminal's columns; ``on_change`` is called whenever the
    pending line changes, to redraw the live region.
    """

    #: Read by `cli_render`: cursor-movement erasing cannot work here
    #: (``erase_tail`` removes text that is still pending instead).
    can_erase = False

    def __init__(
        self,
        target: Callable[[], object],
        *,
        width: Callable[[], int] | None = None,
        on_change: Callable[[], None] | None = None,
    ):
        self._target = target
        self._width = width or _terminal_columns
        self._on_change = on_change
        self._partial = ""
        # Helpers print from their own threads.
        self._lock = threading.Lock()

    @property
    def encoding(self) -> str:
        return getattr(self._target(), "encoding", "utf-8") or "utf-8"

    def isatty(self) -> bool:
        try:
            return bool(self._target().isatty())
        except Exception:
            return False

    def pending(self) -> str:
        """The line being written, with its ANSI styling."""
        return self._partial

    def write(self, text: str) -> int:
        with self._lock:
            data = self._partial + text
            cut = data.rfind("\n")
            out = ""
            if cut >= 0:
                out, data = data[: cut + 1], data[cut + 1:]
            # A full row goes up now; the last column is left free so no
            # terminal wraps the row and the newline into two.
            columns = max(self._width() - 1, 1)
            while _visible_width(data) > columns:
                head, data = _split_at_column(data, columns)
                out += head + "\n"
            self._partial = data
            if out:
                self._target().write(out)
        self._changed()
        return len(text)

    def erase_tail(self, text: str) -> bool:
        """Take back *text* if it is still the end of the pending line."""
        with self._lock:
            plain = _strip_ansi(self._partial)
            if not text or not plain.endswith(text):
                return False
            keep = len(plain) - len(text)
            head, _rest = _split_at_char(self._partial, keep)
            self._partial = head
        self._changed()
        return True

    def flush(self) -> None:
        # The pending line is deliberately kept: see the class docstring.
        try:
            self._target().flush()
        except Exception:
            pass

    def flush_partial(self) -> None:
        with self._lock:
            pending, self._partial = self._partial, ""
            if pending:
                self._target().write(pending + _SGR_RESET + "\n")
        self._changed()
        self.flush()

    def _changed(self) -> None:
        if self._on_change is not None:
            try:
                self._on_change()
            except Exception:
                pass


_SGR_RESET = "\x1b[0m"
_ESCAPE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


def _terminal_columns() -> int:
    return shutil.get_terminal_size((80, 24)).columns


def _segments(text: str):
    """(escape, "") or ("", character) pieces of *text*, in order."""
    position = 0
    for match in _ESCAPE.finditer(text):
        for char in text[position:match.start()]:
            yield "", char
        yield match.group(0), ""
        position = match.end()
    for char in text[position:]:
        yield "", char


def _strip_ansi(text: str) -> str:
    return _ESCAPE.sub("", text)


def _visible_width(text: str) -> int:
    return sum(max(get_cwidth(char), 0) for escape, char in _segments(text) if char)


def _split_at_column(text: str, columns: int) -> tuple[str, str]:
    """*text* cut after *columns* screen columns; the style in force carries over.

    The head is closed with a reset and the tail reopened with the SGR codes
    that were active at the cut, so a dimmed thought stays dimmed on its next row.
    """
    head: list[str] = []
    active = ""
    used = 0
    index = 0
    pieces = list(_segments(text))
    for index, (escape, char) in enumerate(pieces):
        if escape:
            head.append(escape)
            if escape.endswith("m"):
                active = "" if escape in (_SGR_RESET, "\x1b[m") else active + escape
            continue
        width = max(get_cwidth(char), 0)
        if used + width > columns:
            break
        head.append(char)
        used += width
    else:
        return text, ""
    tail = "".join(escape or char for escape, char in pieces[index:])
    return "".join(head) + _SGR_RESET, active + tail


def _split_at_char(text: str, count: int) -> tuple[str, str]:
    """*text* cut after *count* visible characters (escapes kept with the head)."""
    head: list[str] = []
    seen = 0
    pieces = list(_segments(text))
    for index, (escape, char) in enumerate(pieces):
        if char:
            if seen == count:
                return "".join(head), "".join(e or c for e, c in pieces[index:])
            seen += 1
        head.append(escape or char)
    return "".join(head), ""


# ── the prompt ───────────────────────────────────────────────────────────────


class TerminalPrompt:
    """The main input line, and the questions that borrow the keyboard from it."""

    def __init__(self, session: PromptSession, message: Callable[[], object] | str = "› "):
        self.session = session
        self._message = message
        #: The line a running turn is writing (`LineBufferedWriter.pending`),
        #: drawn above the input line until it is complete.
        self.live: Callable[[], str] | None = None
        self._side = PromptSession()
        self._lock = asyncio.Lock()
        self._main_task: asyncio.Task | None = None
        self._suspended = False
        self._draft = ""
        self._loop: asyncio.AbstractEventLoop | None = None

    async def read_line(self) -> str:
        """The next line the user sends. Raises KeyboardInterrupt / EOFError like ``input()``."""
        self._loop = asyncio.get_running_loop()
        while True:
            async with self._lock:
                self._main_task = asyncio.ensure_future(
                    self.session.prompt_async(self._render_message, default=self._draft)
                )
                self._draft = ""
            try:
                return await self._main_task
            except asyncio.CancelledError:
                if self._suspended:
                    # A question borrowed the keyboard; reopen with the draft.
                    self._suspended = False
                    continue
                raise
            finally:
                self._main_task = None

    def _render_message(self):
        message = self._message() if callable(self._message) else self._message
        pending = self.live() if self.live is not None else ""
        if not pending:
            return message
        return [*to_formatted_text(ANSI(pending)), ("", "\n"), *to_formatted_text(message)]

    def refresh(self) -> None:
        """Redraw the open prompt (the live line changed). Safe from any thread."""
        app = self.session.app
        if app.is_running:
            app.invalidate()

    async def _suspend_main(self) -> None:
        task = self._main_task
        if task is None or task.done():
            return
        self._draft = self.session.default_buffer.text
        self._suspended = True
        task.cancel()
        await asyncio.wait({task})

    @contextlib.asynccontextmanager
    async def exclusive(self):
        """Hold the keyboard: the main prompt is closed until the block ends."""
        self._loop = asyncio.get_running_loop()
        async with self._lock:
            await self._suspend_main()
            yield

    async def ask(self, message: str, *, password: bool = False) -> str:
        """Read one answer while the keyboard is held (inside ``exclusive``)."""
        try:
            return await self._side.prompt_async(message, is_password=password)
        except (KeyboardInterrupt, EOFError):
            raise T.UserCancelled() from None

    def ask_from_thread(self, message: str, *, password: bool = False) -> str:
        """``ask`` for a worker thread -- the agent's questions run in one."""
        if self._loop is None:
            raise RuntimeError("the prompt has not started")
        future = asyncio.run_coroutine_threadsafe(self.ask(message, password=password), self._loop)
        return future.result()


# ── menus ────────────────────────────────────────────────────────────────────

#: Options shown at once; a longer list scrolls with the selection.
_MENU_ROWS = 10


async def choose(title: str, options: list[tuple], current: str | None = None) -> str | None:
    """An arrow-key menu: the chosen option's value, or None on Esc / Ctrl+C.

    ``options`` are ``(value, label)`` or ``(value, label, hint)`` tuples; the
    one whose value is *current* starts selected and is marked. Digits 1-9 pick
    an option of the visible page directly. The menu is erased when done.
    """
    from prompt_toolkit.application import Application
    from prompt_toolkit.layout import Layout
    from prompt_toolkit.layout.containers import Window
    from prompt_toolkit.layout.controls import FormattedTextControl

    values = [option[0] for option in options]
    selected = values.index(current) if current in values else 0
    state = {"selected": selected, "top": 0}

    def visible() -> range:
        top = state["top"]
        if state["selected"] < top:
            top = state["selected"]
        elif state["selected"] >= top + _MENU_ROWS:
            top = state["selected"] - _MENU_ROWS + 1
        state["top"] = top
        return range(top, min(top + _MENU_ROWS, len(options)))

    def render():
        lines = [("class:menu.title", f"{title}\n")]
        rows = visible()
        if rows.start > 0:
            lines.append(("class:toolbar.dim", "   ↑\n"))
        for position, index in enumerate(rows, 1):
            option = options[index]
            chosen = index == state["selected"]
            pointer = "❯" if chosen else " "
            mark = " ✓" if option[0] == current else ""
            number = f"{position}." if position <= 9 else "  "
            style = "class:menu.selected" if chosen else ""
            lines.append((style, f" {pointer} {number} {option[1]}{mark}"))
            if len(option) > 2 and option[2]:
                lines.append(("class:toolbar.dim", f"  {option[2]}"))
            lines.append(("", "\n"))
        if rows.stop < len(options):
            lines.append(("class:toolbar.dim", "   ↓\n"))
        lines.append(("class:toolbar.dim", "   ↑/↓ Enter · Esc"))
        return lines

    bindings = KeyBindings()

    @bindings.add("up")
    @bindings.add("c-p")
    def _up(event):
        state["selected"] = (state["selected"] - 1) % len(options)

    @bindings.add("down")
    @bindings.add("c-n")
    @bindings.add("tab")
    def _down(event):
        state["selected"] = (state["selected"] + 1) % len(options)

    @bindings.add("enter")
    def _pick(event):
        event.app.exit(result=values[state["selected"]])

    @bindings.add("escape", eager=True)
    @bindings.add("c-c")
    @bindings.add("c-d")
    def _cancel(event):
        event.app.exit(result=None)

    for digit in range(1, 10):
        @bindings.add(str(digit))
        def _direct(event, digit=digit):
            index = visible().start + digit - 1
            if index < len(options):
                event.app.exit(result=values[index])

    app = Application(
        layout=Layout(Window(FormattedTextControl(render, focusable=True, show_cursor=False))),
        key_bindings=bindings,
        style=_STYLE,
        full_screen=False,
        erase_when_done=True,
    )
    return await app.run_async()


# ── building the session ─────────────────────────────────────────────────────


class ReplControls:
    """What the key bindings and the toolbar need from the REPL. Overridden by it."""

    def busy(self) -> bool:
        return False

    def interrupt(self) -> None:
        pass

    def cycle_mode(self) -> None:
        pass

    async def paste_image(self, buffer) -> None:
        """Put the clipboard's image in the message being typed."""

    def toolbar(self):
        return ""


_STYLE = Style.from_dict({
    "bottom-toolbar": "noreverse",
    "toolbar.dim": "#888888",
    "toolbar.mode": "bold",
    "toolbar.busy": "ansicyan",
    "toolbar.warn": "ansiyellow",
    # The rules above and below the input line, and the modes' badges.
    "rule": "#585858",
    "rule.shell": "#ff5fd7",
    "mode.edit": "#d7af5f",
    "mode.auto": "#af87ff bold",
    "mode.plan": "#5fafaf bold",
    "mode.shell": "#ff5fd7 bold",
    "shell-mark": "#ff5fd7 bold",
    "prompt-mark.shell": "#ff5fd7 bold",
    "spinner": "#5fd7ff bold",
    "spinner.text": "#5fd7ff",
    # Only the marker: the whole prompt area is "class:prompt", and the live line
    # drawn in it (`TerminalPrompt.live`) keeps the style the turn gave it.
    "prompt-mark": "ansicyan bold",
    "menu.title": "bold",
    "menu.selected": "ansicyan bold",
})


def build_key_bindings(controls: ReplControls) -> KeyBindings:
    bindings = KeyBindings()
    busy = Condition(controls.busy)

    @bindings.add("enter")
    def _submit(event):
        buffer = event.current_buffer
        state = buffer.complete_state
        if state is not None and state.current_completion is not None:
            buffer.apply_completion(state.current_completion)
            return
        if buffer.document.text_before_cursor.endswith("\\"):
            buffer.delete_before_cursor(1)
            buffer.insert_text("\n")
            return
        buffer.validate_and_handle()

    @bindings.add("escape", "enter")
    @bindings.add("c-j")
    def _newline(event):
        event.current_buffer.insert_text("\n")

    # Not eager: Alt+Enter arrives as Esc followed by Enter, and must still add a
    # line to a message typed during a turn instead of interrupting the turn.
    @bindings.add("escape", filter=busy)
    def _interrupt(event):
        buffer = event.current_buffer
        if buffer.complete_state is not None:
            buffer.cancel_completion()
            return
        controls.interrupt()

    @bindings.add("c-c")
    def _ctrl_c(event):
        buffer = event.current_buffer
        if buffer.text:
            buffer.reset()
        elif controls.busy():
            controls.interrupt()
        else:
            event.app.exit(exception=KeyboardInterrupt())

    # A terminal that pastes text with Ctrl+V keeps the key to itself (Windows
    # Terminal does), hence Alt+V too; these are Claude Code's keys.
    @bindings.add("c-v")
    @bindings.add("escape", "v")
    def _paste_image(event):
        event.app.create_background_task(controls.paste_image(event.current_buffer))

    @bindings.add("s-tab")
    def _cycle_mode(event):
        controls.cycle_mode()

    return bindings


def build_session(
    controls: ReplControls,
    *,
    history_path: str,
    commands: Callable[[], Iterable[tuple[str, str]]],
    project_root: Callable[[], str],
) -> PromptSession:
    # FileHistory appends to the file on every line sent; on a first run the
    # OpalaBot folder may not exist yet, and every Enter would then raise.
    try:
        os.makedirs(os.path.dirname(history_path) or ".", exist_ok=True)
    except OSError:
        pass
    session = PromptSession(
        history=FileHistory(history_path),
        completer=ReplCompleter(commands, project_root),
        complete_while_typing=True,
        multiline=True,
        key_bindings=build_key_bindings(controls),
        bottom_toolbar=controls.toolbar,
        lexer=ShellPrefixLexer(),
        refresh_interval=0.5,
        # The rules and the status line are for typing, not for the scrollback:
        # the REPL prints the line it read itself (`cli.InteractiveRepl.echo`).
        erase_when_done=True,
        prompt_continuation=lambda width, line_number, wrap_count: " " * width,
        style=_STYLE,
    )
    # Esc also starts Alt+key sequences; without a short timeout it would wait
    # half a second before interrupting.
    session.app.ttimeoutlen = 0.1
    return session


def import_readline_history(readline_path: str, history_path: str) -> None:
    """Carry the old `readline` history into the new file, once.

    The formats differ (prompt_toolkit stores `+line` entries), so the new file
    has a name of its own and starts from the old lines the first time.
    """
    if os.path.exists(history_path) or not os.path.exists(readline_path):
        return
    try:
        with open(readline_path, encoding="utf-8", errors="replace") as source:
            lines = [line.rstrip("\n") for line in source if line.strip()]
        os.makedirs(os.path.dirname(history_path) or ".", exist_ok=True)
        # FileHistory reads bytes and splits on "\n" alone: a "\r\n" written in
        # text mode on Windows would leave every entry ending in "\r".
        with open(history_path, "w", encoding="utf-8", newline="\n") as target:
            for line in lines[-2000:]:
                target.write(f"\n# imported\n+{line}\n")
    except OSError:
        pass


def format_elapsed(seconds: float) -> str:
    seconds = int(max(seconds, 0))
    return f"{seconds // 60}m{seconds % 60:02d}s" if seconds >= 60 else f"{seconds}s"


def monotonic() -> float:
    return time.monotonic()
