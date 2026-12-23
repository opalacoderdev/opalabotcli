"""The desktop window reopens the project it had open last.

The choice used to live in localStorage, which is per origin. The origin
carries the server port, and the port probe treated a port still holding
TIME_WAIT connections from the previous run as taken, so closing and quickly
reopening the app moved it to 3001, 3002, ... — each with its own stale
``lastActiveProject``. The value is now owned by the backend, and the probe
uses the listener's bind semantics.
"""

import asyncio
import json
import os
import socket
from unittest.mock import AsyncMock

import pytest

from opalabotcli.ui_settings import load_ui_settings


def _capture(server):
    responses = []
    server.send_response = lambda _w, code, body, ct="text/plain": responses.append(
        (code, json.loads(body.decode("utf-8")))
    )
    return responses


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ── Interface preferences (formerly localStorage) ──────────────────────────


def test_legacy_import_runs_once_and_never_overwrites(tmp_path, monkeypatch):
    from opalabotcli.ui_settings import load_client_prefs, update_client_prefs

    monkeypatch.setattr("opalabotcli.ui_settings._SETTINGS_PATH", tmp_path / "ui_settings.json")
    update_client_prefs({"theme": "dark"})

    assert update_client_prefs(
        {"theme": "light", "chatZoom": "1.2", "lastActiveProject": "paper_a", "uiLanguage": "en"},
        legacy_import=True,
    ) is True
    stored = load_client_prefs()
    # A key already owned by the backend wins; the rest is imported, except the
    # keys that are not interface preferences.
    assert stored == {"prefs": {"theme": "dark", "chatZoom": "1.2"}, "imported": True}
    assert load_ui_settings()["last_active_project"] == "paper_a"

    # A second window — possibly on another port, with an older copy — is ignored.
    assert update_client_prefs({"chatZoom": "2.0", "editorMinimap": "off"}, legacy_import=True) is False
    assert load_client_prefs()["prefs"] == {"theme": "dark", "chatZoom": "1.2"}


def test_legacy_import_keeps_a_recorded_last_project(tmp_path, monkeypatch):
    from opalabotcli.ui_settings import save_ui_settings, update_client_prefs

    monkeypatch.setattr("opalabotcli.ui_settings._SETTINGS_PATH", tmp_path / "ui_settings.json")
    save_ui_settings({"last_active_project": "current"})
    update_client_prefs({"lastActiveProject": "older"}, legacy_import=True)
    assert load_ui_settings()["last_active_project"] == "current"
