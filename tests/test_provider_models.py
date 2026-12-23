"""The provider's own model list and its import, behind Edit Models' "Load models"."""
import json
from unittest.mock import AsyncMock

import pytest

from opalabotcli import models_store
from opalabotcli.provider_models import ProviderModelsError, list_provider_models


def scripted_http(answers):
    """An HTTP stub answering each URL prefix with (status, payload); records requests."""
    requests = []

    def http(url, headers):
        requests.append((url, dict(headers)))
        for prefix, (status, payload) in answers.items():
            if url.startswith(prefix):
                return status, payload if isinstance(payload, str) else json.dumps(payload)
        raise AssertionError(f"unexpected request: {url}")

    http.requests = requests
    return http


def test_openai_compatible_listing_uses_the_connection_address_and_key():
    http = scripted_http({
        "https://opencode.ai/zen/go/v1/models": (200, {"data": [{"id": "glm-5"}, {"id": "claude-haiku"}, {"id": "glm-5"}]}),
    })
    models = list_provider_models(
        {"provider": "openai", "api_base": "https://opencode.ai/zen/go/v1/", "api_key": "k"}, http=http
    )
    assert models == ["claude-haiku", "glm-5"]
    assert http.requests[0][1]["Authorization"] == "Bearer k"


def test_known_providers_without_an_address_use_their_public_one():
    http = scripted_http({"https://api.deepseek.com/models": (200, {"data": [{"id": "deepseek-chat"}]})})
    assert list_provider_models({"provider": "deepseek", "api_key": "k"}, http=http) == ["deepseek-chat"]


def test_an_unknown_provider_without_an_address_is_refused_with_the_remedy():
    with pytest.raises(ProviderModelsError, match="Set the connection's API base URL"):
        list_provider_models({"provider": "somecloud", "api_key": "k"}, http=scripted_http({}))


def test_a_key_left_to_the_environment_is_used(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "from-env")
    http = scripted_http({"https://openrouter.ai/api/v1/models": (200, {"data": [{"id": "openrouter/free"}]})})
    list_provider_models({"provider": "openrouter", "api_key": ""}, http=http)
    assert http.requests[0][1]["Authorization"] == "Bearer from-env"


def test_anthropic_is_read_page_by_page():
    pages = iter([
        (200, {"data": [{"id": "claude-b"}], "has_more": True, "last_id": "claude-b"}),
        (200, {"data": [{"id": "claude-a"}], "has_more": False, "last_id": "claude-a"}),
    ])
    requests = []

    def http(url, headers):
        requests.append((url, headers))
        status, payload = next(pages)
        return status, json.dumps(payload)

    assert list_provider_models({"provider": "anthropic", "api_key": "k"}, http=http) == ["claude-a", "claude-b"]
    assert requests[0][0].startswith("https://api.anthropic.com/v1/models?")
    assert "after_id=claude-b" in requests[1][0]
    assert requests[0][1]["x-api-key"] == "k"
    assert requests[0][1]["anthropic-version"] == "2023-06-01"


def test_gemini_names_lose_their_models_prefix():
    http = scripted_http({
        "https://generativelanguage.googleapis.com/v1beta/models": (
            200, {"models": [{"name": "models/gemini-2.5-flash"}, {"name": "models/gemini-2.5-pro"}]},
        ),
    })
    models = list_provider_models({"provider": "gemini", "api_key": "g"}, http=http)
    assert models == ["gemini-2.5-flash", "gemini-2.5-pro"]
    assert http.requests[0][1]["x-goog-api-key"] == "g"


@pytest.mark.parametrize("api_base, expected", [
    ("http://localhost:11434/v1", "http://localhost:11434/api/tags"),
    ("", "http://localhost:11434/api/tags"),
    ("https://ollama.com", "https://ollama.com/api/tags"),
])
def test_ollama_is_listed_from_its_tags(api_base, expected):
    http = scripted_http({expected: (200, {"models": [{"name": "qwen3:8b"}, {"name": "gemma4:latest"}]})})
    models = list_provider_models({"provider": "ollama", "api_base": api_base}, http=http)
    assert models == ["gemma4:latest", "qwen3:8b"]


def test_a_refusal_is_reported_with_the_status_and_the_providers_words():
    http = scripted_http({"https://api.openai.com/v1/models": (401, {"error": {"message": "Incorrect API key"}})})
    with pytest.raises(ProviderModelsError, match=r"HTTP 401 .*Incorrect API key"):
        list_provider_models({"provider": "openai", "api_key": "bad"}, http=http)


def test_an_answer_that_is_not_a_model_list_is_reported():
    http = scripted_http({"https://x/v1/models": (200, "<html>login</html>")})
    with pytest.raises(ProviderModelsError, match="not JSON"):
        list_provider_models({"provider": "custom", "api_base": "https://x/v1"}, http=http)


async def _get(server, query):
    responses = []

    def mock_send_response(_writer, status_code, body, content_type="text/plain"):
        responses.append((status_code, json.loads(body.decode("utf-8"))))

    server.send_response = mock_send_response
    await server.route_api("GET", "/api/settings/providers/models", query, {}, b"", AsyncMock())
    return responses


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models.json")
    models_store.add_or_update_connection(
        {"id": "router", "label": "OpenRouter", "provider": "openrouter", "api_key": "k", "api_base": ""}
    )
    return models_store


def test_import_registers_the_checked_models_and_skips_the_registered_ones(store):
    store.add_or_update_model({"id": "openrouter/a", "connection_id": "router", "provider": "openrouter", "name": "a"})
    added = store.import_connection_models("router", ["a", "b", " c ", "", "b"])
    assert [(m["id"], m["name"], m["connection_id"]) for m in added] == [
        ("openrouter/b", "b", "router"),
        ("openrouter/c", "c", "router"),
    ]
    catalog = store.load_models()
    assert [m["id"] for m in catalog] == ["openrouter/a", "openrouter/b", "openrouter/c"]
    # The catalog already had a default; the import does not move it.
    assert [m["id"] for m in catalog if m["is_default"]] == ["openrouter/a"]
    assert store.import_connection_models("router", ["a", "b"]) == []


def test_import_into_an_empty_catalog_makes_the_first_model_the_default(store):
    store.import_connection_models("router", ["x", "y"])
    assert [m["id"] for m in store.load_models() if m["is_default"]] == ["openrouter/x"]


def test_import_suffixes_an_id_another_connection_holds(store):
    store.add_or_update_connection(
        {"id": "router-2", "label": "OpenRouter 2", "provider": "openrouter", "api_key": "k2", "api_base": ""}
    )
    store.import_connection_models("router", ["m"])
    added = store.import_connection_models("router-2", ["m"])
    assert [m["id"] for m in added] == ["openrouter/m#router-2"]


def test_import_refuses_an_unknown_connection(store):
    with pytest.raises(ValueError, match="No connection with id nope"):
        store.import_connection_models("nope", ["m"])


def test_import_registers_the_local_ollama_connection_on_first_use(store):
    assert store.local_ollama_connection()["registered"] is False
    added = store.import_connection_models("ollama-local", ["qwen3:8b"])
    assert [m["id"] for m in added] == ["ollama/qwen3:8b"]
    assert store.get_connection("ollama-local")["api_base"] == "http://localhost:11434/v1"
    assert store.local_ollama_connection()["registered"] is True


async def _post_import(server, body):
    responses = []

    def mock_send_response(_writer, status_code, payload, content_type="text/plain"):
        responses.append((status_code, json.loads(payload.decode("utf-8"))))

    server.send_response = mock_send_response
    await server.route_api(
        "POST", "/api/settings/providers/models/import", {}, {}, json.dumps(body).encode("utf-8"), AsyncMock()
    )
    return responses


