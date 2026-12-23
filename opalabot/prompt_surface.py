"""Keep the terminal's own commands out of replies read elsewhere.

The chat-orchestrator's SKILL bodies are written once and read by every
front-end, but the **terminal commands** (``cli_commands.CommandRegistry``
marks them ``cli_only``) exist only in the interactive terminal. A turn whose
reply is read elsewhere -- a background monitor's turn -- must not be told it
can use them: it would spend context describing them and invite the model to
report a capability the user does not have there.

The surface is decided by ``agent_stdin.reply_surface``: the command-line
interface installs it (``cli_render.install``).

Filtering is by the *subject* of each item -- the first backticked name in a
bullet, a table row or a comma-separated list entry -- because that is how the
list shapes in the bodies are written. A line that merely mentions a name in
passing keeps its own subject, so nothing that belongs to this surface is
dropped.
"""

from __future__ import annotations

import re

#: The first backticked name of an item: `/project [new]`, `read_file`.
_SUBJECT_RE = re.compile(r"`([A-Za-z_/][\w./-]*)[^`]*`")

_BULLET_RE = re.compile(r"^\s*[*-]\s")

_TABLE_ROW_RE = re.compile(r"^\s*\|")


def is_terminal_surface() -> bool:
    """Whether the replies of this run are read in a terminal."""
    from .agent_stdin import REPLY_SURFACE_TERMINAL, reply_surface

    return reply_surface() == REPLY_SURFACE_TERMINAL


def cli_only_command_names() -> frozenset[str]:
    """Every command name the desktop chat refuses, aliases included."""
    from .cli_commands import _registry

    return frozenset(name for name in _registry.names() if _registry.is_cli_only(name))


def _subject(text: str) -> str:
    match = _SUBJECT_RE.search(text)
    return match.group(1) if match else ""


def _split_top_level(line: str) -> list[str]:
    """Split a comma-separated list, ignoring commas inside brackets."""
    parts, depth, start = [], 0, 0
    for index, char in enumerate(line):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        elif char == "," and depth == 0:
            parts.append(line[start:index])
            start = index + 1
    parts.append(line[start:])
    return parts


def strip_items(text: str, removed: frozenset[str] | set[str]) -> str:
    """Remove every bullet and list entry whose subject is in *removed*.

    Fenced code blocks are left alone: an example of what to type is not a list
    of what is available.
    """
    if not removed:
        return text
    lines, in_fence = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            lines.append(line)
            continue
        if in_fence or "`" not in line:
            lines.append(line)
            continue
        # A bullet or table row whose subject is removed goes entirely; one that
        # survives is still filtered inside, because a bullet can carry a
        # comma-separated list of its own ("neither is any tool of yours:
        # `read_file`, …").
        if (_BULLET_RE.match(line) or _TABLE_ROW_RE.match(line)) and _subject(line) in removed:
            continue
        segments = _split_top_level(line)
        if len(segments) < 2:
            lines.append(line)
            continue
        kept = [s for s in segments if _subject(s) not in removed]
        if len(kept) == len(segments):
            lines.append(line)
            continue
        joined = ",".join(kept).strip()
        # Keeping a separator's spacing: entries are written ", " apart, and the
        # split above cuts before the space.
        lines.append(re.sub(r"\s*,\s*", ", ", joined) if joined else "")
    return "\n".join(lines)


def body_for_surface(body: str) -> str:
    """The orchestrator body with the terminal's commands removed off the terminal."""
    if is_terminal_surface():
        return body
    return strip_items(body, cli_only_command_names())
