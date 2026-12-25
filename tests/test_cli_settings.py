"""/sandbox, /image-gen, /prompt-prefix and a connector's OAuth scopes in the terminal."""

import asyncio

import pytest

import opalabotcli.terminal as T
from opalabotcli import cli_settings, docker_sandbox, image_gen_config, models_store, sandbox_config
from opalabotcli.cli_commands import REPLState, _registry
from opalabotcli.connectors import store as connectors
from opalabotcli.project import ProjectStore


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models.json")
    monkeypatch.setattr(image_gen_config, "_CONFIG_PATH", tmp_path / "image_gen.json")
    monkeypatch.setattr(connectors, "connectors_path", lambda: str(tmp_path / "connectors.json"))
    monkeypatch.setattr(docker_sandbox, "verify_docker",
                        lambda: {"ready": False, "problem": "no docker here", "action_command": "fix it"})
    models_store._invalidate_models_cache()
    models_store.add_or_update_connection({"id": "c", "label": "C", "provider": "openai", "api_key": "", "api_base": ""})
    models_store.add_or_update_model({"id": "chat", "connection_id": "c", "name": "chat"})
    models_store.add_or_update_model({"id": "draw", "connection_id": "c", "name": "draw",
                                      "supports_image_generation": True})
    store = ProjectStore(db_path=str(tmp_path / "p.db"))
    store.create(name="p", mode="auto", model="chat", project_name="P", project_path=str(tmp_path))
    store.create_chat("p", "c1", "Chat")
    said = []
    for level in ("info", "success", "warning", "error"):
        monkeypatch.setattr(T, level, lambda msg, level=level: said.append((level, str(msg))))
    state = REPLState(store.load("p", chat_id="c1"), store, renderer=object())
    yield state, said
    models_store._invalidate_models_cache()
    import opalabotcli.tools as tools
    tools._PROJECT_SESSION = None


def run(state, line):
    """As the REPL dispatches it: the text after the command is one argument."""
    command, *rest = line.split(maxsplit=1)
    assert asyncio.run(_registry.dispatch(state, command, rest)) == "continue"


def test_sandbox_settings_are_stored_and_a_missing_docker_is_reported(cli):
    state, said = cli
    run(state, "/sandbox on")
    assert sandbox_config.is_enabled()
    assert said == [("success", "sandbox: on"), ("warning", "no docker here")]
    run(state, "/sandbox image texlive/texlive")
    run(state, "/sandbox network none")
    run(state, "/sandbox off")
    assert sandbox_config.load_config() == {"enabled": False, "image": "texlive/texlive", "network": "none"}


@pytest.mark.parametrize("line", ["/sandbox maybe", "/sandbox network host", "/sandbox image", "/sandbox image --help",
                                  "/image-gen size", "/image-gen huge", "/image-gen route nowhere",
                                  "/image-gen model missing", "/image-gen model chat"])
def test_a_wrong_argument_changes_nothing(cli, line):
    state, said = cli
    before = sandbox_config.load_config(), image_gen_config.load_config()
    run(state, line)
    assert [level for level, _msg in said] == ["error"]
    assert (sandbox_config.load_config(), image_gen_config.load_config()) == before


def test_sandbox_pull_runs_docker_in_the_terminal(cli, monkeypatch):
    state, said = cli
    calls = []
    monkeypatch.setattr(docker_sandbox, "find_docker_bin", lambda: "/bin/docker")
    monkeypatch.setattr(cli_settings.subprocess, "call", lambda cmd: calls.append(cmd) or len(calls) - 1)
    run(state, "/sandbox pull")
    run(state, "/sandbox pull")
    assert calls[0] == ["/bin/docker", "pull", "python:3.12-slim"]
    assert [level for level, _msg in said] == ["success", "error"]


def test_sandbox_recreate_is_for_this_project(cli, monkeypatch):
    state, _said = cli
    seen = []
    monkeypatch.setattr(docker_sandbox, "recreate_project_container", lambda path: (seen.append(path) or True, "gone"))
    run(state, "/sandbox recreate")
    assert seen == [state.project.project_path]


def test_image_gen_settings(cli):
    state, said = cli
    run(state, "/image-gen")
    assert said[-1][0] == "warning" and "/image-gen model" in said[-1][1] and "the user" not in said[-1][1]
    run(state, "/image-gen model draw")
    run(state, "/image-gen size 512x512")
    run(state, "/image-gen folder art/out")
    run(state, "/image-gen route chat_multimodal")
    assert image_gen_config.load_config() == {
        "enabled": True, "model": "draw", "size": "512x512", "output_dir": "art/out", "route": "chat_multimodal"}
    assert image_gen_config.configuration_problem() == ""
    run(state, "/image-gen route default")
    run(state, "/image-gen model none")
    config = image_gen_config.load_config()
    assert config["route"] == "" and config["model"] == "" and config["size"] == "512x512"


def test_image_gen_menu_offers_only_image_models(cli, monkeypatch):
    state, _said = cli
    offered = []

    async def pick(title, options, current=None):
        offered.extend(value for value, _label in options)
        return "draw"

    monkeypatch.setattr(T, "achoose", pick)
    run(state, "/image-gen model")
    assert offered == ["draw"] and image_gen_config.load_config()["model"] == "draw"


def test_prompt_prefix_is_kept_verbatim_and_cleared(cli):
    state, _said = cli
    state.memgpt = "built with the old prefix"
    run(state, "/prompt-prefix Answer in English.\n  Keep  citations.")
    assert state.store.load("p", chat_id="c1").user_prompt_prefix == "Answer in English.\n  Keep  citations."
    assert state._memgpt is None
    run(state, "/prompt-prefix")  # showing it changes nothing
    assert state.project.user_prompt_prefix
    run(state, "/prompt-prefix clear")
    assert state.store.load("p", chat_id="c1").user_prompt_prefix == ""


def test_connector_scopes_change_and_drop_the_old_sign_in(cli, monkeypatch):
    from opalabotcli.connectors import manager

    state, said = cli
    dropped = []

    class Manager:
        async def disconnect(self, connector_id, *, forget_credentials=False):
            dropped.append((connector_id, forget_credentials))

    monkeypatch.setattr(manager, "get_manager", lambda: Manager())
    run(state, '/connectors add x https://x.example/mcp --oauth --scope "a.read b.write"')
    assert connectors.get_connector("x").oauth_scope == "a.read b.write"
    run(state, "/connectors scopes x a.read b.write")  # the same
    run(state, "/connectors scopes x")
    assert dropped == []
    run(state, "/connectors scopes x a.read")
    assert connectors.get_connector("x").oauth_scope == "a.read" and dropped == [("x", True)]
    run(state, "/connectors scopes x default")
    assert connectors.get_connector("x").oauth_scope == ""
    assert "error" not in [level for level, _msg in said]


def test_scopes_without_oauth_are_refused(cli):
    state, said = cli
    run(state, "/connectors add y https://y.example/mcp --scope a")
    assert connectors.list_connectors() == []
    run(state, "/connectors add y https://y.example/mcp")
    run(state, "/connectors scopes y a")
    assert [level for level, _msg in said] == ["error", "success", "error"]
