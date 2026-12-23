"""``opalabotcli import``: bring an OpalaBot setup into opalabotcli.

What is imported (docs/specs/gui_cli_contract.md §9):

* the model catalog and the provider connections, with their API keys
  (tables ``global_models`` and ``provider_connections`` of ``sessions.db``);
* the API keys of OpalaBot's global ``.env``;
* the MCP connectors (``mcp_connectors.json``) with their OAuth credentials
  (``mcp/oauth/<id>.json``).

The source is never written. Its database is copied to a temporary folder and
read from the copy, so not even SQLite's journal files are created next to it.
The two homes must differ: opalabotcli's catalog format will evolve, and
writing it into OpalaBot's home could break the desktop app.

Nothing that already exists here is overwritten. A model, connection, key or
connector whose id (or variable name) is taken is kept as it is and reported,
so running the import twice changes nothing the second time.

A connector that runs a program inside the source home (an MCP plugin that
OpalaBot's Asset Store installed there) is not imported: it would execute out
of OpalaBot's installation. It is reported, so the plugin can be installed
again from opalabotcli's store.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field

from .config import get_opalabot_home

#: OpalaBot's own environment variable and pointer file for a custom data folder.
SOURCE_HOME_ENV = "OPALABOT_HOME"
SOURCE_POINTER_FILE = ".opalabothome"
SOURCE_DEFAULT_DIRNAME = ".opalabot"

_TABLES = ("provider_connections", "global_models")


class LegacyImportError(Exception):
    """The import cannot run; nothing was changed."""


@dataclass
class ImportReport:
    source: str
    target: str
    dry_run: bool = False
    added: dict[str, list[str]] = field(default_factory=lambda: {
        "connections": [], "models": [], "env_keys": [], "connectors": [], "credentials": []})
    skipped: dict[str, list[tuple[str, str]]] = field(default_factory=lambda: {
        "connections": [], "models": [], "env_keys": [], "connectors": [], "credentials": []})

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "target": self.target,
            "dry_run": self.dry_run,
            "added": self.added,
            "skipped": {kind: [{"id": key, "reason": reason} for key, reason in items]
                        for kind, items in self.skipped.items()},
        }


def default_source_home() -> str:
    """OpalaBot's data folder, resolved as OpalaBot resolves it."""
    if os.environ.get(SOURCE_HOME_ENV):
        return os.environ[SOURCE_HOME_ENV]
    pointer = pathlib.Path.home() / SOURCE_POINTER_FILE
    try:
        if pointer.exists():
            custom = pointer.read_text(encoding="utf-8").strip()
            if custom:
                return custom
    except OSError:
        pass
    return str(pathlib.Path.home() / SOURCE_DEFAULT_DIRNAME)


def _same_folder(a: str, b: str) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def _inside(path: str, folder: str) -> bool:
    try:
        path = os.path.normcase(os.path.realpath(path))
        folder = os.path.normcase(os.path.realpath(folder))
        return os.path.commonpath([path, folder]) == folder
    except ValueError:
        return False


# ─── Catalog ─────────────────────────────────────────────────────────────────

def _read_source_tables(source: str) -> dict[str, list[dict]]:
    """The rows of the catalog tables, read from a private copy of the database."""
    db = os.path.join(source, "sessions.db")
    if not os.path.isfile(db):
        return {table: [] for table in _TABLES}
    with tempfile.TemporaryDirectory(prefix="opalabotcli-import-") as scratch:
        copy = os.path.join(scratch, "sessions.db")
        shutil.copyfile(db, copy)
        # Committed transactions not yet checkpointed live in the WAL file.
        if os.path.isfile(db + "-wal"):
            shutil.copyfile(db + "-wal", copy + "-wal")
        conn = sqlite3.connect(copy)
        conn.row_factory = sqlite3.Row
        try:
            present = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            rows = {}
            for table in _TABLES:
                if table not in present:
                    rows[table] = []
                    continue
                order = "sort_order, id" if "sort_order" in _columns(conn, table) else "id"
                rows[table] = [dict(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY {order}")]
            return rows
        finally:
            conn.close()


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


def _import_catalog(rows: dict[str, list[dict]], report: ImportReport) -> None:
    from . import models_store

    if report.dry_run:
        # A dry run must not even create the catalog: read what is there, if anything.
        db_path = models_store._resolve_db_path()
        if not db_path.is_file():
            for table, kind in (("provider_connections", "connections"), ("global_models", "models")):
                report.added[kind].extend(str(row["id"]) for row in rows[table] if row.get("id"))
            return
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    else:
        conn = models_store._connect()
    try:
        present = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        has_default = ("global_models" in present and conn.execute(
            "SELECT 1 FROM global_models WHERE is_default = 1").fetchone() is not None)
        for table, kind in (("provider_connections", "connections"), ("global_models", "models")):
            columns = set(_columns(conn, table)) if table in present else set()
            taken = {row[0] for row in conn.execute(f"SELECT id FROM {table}")} if table in present else set()
            for row in rows[table]:
                row_id = str(row.get("id") or "")
                if not row_id:
                    continue
                if row_id in taken:
                    report.skipped[kind].append((row_id, "already in the catalog here; kept as it is"))
                    continue
                # A NULL takes the column's default here, which a NOT NULL column needs.
                values = {key: value for key, value in row.items() if key in columns and value is not None}
                if table == "global_models" and values.get("is_default"):
                    if has_default:
                        values["is_default"] = 0
                    else:
                        has_default = True
                if not report.dry_run:
                    names = ", ".join(values)
                    marks = ", ".join("?" for _ in values)
                    conn.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})", tuple(values.values()))
                taken.add(row_id)
                report.added[kind].append(row_id)
        if not report.dry_run:
            conn.commit()
    finally:
        conn.close()
    if not report.dry_run:
        models_store._invalidate_models_cache()


# ─── Global .env ─────────────────────────────────────────────────────────────

def _env_entries(path: str) -> list[tuple[str, str]]:
    """``(name, line)`` of each assignment in a dotenv file, in order."""
    entries = []
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                name = stripped.split("=", 1)[0].strip()
                if name.startswith("export "):
                    name = name[len("export "):].strip()
                if name:
                    entries.append((name, line if line.endswith("\n") else line + "\n"))
    except FileNotFoundError:
        pass
    return entries


def _import_env(source: str, target: str, report: ImportReport) -> None:
    source_env = os.path.join(source, ".env")
    target_env = os.path.join(target, ".env")
    present = {name for name, _line in _env_entries(target_env)}
    new_lines = []
    for name, line in _env_entries(source_env):
        if name in present:
            report.skipped["env_keys"].append((name, "already set here; kept as it is"))
            continue
        present.add(name)
        new_lines.append(line)
        report.added["env_keys"].append(name)
    if new_lines and not report.dry_run:
        os.makedirs(target, exist_ok=True)
        existing = ""
        if os.path.isfile(target_env):
            with open(target_env, encoding="utf-8") as handle:
                existing = handle.read()
        if existing and not existing.endswith("\n"):
            existing += "\n"
        from .atomic_file import write_text_atomic
        write_text_atomic(target_env, existing + "".join(new_lines), mode=0o600)


# ─── MCP connectors ──────────────────────────────────────────────────────────

def _runs_from(item: dict, folder: str) -> bool:
    candidates = [item.get("command") or "", item.get("cwd") or "", *(item.get("args") or [])]
    return any(isinstance(value, str) and value and os.path.isabs(value) and _inside(value, folder)
               for value in candidates)


def _import_connectors(source: str, report: ImportReport) -> None:
    from .connectors import credentials, store

    path = os.path.join(source, "mcp_connectors.json")
    if not os.path.isfile(path):
        return
    try:
        with open(path, encoding="utf-8") as handle:
            document = json.load(handle)
        items = document.get("connectors") if isinstance(document, dict) else None
        if not isinstance(items, list):
            raise ValueError("missing 'connectors' list")
    except (OSError, ValueError) as exc:
        raise LegacyImportError(f"OpalaBot's connector registry {path} cannot be read ({exc}).") from exc

    candidates = []
    for item in items:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        if _runs_from(item, source):
            report.skipped["connectors"].append((
                str(item["id"]),
                "runs a program installed in OpalaBot's data folder; install it again from this store",
            ))
            continue
        candidates.append(item)

    if report.dry_run:
        taken = {connector.id for connector in store.list_connectors()}
        for item in candidates:
            if item["id"] in taken:
                report.skipped["connectors"].append((item["id"], "already registered here; kept as it is"))
            else:
                report.added["connectors"].append(item["id"])
        return

    added, skipped = store.add_imported(candidates)
    report.added["connectors"].extend(added)
    report.skipped["connectors"].extend(skipped)
    for connector_id in added:
        origin = os.path.join(source, "mcp", "oauth", f"{connector_id}.json")
        if not os.path.isfile(origin):
            continue
        destination = credentials.credentials_path(connector_id)
        if os.path.exists(destination):
            report.skipped["credentials"].append((connector_id, "already stored here; kept as it is"))
            continue
        os.makedirs(os.path.dirname(destination), mode=0o700, exist_ok=True)
        with open(origin, encoding="utf-8") as handle:
            text = handle.read()
        from .atomic_file import write_text_atomic
        write_text_atomic(destination, text, mode=0o600)
        report.added["credentials"].append(connector_id)


# ─── Entry point ─────────────────────────────────────────────────────────────

def run_import(source: str | None = None, *, dry_run: bool = False) -> ImportReport:
    """Import OpalaBot's setup from *source* (default: OpalaBot's data folder)."""
    source = os.path.abspath(os.path.expanduser(source or default_source_home()))
    target = os.path.abspath(get_opalabot_home())
    if not os.path.isdir(source):
        raise LegacyImportError(f"No OpalaBot data folder at {source}. Name one with --from.")
    if _same_folder(source, target):
        raise LegacyImportError(
            f"The source {source} is opalabotcli's own data folder. opalabotcli does not share "
            "OpalaBot's folder; point OPALABOTCLI_HOME elsewhere or name another source with --from."
        )
    report = ImportReport(source=source, target=target, dry_run=dry_run)
    _import_catalog(_read_source_tables(source), report)
    _import_env(source, target, report)
    _import_connectors(source, report)
    return report


# ─── Command line ────────────────────────────────────────────────────────────

_KIND_LABELS = (
    ("connections", "provider connections"),
    ("models", "models"),
    ("env_keys", "keys from .env"),
    ("connectors", "MCP connectors"),
    ("credentials", "connector credentials"),
)


def main(argv: list[str]) -> int:
    """``opalabotcli import [--from DIR] [--dry-run] [--json]``."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="opalabotcli import",
        description=(
            "Copy OpalaBot's model catalog, provider connections, API keys and MCP connectors "
            "into opalabotcli. OpalaBot's folder is only read; nothing here is overwritten."
        ),
    )
    parser.add_argument("--from", dest="source", metavar="DIR",
                        help="OpalaBot's data folder (default: $OPALABOT_HOME, ~/.opalabothome, or ~/.opalabot)")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be imported, changing nothing")
    parser.add_argument("--json", action="store_true", help="Print the report as JSON")
    args = parser.parse_args(argv)
    try:
        report = run_import(args.source, dry_run=args.dry_run)
    except LegacyImportError as exc:
        if args.json:
            print(json.dumps({"error": str(exc)}))
        else:
            print(f"Error: {exc}")
        return 1
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 0
    verb = "Would import" if report.dry_run else "Imported"
    print(f"{verb} from {report.source} into {report.target}:")
    for kind, label in _KIND_LABELS:
        added, skipped = report.added[kind], report.skipped[kind]
        if not added and not skipped:
            continue
        print(f"  {label}: {len(added)} {'to add' if report.dry_run else 'added'}"
              + (f" ({', '.join(added)})" if added else ""))
        for key, reason in skipped:
            print(f"    not imported: {key} -- {reason}")
    if not any(report.added.values()) and not any(report.skipped.values()):
        print("  nothing to import.")
    return 0
