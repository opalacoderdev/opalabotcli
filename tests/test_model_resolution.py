"""Where a model comes from: the user's choices first, files last and announced, never a built-in one."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from opalabotcli import config


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """No agents.yaml, no OPALABOTCLI_MODEL, no session, no catalog default, no queued notice."""
    import opalabotcli.tools as tools_mod

    monkeypatch.delenv("OPALABOTCLI_MODEL", raising=False)
    monkeypatch.setattr(config, "_agents_yaml_files", lambda: [])
    monkeypatch.setattr(tools_mod, "_PROJECT_SESSION", None)
    monkeypatch.setattr("opalabotcli.models_store.get_default_model_id", lambda: "")
    config.drain_model_notices()
    yield
    config.drain_model_notices()


def _yaml(monkeypatch, tmp_path, data: dict):
    path = tmp_path / "agents.yaml"
    monkeypatch.setattr(config, "_agents_yaml_files", lambda: [(path, data)])
    return path


def test_no_built_in_model():
    assert config.get_agent_model("orchestrator") == ""
    assert config.resolve_agent_model("orchestrator") == ""
    assert config.drain_model_notices() == []


def test_chosen_model_wins_over_agents_yaml(monkeypatch, tmp_path):
    _yaml(monkeypatch, tmp_path, {"default": "file/default", "agents": {"memgpt": {"model": "file/role"}}})
    assert config.get_agent_model("memgpt", "chat/model") == "chat/model"
    assert config.drain_model_notices() == []


def test_agents_yaml_is_the_last_resort_and_is_announced(monkeypatch, tmp_path, capsys):
    path = _yaml(monkeypatch, tmp_path, {"default": "file/default", "agents": {"worker": {"model": "file/worker"}}})

    assert config.get_agent_model("worker", "", purpose="the helper agent") == "file/worker"
    assert config.get_agent_model("orchestrator", None, purpose="the web search") == "file/default"

    notices = config.drain_model_notices()
    assert len(notices) == 2
    assert "the helper agent" in notices[0] and "file/worker" in notices[0] and str(path) in notices[0]
    assert "the web search" in notices[1] and "file/default" in notices[1]
    assert "Warning:" in capsys.readouterr().err


def test_opalabot_model_env_is_a_file_level_fallback(monkeypatch):
    monkeypatch.setenv("OPALABOTCLI_MODEL", "env/model")
    assert config.get_agent_model("orchestrator") == "env/model"
    assert "OPALABOTCLI_MODEL" in config.drain_model_notices()[0]


def test_resolve_agent_model_order(monkeypatch, tmp_path):
    import opalabotcli.tools as tools_mod

    _yaml(monkeypatch, tmp_path, {"default": "file/default"})
    # No session: the catalog's global default comes before the file.
    monkeypatch.setattr("opalabotcli.models_store.get_default_model_id", lambda: "global/m")
    assert config.resolve_agent_model("orchestrator") == "global/m"
    # A session: its chat model (chat, project, global) comes first.
    monkeypatch.setattr(tools_mod, "_PROJECT_SESSION", SimpleNamespace(active_model="chat/m", active_worker_model=""))
    assert config.resolve_agent_model("orchestrator") == "chat/m"
    assert config.resolve_agent_model("worker") == "chat/m"
    monkeypatch.setattr(tools_mod, "_PROJECT_SESSION", SimpleNamespace(active_model="chat/m", active_worker_model="w/m"))
    assert config.resolve_agent_model("worker") == "w/m"
    assert config.drain_model_notices() == []


def test_session_without_any_model_falls_to_file_then_nothing(monkeypatch, tmp_path):
    import opalabotcli.tools as tools_mod

    monkeypatch.setattr(tools_mod, "_PROJECT_SESSION", SimpleNamespace(active_model="", active_worker_model=""))
    assert config.resolve_agent_model("orchestrator") == ""
    _yaml(monkeypatch, tmp_path, {"default": "file/default"})
    assert config.resolve_agent_model("orchestrator", purpose="the translation") == "file/default"
    assert "the translation" in config.drain_model_notices()[0]


def test_notices_inside_a_collecting_block_stay_with_that_operation(monkeypatch, tmp_path):
    _yaml(monkeypatch, tmp_path, {"default": "file/default"})

    with config.collect_model_notices() as notices:
        assert config.get_agent_model("orchestrator", "", purpose="the excerpt look-up") == "file/default"

    assert len(notices) == 1 and "the excerpt look-up" in notices[0]
    # Nothing is left for an agent turn to show later.
    assert config.drain_model_notices() == []
    # Outside the block, the turn queue receives them again.
    config.get_agent_model("orchestrator", "", purpose="the web search")
    assert "the web search" in config.drain_model_notices()[0]


@pytest.mark.asyncio
async def test_a_chat_title_never_borrows_the_open_session_model(monkeypatch, tmp_path):
    """The caller resolved the titled chat's model; the open session may be another project."""
    import opalabotcli.tools as tools_mod
    from opalabotcli import chat_title

    monkeypatch.setattr(tools_mod, "_PROJECT_SESSION", SimpleNamespace(active_model="other/project-model"))
    with pytest.raises(config.NoModelConfigured):
        await chat_title.generate_chat_title([{"role": "user", "content": "Hello there"}], model="")
