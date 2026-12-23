"""`opalabotcli import`: OpalaBot's setup comes in; OpalaBot's folder is never written."""

import hashlib
import json
import os
import sqlite3
import stat

import pytest

from opalabotcli import legacy_import, models_store
from opalabotcli.connectors import credentials, store as connector_store


def _snapshot(folder):
    """Every file under *folder* with its bytes' digest: what "unchanged" means."""
    found = {}
    for dirpath, _dirs, files in os.walk(folder):
        for name in files:
            path = os.path.join(dirpath, name)
            with open(path, "rb") as handle:
                found[os.path.relpath(path, folder)] = hashlib.sha256(handle.read()).hexdigest()
    return found


@pytest.fixture
def homes(tmp_path, monkeypatch):
    source = tmp_path / "opalabot-home"
    target = tmp_path / "opalabotcli-home"
    source.mkdir()
    target.mkdir()
    for module in (legacy_import, connector_store, credentials):
        monkeypatch.setattr(module, "get_opalabot_home", lambda: str(target))
    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", target / "models.json")
    models_store._invalidate_models_cache()

    db = sqlite3.connect(source / "sessions.db")
    db.execute("CREATE TABLE provider_connections (id TEXT PRIMARY KEY, label TEXT, provider TEXT, "
               "api_key TEXT, api_base TEXT, sort_order INTEGER)")
    db.execute("CREATE TABLE global_models (id TEXT PRIMARY KEY, provider TEXT, name TEXT, api_key TEXT, "
               "api_base TEXT, connection_id TEXT, is_default INTEGER, sort_order INTEGER, "
               "legacy_column TEXT)")
    db.execute("INSERT INTO provider_connections VALUES ('openrouter', 'OpenRouter', 'openrouter', "
               "'sk-or-secret', 'https://openrouter.ai/api/v1', 0)")
    db.execute("INSERT INTO global_models VALUES ('openrouter/free', 'openrouter', 'openrouter/free', '', '', "
               "'openrouter', 1, 0, 'only OpalaBot had this')")
    db.execute("INSERT INTO global_models VALUES ('ollama/qwen', 'ollama', 'qwen', '', '', '', 0, 1, '')")
    db.commit()
    db.close()

    (source / ".env").write_text("OPENAI_API_KEY=sk-source\nGROQ_API_KEY=gsk-source\n", encoding="utf-8")
    (target / ".env").write_text("OPENAI_API_KEY=sk-mine", encoding="utf-8")

    plugin = source / "mcp_plugins" / "gmail" / "bin" / "server"
    plugin.parent.mkdir(parents=True)
    plugin.write_text("#!/bin/sh\n", encoding="utf-8")
    (source / "mcp_connectors.json").write_text(json.dumps({"version": 1, "connectors": [
        {"id": "github", "name": "GitHub", "transport": "http", "url": "https://api.example.com/mcp",
         "auth": "oauth", "enabled": True},
        {"id": "gmail", "name": "Gmail", "transport": "stdio", "command": str(plugin), "enabled": True},
    ]}), encoding="utf-8")
    (source / "mcp" / "oauth").mkdir(parents=True)
    (source / "mcp" / "oauth" / "github.json").write_text('{"token": {"access_token": "t"}}', encoding="utf-8")
    return source, target


def test_the_catalog_keys_and_connectors_arrive(homes):
    source, target = homes
    report = legacy_import.run_import(str(source))

    assert report.added["connections"] == ["openrouter"]
    assert report.added["models"] == ["openrouter/free", "ollama/qwen"]
    models = {model["id"]: model for model in models_store.load_models()}
    assert set(models) == {"openrouter/free", "ollama/qwen"}
    assert models["openrouter/free"].get("is_default")
    connection = models_store.get_connection("openrouter")
    assert connection["api_key"] == "sk-or-secret"

    assert report.added["env_keys"] == ["GROQ_API_KEY"]
    assert report.skipped["env_keys"] == [("OPENAI_API_KEY", "already set here; kept as it is")]
    env = (target / ".env").read_text(encoding="utf-8")
    assert "OPENAI_API_KEY=sk-mine\n" in env and "=sk-source" not in env and "GROQ_API_KEY=gsk-source" in env

    assert report.added["connectors"] == ["github"]
    assert [c.id for c in connector_store.list_connectors()] == ["github"]
    assert report.added["credentials"] == ["github"]
    stored = credentials.credentials_path("github")
    assert json.loads(open(stored, encoding="utf-8").read())["token"]["access_token"] == "t"
    if os.name != "nt":
        assert stat.S_IMODE(os.stat(stored).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(target / ".env").st_mode) == 0o600


def test_a_connector_that_runs_from_opalabots_folder_is_reported_not_imported(homes):
    source, _target = homes
    report = legacy_import.run_import(str(source))
    reasons = dict(report.skipped["connectors"])
    assert "gmail" in reasons and "OpalaBot's data folder" in reasons["gmail"]


def test_the_source_folder_is_never_written(homes):
    source, _target = homes
    # A WAL database is the case where even opening it read-only can create files.
    db = sqlite3.connect(source / "sessions.db")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("INSERT INTO global_models (id, provider, name) VALUES ('wal/model', 'ollama', 'w')")
    db.commit()
    before = _snapshot(source)
    assert "sessions.db-wal" in before
    report = legacy_import.run_import(str(source))
    # Compared while OpalaBot's connection is still open: closing it checkpoints the WAL.
    assert _snapshot(source) == before
    db.close()
    assert "wal/model" in report.added["models"]


def _setup_here(target):
    return (
        models_store.load_models(),
        models_store.load_connections(),
        (target / ".env").read_text(encoding="utf-8"),
        [c.to_dict() for c in connector_store.list_connectors()],
    )


def test_a_second_import_changes_nothing(homes):
    source, target = homes
    legacy_import.run_import(str(source))
    after_first = _setup_here(target)
    report = legacy_import.run_import(str(source))
    assert not any(report.added.values())
    assert _setup_here(target) == after_first


def test_an_existing_entry_is_kept_and_the_default_is_not_doubled(homes):
    source, _target = homes
    models_store.save_models([{"id": "mine/model", "provider": "ollama", "name": "m", "is_default": True}])
    models_store.save_connections([{"id": "openrouter", "label": "Mine", "provider": "openrouter",
                                    "api_key": "sk-mine", "api_base": "https://openrouter.ai/api/v1"}])
    report = legacy_import.run_import(str(source))
    assert ("openrouter", "already in the catalog here; kept as it is") in report.skipped["connections"]
    assert models_store.get_connection("openrouter")["api_key"] == "sk-mine"
    defaults = [m["id"] for m in models_store.load_models() if m.get("is_default")]
    assert defaults == ["mine/model"]


def test_a_dry_run_changes_nothing_here(homes):
    source, target = homes
    before = _snapshot(target)
    report = legacy_import.run_import(str(source), dry_run=True)
    assert report.added["models"] == ["openrouter/free", "ollama/qwen"]
    assert report.added["connectors"] == ["github"]
    assert _snapshot(target) == before


def test_importing_from_its_own_folder_is_refused(homes):
    _source, target = homes
    with pytest.raises(legacy_import.LegacyImportError, match="own data folder"):
        legacy_import.run_import(str(target))


def test_a_missing_source_is_an_error(homes, tmp_path):
    with pytest.raises(legacy_import.LegacyImportError, match="No OpalaBot data folder"):
        legacy_import.run_import(str(tmp_path / "absent"))


def test_the_default_source_is_where_opalabot_keeps_its_data(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("OPALABOT_HOME", raising=False)
    assert legacy_import.default_source_home() == str(tmp_path / ".opalabot")
    (tmp_path / ".opalabothome").write_text(str(tmp_path / "custom") + "\n", encoding="utf-8")
    assert legacy_import.default_source_home() == str(tmp_path / "custom")
    monkeypatch.setenv("OPALABOT_HOME", str(tmp_path / "env"))
    assert legacy_import.default_source_home() == str(tmp_path / "env")


def test_the_command_reports_in_json(homes, capsys):
    source, _target = homes
    assert legacy_import.main(["--from", str(source), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["added"]["connectors"] == ["github"]
    assert {"id": "OPENAI_API_KEY", "reason": "already set here; kept as it is"} in report["skipped"]["env_keys"]
    # Secrets are counted by name, never printed.
    assert "sk-or-secret" not in json.dumps(report) and "gsk-source" not in json.dumps(report)


def test_version_json_names_the_contract():
    from opalabotcli import CONTRACT_VERSION, __version__
    from opalabotcli.cli import version_text

    assert json.loads(version_text(as_json=True)) == {
        "name": "opalabotcli", "version": __version__, "contract": CONTRACT_VERSION}
    assert version_text() == f"OpalaBot CLI {__version__}"
