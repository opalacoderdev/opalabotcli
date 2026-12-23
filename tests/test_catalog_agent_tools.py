"""The main agent configures the model catalog itself (PROJECT_DESIGN 2.20.2).

Asked to "add a model", the agent could only hand `/providers add ...` back to
the user. These tools do it, under three rules tested here: the agent never
receives or returns an API key (the key is asked for in a `secret` request),
every change asks the user even in `auto` mode, and fields are validated like
the CLI's, so a typo is refused before anything is asked.
"""

import asyncio

import pytest

from opalabotcli import catalog_agent_tools, models_store
from opalabotcli.project import ProjectStore

SECRET = "sk-test-0123456789abcdef"


@pytest.fixture
def env(tmp_path, monkeypatch):
    import opalabotcli.agent_stdin as agent_stdin
    import opalabotcli.tools as tools_module

    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models.json")
    models_store._invalidate_models_cache()

    async def no_discovery(_model_id):
        return None

    monkeypatch.setattr(catalog_agent_tools, "_discover_saved_model_window", no_discovery)

    store = ProjectStore(db_path=str(tmp_path / "s.db"))
    project = store.create(name="p", mode="auto", model="", project_name="P", project_path=str(tmp_path))
    store.create_chat("p", "c1", "Chat 1")
    project.current_chat_id = "c1"

    record = {"requests": [], "answers": []}

    async def fake_request_user_input(prompt, **kwargs):
        record["requests"].append((kwargs.get("input_type", "confirm"), prompt))
        return record["answers"].pop(0) if record["answers"] else "yes"

    monkeypatch.setattr(agent_stdin, "request_user_input", fake_request_user_input)
    monkeypatch.setattr(agent_stdin, "unattended_turn", lambda: None)
    monkeypatch.setattr(tools_module, "_PROJECT_SESSION", project)
    monkeypatch.setattr(tools_module, "_PROJECT_STORE", store)
    tools_module._DENIED_TOOLS.clear()
    read_tools, change_tools = catalog_agent_tools.build_catalog_tools()
    record.update(
        project=project,
        store=store,
        tools={t.name: t for t in [*read_tools, *change_tools]},
    )
    yield record
    tools_module._DENIED_TOOLS.clear()
    models_store._invalidate_models_cache()


def call(env, tool_name, **arguments):
    tool = env["tools"][tool_name]
    output = asyncio.run(tool.run(tool.input_schema()(**arguments)))
    return str(output.result)


def _add_connection(env, key=SECRET):
    env["answers"] = ["yes", key]
    return call(env, "add_provider_connection", label="OpenCode Go", provider="openai",
                api_base="https://example.test/v1")


def test_a_connection_asks_first_then_reads_the_key_in_a_secret_field(env):
    result = _add_connection(env)

    kinds = [kind for kind, _prompt in env["requests"]]
    assert kinds == ["confirm", "secret"]
    assert "OpenCode Go" in env["requests"][0][1]
    connection = models_store.get_connection("opencode-go")
    assert connection["api_key"] == SECRET
    assert connection["api_base"] == "https://example.test/v1"
    assert SECRET not in result
    assert "API key" in result


def test_the_key_never_reaches_the_agent_through_the_listing(env):
    _add_connection(env)
    listing = call(env, "list_model_catalog")
    assert "opencode-go" in listing and "api_key=set" in listing
    assert SECRET not in listing and SECRET[:4] + "…" not in listing


def test_no_tool_takes_a_key_as_an_argument(env):
    for tool in env["tools"].values():
        fields = tool.input_schema().model_json_schema().get("properties", {})
        assert not any("key" in name and name != "needs_api_key" for name in fields), tool.name


def test_a_refused_change_stores_nothing_and_asks_no_key(env):
    env["answers"] = ["no"]
    result = call(env, "add_provider_connection", label="X", provider="openai")
    assert result.startswith("Execution blocked")
    assert [kind for kind, _ in env["requests"]] == ["confirm"]
    assert models_store.load_connections() == []


def test_changes_ask_even_in_auto_mode_and_plan_mode_blocks_them(env):
    env["project"].mode = "plan"
    result = call(env, "add_provider_connection", label="X", provider="openai")
    assert result.startswith("[BLOCKED]") and "create_plan" in result
    assert env["requests"] == [] and models_store.load_connections() == []

    env["project"].mode = "edit"
    _add_connection(env)
    # One question naming the change, not a generic one before it.
    assert [kind for kind, _ in env["requests"]] == ["confirm", "secret"]


def test_an_empty_key_answer_stores_the_connection_without_a_key(env):
    result = _add_connection(env, key="")
    assert models_store.get_connection("opencode-go")["api_key"] == ""
    assert "set_provider_api_key" in result


def test_an_existing_connection_is_not_overwritten_and_no_dialog_opens(env):
    _add_connection(env)
    env["requests"].clear()
    with pytest.raises(Exception) as err:
        call(env, "add_provider_connection", label="Other", provider="openai", connection_id="opencode-go")
    assert "already exists" in str(err.value)
    assert env["requests"] == []
    assert models_store.get_connection("opencode-go")["label"] == "OpenCode Go"


def test_the_key_is_replaced_only_through_the_secret_field(env):
    _add_connection(env)
    with pytest.raises(Exception) as err:
        call(env, "update_provider_connection", connection_id="opencode-go", fields="api_key=sk-x")
    assert "set_provider_api_key" in str(err.value)

    env["answers"] = ["yes", "sk-new-key-value"]
    result = call(env, "set_provider_api_key", connection_id="opencode-go")
    assert models_store.get_connection("opencode-go")["api_key"] == "sk-new-key-value"
    assert "sk-new" not in result

    env["answers"] = ["yes", ""]
    call(env, "set_provider_api_key", connection_id="opencode-go")
    assert models_store.get_connection("opencode-go")["api_key"] == "sk-new-key-value"


def test_updating_a_connection_keeps_its_key(env):
    _add_connection(env)
    call(env, "update_provider_connection", connection_id="opencode-go", fields='label="OC Go"')
    connection = models_store.get_connection("opencode-go")
    assert connection["label"] == "OC Go" and connection["api_key"] == SECRET


def test_a_model_is_registered_with_validated_fields(env):
    _add_connection(env)
    result = call(env, "add_catalog_model", connection_id="opencode-go", name="glm-5.3",
                  fields="num_ctx=128000 thinking=true extra.keep_alive=30m")
    model = models_store.get_model("openai/glm-5.3")
    assert model["num_ctx"] == 128000 and model["supports_thinking"] is True
    assert model["extra_model_params"] == {"keep_alive": "30m"}
    assert "openai/glm-5.3" in result


def test_a_mistyped_field_is_refused_before_asking(env):
    _add_connection(env)
    env["requests"].clear()
    with pytest.raises(Exception) as err:
        call(env, "add_catalog_model", connection_id="opencode-go", name="m", fields="num_ctxx=5")
    assert "num_ctxx" in str(err.value)
    assert env["requests"] == []
    assert models_store.load_models() == []


def test_a_model_under_an_unknown_connection_is_refused(env):
    with pytest.raises(Exception) as err:
        call(env, "add_catalog_model", connection_id="nope", name="m")
    assert "No provider connection 'nope'" in str(err.value)


def test_a_connection_in_use_is_not_removed(env):
    _add_connection(env)
    call(env, "add_catalog_model", connection_id="opencode-go", name="glm-5.3")
    with pytest.raises(Exception) as err:
        call(env, "remove_provider_connection", connection_id="opencode-go")
    assert "openai/glm-5.3" in str(err.value)
    call(env, "remove_catalog_model", model_id="openai/glm-5.3")
    call(env, "remove_provider_connection", connection_id="opencode-go")
    assert models_store.load_connections() == []


def test_update_catalog_model_changes_only_the_given_fields(env):
    _add_connection(env)
    call(env, "add_catalog_model", connection_id="opencode-go", name="glm-5.3", fields="num_ctx=64000")
    call(env, "update_catalog_model", model_id="openai/glm-5.3", fields="temperature=0.2")
    model = models_store.get_model("openai/glm-5.3")
    assert model["temperature"] == 0.2 and model["num_ctx"] == 64000
    assert model["api_key"] == SECRET  # still joined from its connection


def test_set_active_model_for_this_chat(env):
    _add_connection(env)
    call(env, "add_catalog_model", connection_id="opencode-go", name="glm-5.3")
    result = call(env, "set_active_model", role="main", model_id="openai/glm-5.3")
    assert env["store"].list_chat_models("p")["c1"]["model"] == "openai/glm-5.3"
    assert "next message" in result


def test_set_active_model_for_the_project_names_a_chat_override(env):
    _add_connection(env)
    call(env, "add_catalog_model", connection_id="opencode-go", name="glm-5.3")
    call(env, "add_catalog_model", connection_id="opencode-go", name="kimi-k3")
    call(env, "set_active_model", role="main", model_id="openai/kimi-k3", scope="chat")
    result = call(env, "set_active_model", role="main", model_id="openai/glm-5.3", scope="project")
    assert env["store"].load("p").model == "openai/glm-5.3"
    assert "openai/kimi-k3" in result and "scope='chat'" in result


def test_set_active_model_refuses_an_id_outside_the_catalog(env):
    with pytest.raises(Exception) as err:
        call(env, "set_active_model", role="main", model_id="openai/unknown")
    assert "not in the catalog" in str(err.value)
    assert env["requests"] == []


def test_set_project_model_changes_only_that_column(tmp_path, monkeypatch):
    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models.json")
    models_store._invalidate_models_cache()
    models_store.add_or_update_connection({"id": "c", "label": "C", "provider": "openai"})
    models_store.add_or_update_model({"id": "openai/m", "name": "m", "connection_id": "c"})
    store = ProjectStore(db_path=str(tmp_path / "s.db"))
    store.create(name="p", mode="edit", model="", project_name="P", project_path=str(tmp_path))

    assert store.set_project_model("p", "worker_model", "openai/m") == "openai/m"
    loaded = store.load("p")
    assert loaded.worker_model == "openai/m" and loaded.mode == "edit"
    with pytest.raises(ValueError):
        store.set_project_model("p", "model", "openai/missing")
    with pytest.raises(ValueError):
        store.set_project_model("p", "mode", "")
    models_store._invalidate_models_cache()


def test_the_terminal_reads_a_secret_without_echo(monkeypatch):
    import getpass

    from opalabotcli import cli_render

    monkeypatch.setattr(getpass, "getpass", lambda prompt="": " typed-secret ")
    answer = asyncio.run(cli_render.terminal_input_transport({"type": "secret", "prompt": "Key?"}))
    assert answer == "typed-secret"



def test_plan_mode_offers_the_change_tools_so_the_model_can_plan_with_them(env):
    """In plan mode the model saw only list_model_catalog, told the user it lacked
    the write tools and handed back slash commands. The tools are offered there,
    refusing with the way forward: a plan, then the call."""
    _add_connection(env)
    env["project"].mode = "plan"
    env["requests"].clear()
    result = call(env, "set_active_model", role="main", model_id="")
    assert result.startswith("[BLOCKED]") and "create_plan" in result
    assert env["requests"] == []

    # Once a plan is approved the turn runs in auto, and the same call asks and acts.
    env["project"].mode = "auto"
    call(env, "add_catalog_model", connection_id="opencode-go", name="deepseek-v4.1-flash")
    assert models_store.get_model("openai/deepseek-v4.1-flash") is not None


def test_a_registered_model_says_how_to_use_it_in_this_chat(env):
    """A small model registered the model and then said it was in use: the result names the next call."""
    _add_connection(env)
    env["answers"] = ["yes"]
    result = call(env, "add_catalog_model", connection_id="opencode-go", name="glm-5.3")
    assert "set_active_model(role='main', model_id='openai/glm-5.3')" in result or \
        "set_active_model(role='main', model_id=" in result


def test_the_feature_list_in_the_description_is_the_registry(env):
    from opalabotcli.prompt_profiles import DEFAULT_FEATURES, FEATURE_IDS

    description = env["tools"]["add_catalog_model"].description
    assert ",".join(FEATURE_IDS) in description
    assert f"default {','.join(DEFAULT_FEATURES)}>" in description
    # No group the CLI does not have (the desktop's latex and ide were left behind).
    assert "latex" not in description and ",ide," not in description
