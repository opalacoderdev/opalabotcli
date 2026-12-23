"""Text files as the connected editor holds them.

A front-end that is an editor may keep unsaved text for a file, and wants the
agent's writes to go through it so its open tabs follow them (over ACP: the
client's ``fs/read_text_file`` and ``fs/write_text_file``, contract §3.1). It
installs a `TextFileClient` for the turn with `set_text_file_client`; the file
tools (`tools.read_file`, `edit_file`, ...) then read and write through it.
Without one they use the disk, as always.

A failure of the client is raised as `TextFileError` and reaches the model as
the tool's error. It never falls back to the disk: the saved file may be older
than what the user sees, and an edit made on it would lose their changes.
"""

from __future__ import annotations

from typing import Protocol


class TextFileError(OSError):
    """The editor could not read or write a file."""


class TextFileClient(Protocol):
    """What an editor front-end provides. Called from the tools' worker threads."""

    def reads(self, path: str) -> bool:
        """Whether *path* (absolute) is read through the editor."""

    def writes(self, path: str) -> bool:
        """Whether *path* (absolute) is written through the editor."""

    def read(self, path: str) -> str:
        """The current text of *path*; raises `TextFileError`."""

    def write(self, path: str, text: str) -> None:
        """Replace the text of *path*; raises `TextFileError`."""


_client: TextFileClient | None = None


def set_text_file_client(client: TextFileClient | None) -> None:
    """Install the editor's file access for the turn about to run (None: the disk)."""
    global _client
    _client = client


def read_by_editor(path: str) -> bool:
    return _client is not None and _client.reads(path)


def editor_text(path: str) -> str | None:
    """The editor's text of *path*, or None when the file is read from the disk."""
    client = _client
    if client is None or not client.reads(path):
        return None
    return client.read(path)


def write_through_editor(path: str, text: str) -> bool:
    """Write *path* through the editor; False when the caller must write the disk."""
    client = _client
    if client is None or not client.writes(path):
        return False
    client.write(path, text)
    return True
