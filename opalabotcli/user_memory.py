"""What the agent knows about the user across projects (PROJECT_DESIGN 2.36).

Two layers sit above a project's own instructions and core memory:

* **User instructions** -- ``<opalabotcli home>/AGENTS.md``, written by the user and
  read on every turn of every project, the way ``~/.claude/CLAUDE.md`` is for
  Claude Code. The agent never writes it.
* **User memory** -- short entries the agent records about the user (with the
  user's approval of each one) or the user adds in Settings > Memory. A project
  takes part only when its ``user_memory_mode`` says so: ``off`` (the default)
  neither reads nor writes it, ``read`` renders it into the prompt, ``write``
  also offers the agent the tools that change it.

Entries are rows, not one text column, so each carries where it came from
(project, chat, time, author). That provenance is what lets an edited question
take back what its discarded turn wrote (`remove_written_since`), the same
guarantee per-chat core memory has through `core_memory_snapshot`; a single
text blob could not tell one turn's entry from another's.

The memory is rendered into the prompt of every participating project on every
request, so its size is capped (`USER_MEMORY_MAX_CHARS`). A write that would pass
the cap is refused with the way out (remove entries), never truncated.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

#: A project's participation in user memory. "off" is the default: a project the
#: user never opted in does not see, and cannot leak into, what other projects
#: taught the agent.
USER_MEMORY_MODES = ("off", "read", "write")
DEFAULT_USER_MEMORY_MODE = "off"

#: Characters the rendered memory may take in the prompt, across all entries.
#: About 1,000 tokens: paid on every request of every participating project.
USER_MEMORY_MAX_CHARS = 4_000
#: One entry is one fact, not a document.
USER_MEMORY_ENTRY_MAX_CHARS = 500

AUTHOR_AGENT = "agent"
AUTHOR_USER = "user"

#: The user's own instructions file, in the OpalaBot home directory.
USER_INSTRUCTIONS_FILE = "AGENTS.md"
#: Same ceiling as a project's AGENTS.md (memgpt_runtime.PROJECT_INSTRUCTIONS_MAX_CHARS).
USER_INSTRUCTIONS_MAX_CHARS = 40_000


class UserMemoryError(ValueError):
    """A change to user memory that was refused, with the reason to show."""


def normalize_mode(value) -> str:
    """The stored mode, or the default for anything that is not one.

    For values read back from the database. Input from a request is validated
    with `require_mode` instead, so a typo is refused rather than turned off.
    """
    mode = str(value or "").strip().lower()
    return mode if mode in USER_MEMORY_MODES else DEFAULT_USER_MEMORY_MODE


def require_mode(value) -> str:
    mode = str(value or "").strip().lower()
    if mode not in USER_MEMORY_MODES:
        raise UserMemoryError(
            f"user_memory_mode must be one of {', '.join(USER_MEMORY_MODES)}; got {value!r}."
        )
    return mode


def _now() -> str:
    # The format of project_history.timestamp, so the two compare as strings.
    return datetime.now(timezone.utc).isoformat()


def init_schema(conn: sqlite3.Connection) -> None:
    """Create the table. Called from `project._init_schema`, in the same database.

    No foreign key to `projects`: an entry is about the user, and outlives the
    project it was learned in. `source_project` is provenance only.
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_memory (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            content        TEXT NOT NULL,
            author         TEXT NOT NULL DEFAULT 'agent',
            source_project TEXT NOT NULL DEFAULT '',
            source_chat_id TEXT NOT NULL DEFAULT '',
            created_at     TEXT NOT NULL,
            updated_at     TEXT NOT NULL,
            deleted_at     TEXT NOT NULL DEFAULT ''
        )
        """
    )


def render_entry(entry: dict) -> str:
    """One entry as the prompt shows it; the id is what `forget_user_memory` takes."""
    return f"- [#{entry['id']}] {entry['content']}"


def render_entries(entries: list[dict]) -> str:
    return "\n".join(render_entry(e) for e in entries)


def _rendered_size(contents: list[str]) -> int:
    # A placeholder id of the widest plausible width keeps the estimate on the
    # safe side without knowing the id a new row will get.
    return sum(len(f"- [#{'9' * 6}] {c}") + 1 for c in contents)


def _clean_content(content) -> str:
    text = " ".join(str(content or "").split())
    if not text:
        raise UserMemoryError("A user memory entry cannot be empty.")
    if len(text) > USER_MEMORY_ENTRY_MAX_CHARS:
        raise UserMemoryError(
            f"A user memory entry holds at most {USER_MEMORY_ENTRY_MAX_CHARS} characters "
            f"(this one has {len(text)}). Keep one short fact per entry."
        )
    return text


def _row_dict(row) -> dict:
    return {
        "id": int(row["id"]),
        "content": row["content"],
        "author": row["author"],
        "source_project": row["source_project"],
        "source_chat_id": row["source_chat_id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


_SCHEMA_READY: set[str] = set()


class UserMemoryStore:
    """User memory in the sessions database (the one `ProjectStore` uses)."""

    def __init__(self, db_path: str | None = None):
        from .project import _conn, _init_schema
        from .config import DEFAULT_DB_PATH

        self.db_path = db_path or DEFAULT_DB_PATH
        self._conn = _conn
        # Built on every prompt render; the schema needs creating once per
        # database and process, not once per call.
        if self.db_path not in _SCHEMA_READY:
            _init_schema(self.db_path)
            _SCHEMA_READY.add(self.db_path)

    def list(self) -> list[dict]:
        with self._conn(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM user_memory WHERE deleted_at = '' ORDER BY id"
            ).fetchall()
        return [_row_dict(r) for r in rows]

    def usage(self, entries: list[dict] | None = None) -> dict:
        entries = self.list() if entries is None else entries
        return {
            "used_chars": len(render_entries(entries)),
            "max_chars": USER_MEMORY_MAX_CHARS,
            "entry_max_chars": USER_MEMORY_ENTRY_MAX_CHARS,
        }

    def _check_budget(self, conn, content: str, *, replacing: int | None = None) -> None:
        rows = conn.execute(
            "SELECT id, content FROM user_memory WHERE deleted_at = ''"
        ).fetchall()
        contents = [r["content"] for r in rows if replacing is None or int(r["id"]) != replacing]
        if _rendered_size([*contents, content]) > USER_MEMORY_MAX_CHARS:
            raise UserMemoryError(
                f"User memory is full ({USER_MEMORY_MAX_CHARS} characters, shown in every "
                "request of every project that uses it). Remove entries that no longer hold "
                "(forget_user_memory, or Settings > Memory) before adding this one."
            )

    def add(
        self,
        content: str,
        *,
        author: str = AUTHOR_AGENT,
        source_project: str = "",
        source_chat_id: str = "",
    ) -> dict:
        text = _clean_content(content)
        if author not in (AUTHOR_AGENT, AUTHOR_USER):
            raise UserMemoryError(f"Unknown author {author!r}.")
        now = _now()
        with self._conn(self.db_path) as conn:
            # BEGIN IMMEDIATE: the budget check and the insert are one step, so two
            # projects writing at once cannot both pass a check meant for one.
            conn.execute("BEGIN IMMEDIATE")
            self._check_budget(conn, text)
            cursor = conn.execute(
                "INSERT INTO user_memory (content, author, source_project, source_chat_id, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?)",
                (text, author, source_project or "", source_chat_id or "", now, now),
            )
            row = conn.execute("SELECT * FROM user_memory WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return _row_dict(row)

    def update(self, entry_id: int, content: str) -> dict:
        """Change an entry's text. The user's edit makes the entry the user's own:
        an edited question no longer takes it back (`remove_written_since`)."""
        text = _clean_content(content)
        with self._conn(self.db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            if self._active(conn, entry_id) is None:
                raise UserMemoryError(f"There is no user memory entry #{entry_id}.")
            self._check_budget(conn, text, replacing=int(entry_id))
            conn.execute(
                "UPDATE user_memory SET content = ?, author = ?, updated_at = ? WHERE id = ?",
                (text, AUTHOR_USER, _now(), int(entry_id)),
            )
            row = conn.execute("SELECT * FROM user_memory WHERE id = ?", (int(entry_id),)).fetchone()
        return _row_dict(row)

    def remove(self, entry_id: int) -> dict:
        """Soft-delete an entry and return it. Unknown or removed ids are refused."""
        with self._conn(self.db_path) as conn:
            row = self._active(conn, entry_id)
            if row is None:
                raise UserMemoryError(f"There is no user memory entry #{entry_id}.")
            conn.execute(
                "UPDATE user_memory SET deleted_at = ? WHERE id = ?", (_now(), int(entry_id))
            )
        return _row_dict(row)

    @staticmethod
    def _active(conn, entry_id):
        try:
            key = int(entry_id)
        except (TypeError, ValueError):
            raise UserMemoryError(f"A user memory entry id is a number; got {entry_id!r}.")
        return conn.execute(
            "SELECT * FROM user_memory WHERE id = ? AND deleted_at = ''", (key,)
        ).fetchone()


def remove_written_since(conn, project: str, chat_id: str, since: str) -> int:
    """Take back what the agent recorded in *chat_id* of *project* from *since* on.

    Called inside `ProjectStore.supersede_chat_history_from_message`, on its
    connection: an edited question discards its turn and every later one, and an
    entry one of them recorded must not outlive the conversation that taught it
    -- in this project or in any other. Memory is written only inside a turn,
    after its question is stored, so the edited question's timestamp is the
    boundary. Entries the user wrote or edited are theirs and are kept.
    """
    cursor = conn.execute(
        """
        UPDATE user_memory SET deleted_at = ?
        WHERE source_project = ? AND source_chat_id = ? AND author = ?
          AND created_at >= ? AND deleted_at = ''
        """,
        (_now(), project, chat_id, AUTHOR_AGENT, since),
    )
    return cursor.rowcount


def rename_project(conn, old_name: str, new_name: str) -> None:
    """Keep provenance pointing at a renamed project (`ProjectStore.rename`)."""
    conn.execute(
        "UPDATE user_memory SET source_project = ? WHERE source_project = ?",
        (new_name, old_name),
    )


# --- user instructions file -------------------------------------------------

def user_instructions_path() -> Path:
    from .config import get_opalabot_home
    return Path(get_opalabot_home()) / USER_INSTRUCTIONS_FILE


def read_user_instructions() -> str:
    """The file's text, or "" when there is none. Read errors propagate."""
    path = user_instructions_path()
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


def write_user_instructions(text: str) -> Path:
    """Replace the file. Empty text removes it, so "no file" and "cleared" agree."""
    from .atomic_file import write_text_atomic

    path = user_instructions_path()
    content = str(text or "")
    if not content.strip():
        if path.exists():
            os.remove(path)
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(str(path), content)
    return path
