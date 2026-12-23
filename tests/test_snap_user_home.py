"""Under snap, user-facing default locations must be the real home.

Inside a snap ``~`` is ``~/snap/<name>/<revision>``. A project created there
(the directory picker's default, and ``~/OpalaBotPilot``) was stored by its
absolute path, so after the next refresh it pointed at the previous revision's
directory, which AppArmor makes read-only: creating a file in the project then
failed with a read-only error.
"""

import json
import os
from unittest.mock import AsyncMock

import pytest

from opalabotcli import config


@pytest.fixture
def snap_env(monkeypatch, tmp_path):
    real_home = tmp_path / "real-home"
    real_home.mkdir()
    revision_home = tmp_path / "real-home" / "snap" / "opalabotcli" / "48"
    revision_home.mkdir(parents=True)
    monkeypatch.setenv("SNAP_NAME", "opalabotcli")
    monkeypatch.setenv("SNAP_REAL_HOME", str(real_home))
    monkeypatch.setenv("HOME", str(revision_home))
    monkeypatch.setenv("OPALABOTCLI_HOME", str(revision_home / ".opalabotcli"))
    return real_home


def test_user_home_is_the_real_home_under_snap(snap_env):
    assert config.user_home_dir() == str(snap_env)
    assert config.expand_user_path("~/OpalaBotPilot") == str(snap_env / "OpalaBotPilot")
    assert config.expand_user_path("~") == str(snap_env)


def test_user_home_is_plain_home_outside_snap(monkeypatch, tmp_path):
    monkeypatch.delenv("SNAP_NAME", raising=False)
    monkeypatch.setenv("SNAP_REAL_HOME", "/ignored")
    monkeypatch.setenv("HOME", str(tmp_path))

    assert config.user_home_dir() == str(tmp_path)
    assert config.expand_user_path("~/p") == str(tmp_path / "p")
    assert config.expand_user_path("/abs/p") == "/abs/p"


def test_the_home_directory_itself_is_refused_as_a_project_folder_under_snap(snap_env, monkeypatch):
    """The `home` plug allows files in `~` but not `~/.opalabotcli`.

    Stands in for the AppArmor denial by making `.opalabotcli` unwritable to
    creation (a regular file in its place); the hint must name the snap rule.
    """
    (snap_env / ".opalabotcli").write_text("")

    message = config.project_dir_error(str(snap_env))

    assert "as a project folder" in message
    assert "snap 'home' interface" in message
    assert config.project_dir_error(str(snap_env / "Thesis")) == ""


async def _post(server, path, payload):
    await server.route_api("POST", path, {}, {}, json.dumps(payload).encode("utf-8"), AsyncMock())


