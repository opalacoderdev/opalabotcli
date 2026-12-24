"""The `/connect` wizard: provider, access, model, where to use it (PROJECT_DESIGN 2.20.10)."""
import asyncio
from types import SimpleNamespace

import pytest

import opalabotcli.terminal as T
from opalabotcli import cli_catalog, cli_connect, models_store, provider_models
from opalabotcli.cli_connect import provider_of


@pytest.fixture
def wizard(tmp_path, monkeypatch, capsys):
    """Run `/connect` with scripted menu picks, typed lines and provider answers."""
    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models.json")
    models_store._invalidate_models_cache()
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY"):
        monkeypatch.delenv(name, raising=False)

    async def nothing(_model_id):
        return None

    monkeypatch.setattr(cli_catalog, "_discover_saved_model_window", nothing)
    monkeypatch.setattr(cli_catalog, "_warn_about_ollama_problem", nothing)
    run = SimpleNamespace(picks=[], lines=[], menus=[], asked=[], requests=[], chat=[], names=["b-model", "a-model"],
                          status=200)

    async def achoose(title, options, current=None):
        run.menus.append([option[0] for option in options])
        pick = run.picks.pop(0)
        assert pick is None or pick in run.menus[-1]
        return pick

    def prompt_line(label, default="", *, secret=False):
        run.asked.append((label, secret))
        return run.lines.pop(0) or default

    def http(url, headers):
        import json

        run.requests.append((url, headers))
        return run.status, json.dumps({"data": [{"id": name} for name in run.names]})

    monkeypatch.setattr(T, "achoose", achoose)
    monkeypatch.setattr(cli_catalog, "_prompt_line", prompt_line)
    monkeypatch.setattr(provider_models, "_http_get", http)

    def set_chat_model(_project, _chat, _field, value):
        run.chat.append(value)
        return value

    run.state = SimpleNamespace(
        project=SimpleNamespace(name="p", model="", chat_model="", current_chat_id="c1"),
        store=SimpleNamespace(set_chat_model=set_chat_model), invalidate_memgpt=lambda: None)

    def go(wanted="", picks=(), lines=()):
        run.picks, run.lines = list(picks), list(lines)
        result = asyncio.run(cli_connect.connect(run.state, wanted))
        assert run.picks == [] and run.lines == []
        run.out = " ".join(capsys.readouterr().out.split())
        return result

    run.go = go
    yield run
    models_store._invalidate_models_cache()


def test_a_key_gives_a_model_that_becomes_the_first_default(wizard):
    assert wizard.go(picks=["groq", "a-model"], lines=["gsk"]) == "groq/a-model"
    [connection] = models_store.load_connections()
    assert (connection["provider"], connection["api_key"]) == ("groq", "gsk")
    assert wizard.asked[0][1] is True  # read without echo
    assert models_store.get_default_model_id() == "groq/a-model"
    assert "catalog" in models_store.get_model("groq/a-model")["prompt_features"]


def test_a_refused_key_is_reported_and_not_saved(wizard):
    wizard.status = 401
    assert wizard.go("groq", lines=["wrong"]) is None
    assert "401" in wizard.out and models_store.load_connections() == []


def test_openrouters_key_is_checked_apart_because_its_list_is_public(wizard, monkeypatch):
    monkeypatch.setattr(provider_models, "_http_get", lambda url, headers: (
        (401, "no") if url.endswith("/key") else (200, '{"data": [{"id": "x"}]}')))
    assert wizard.go("openrouter", picks=["new "], lines=["wrong"]) is None
    assert "401" in wizard.out and models_store.load_connections() == []


@pytest.mark.parametrize("picks, lines", [([None], []), (["groq", None], ["gsk"]), (["groq"], [""])])
def test_backing_out_saves_nothing(wizard, picks, lines):
    assert wizard.go(picks=picks, lines=lines) is None
    assert models_store.load_connections() == [] and models_store.load_models() == []


def test_with_a_default_the_user_says_where_the_model_is_used(wizard):
    wizard.go("groq", picks=["a-model"], lines=["gsk"])
    second = wizard.go("groq", picks=["use groq", "b-model", "chat"])
    assert wizard.chat == [second] == ["groq/b-model"]
    assert models_store.get_default_model_id() == "groq/a-model"
    wizard.go("groq", picks=["use groq", "b-model", "none"])
    assert models_store.get_default_model_id() == "groq/a-model" and len(models_store.load_models()) == 2
    wizard.state.project.chat_model, wizard.state.project.model = "", "other/model"
    wizard.go("groq", picks=["use groq", "b-model", "default"])
    assert models_store.get_default_model_id() == "groq/b-model" and "other/model" in wizard.out


def test_replacing_a_key_keeps_the_connection_and_a_refused_one_keeps_the_old(wizard):
    wizard.go("groq", picks=["a-model"], lines=["old"])
    wizard.go("groq", picks=["key groq", "a-model", "none"], lines=["new"])
    [connection] = models_store.load_connections()
    assert connection["api_key"] == "new"
    wizard.status = 401
    wizard.go("groq", picks=["key groq"], lines=["bad"])
    assert models_store.get_connection("groq")["api_key"] == "new"


def test_the_environments_key_is_used_and_not_copied(wizard, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "from-env")
    wizard.go("groq", picks=["a-model"], lines=[""])
    assert wizard.requests[0][1] == {"Authorization": "Bearer from-env"}
    assert models_store.load_connections()[0]["api_key"] == ""


@pytest.mark.parametrize("wanted, lines", [("opencode-go", [""]), ("server", ["http://10.0.0.5:8000/v1", ""])])
def test_openais_key_is_never_sent_to_another_server(wizard, monkeypatch, wanted, lines):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai")
    assert wizard.go(wanted, lines=lines) is None
    assert wizard.requests == []


def test_a_server_is_named_by_its_address(wizard):
    wizard.go("server", picks=["a-model"], lines=["http://10.0.0.5:8000/v1/", "x"])
    [connection] = models_store.load_connections()
    assert (connection["label"], connection["api_base"]) == ("10.0.0.5:8000", "http://10.0.0.5:8000/v1")
    assert provider_of(connection) == "server"
    assert wizard.go("server", picks=["new "], lines=["10.0.0.5"]) is None and "10.0.0.5" in wizard.out


def test_the_browser_sign_in_leads_to_the_model_menu(wizard, monkeypatch):
    async def sign_in(*, connection_id="", label=""):
        models_store.add_or_update_connection({
            "id": "openrouter", "label": "OpenRouter", "provider": "openrouter", "api_key": "sk-or",
            "api_base": models_store.OPENROUTER_API_BASE})
        models_store.ensure_default_openrouter_free_model("openrouter")
        return {"connection": {"id": "openrouter"}}

    monkeypatch.setattr(cli_catalog, "openrouter_sign_in", sign_in)
    # The sign-in made its own model the default; the one picked takes its place.
    assert wizard.go("openrouter", picks=["login ", "a-model"]) == "openrouter/a-model"
    assert models_store.get_default_model_id() == "openrouter/a-model"


def test_a_long_list_is_filtered_first(wizard):
    wizard.names = [f"model-{i}" for i in range(30)] + ["vendor/Big-Coder"]
    wizard.go("groq", picks=["vendor/Big-Coder"], lines=["gsk", "nothing", "coder big"])
    assert wizard.menus[-1] == ["vendor/Big-Coder"] and "nothing" in wizard.out


def test_ollama_needs_no_key(wizard):
    wizard.go("ollama", picks=["a-model"])
    assert wizard.asked == [] and models_store.load_connections()[0]["id"] == "ollama-local"
    wizard.status = 500
    assert wizard.go("ollama") is None and "/quickstart" in wizard.out


@pytest.mark.parametrize("provider, base, key", [
    ("openai", "", "openai"), ("openai", "https://api.openai.com/v1/", "openai"),
    ("openai", "https://opencode.ai/zen/go/v1", "opencode-go"), ("openai", "http://x/v1", "server"),
    ("openrouter", "", "openrouter"), ("ollama_chat", "http://x", "ollama"), ("bedrock", "", ""),
])
def test_saved_connections_are_recognized(provider, base, key):
    assert provider_of({"provider": provider, "api_base": base}) == key


def test_an_unknown_provider_names_the_known_ones(wizard):
    assert wizard.go("nope") is None and "opencode-go" in wizard.out
