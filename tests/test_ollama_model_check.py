"""A model Ollama will refuse is reported when it is registered.

Observed with `hf.co/LoyalAI/loyal-6gb:latest`: every agent request declares
tools, Ollama refused each with "does not support tools", and the chat showed
"The model rejected a parameter value". The cause was that Ollama could not read the
model file at all, so it found no capability in it: `/api/show` answers that
with an error, and a readable model without tool support with its capabilities.
"""
import json
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from opalabotcli import catalog_agent_tools, cli_catalog, context_discovery, models_store
from opalabotcli.agent_stdin import _friendly_llm_error
from opalabotcli.i18n import set_lang
from opalabotcli.ollama_model_check import check_model, check_models

REFUSAL = (
    'litellm.BadRequestError: Ollama_chatException - {"error":"%s does not support tools"}\n\n'
    "LiteLLM: model group 'ollama_chat/x' failed with the error above. No fallback was attempted."
)
CAPABILITIES = {"talker": ["completion"], "agent": ["completion", "tools"]}
# What `ollama show` printed for loyal-6gb on the user's machine, path shortened.
UNREADABLE_ERROR = 'read GGUF metadata "sha256-fd6c": unsupported tensor "blk.0.attn_gate.weight" size overflows'
NO_TOOLS_TALKER = {"name": "talker", "problem": "no_tools", "detail": ""}
# conftest.py takes discovery offline in every test; these talk to a local stub.
_REAL_HTTP_JSON = context_discovery._http_json


@pytest.fixture
def ollama():
    """An HTTP server answering /api/show like Ollama: the URL of its root."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            name = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["model"]
            if name == "broken":
                status, body = 500, {"error": UNREADABLE_ERROR}
            elif self.path == "/api/show" and name in CAPABILITIES:
                status, body = 200, {"capabilities": CAPABILITIES[name]}
            else:
                status, body = 404, {"error": f"model '{name}' not found"}
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode("utf-8"))

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def store(tmp_path, monkeypatch, ollama):
    monkeypatch.setattr(context_discovery, "_http_json", _REAL_HTTP_JSON)
    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models.json")
    models_store._invalidate_models_cache()
    models_store.add_or_update_connection(
        {"id": "box", "label": "Box", "provider": "ollama", "api_key": "", "api_base": f"{ollama}/v1"}
    )
    set_lang("en")
    yield models_store
    models_store._invalidate_models_cache()


def _entry(name, **fields):
    return {"id": f"ollama/{name}", "connection_id": "box", "name": name, "num_ctx": 8192, **fields}


# --- the error in the chat --------------------------------------------------


def test_refusal_names_the_cause_and_the_model_in_both_languages():
    exc = Exception(REFUSAL % "hf.co/LoyalAI/loyal-6gb:latest")
    project = SimpleNamespace(model="ollama/another-model")

    set_lang("en")
    message = _friendly_llm_error(exc, project)
    assert "`hf.co/LoyalAI/loyal-6gb:latest`" in message
    assert "finds no tool support" in message
    assert "parameter value" not in message

    set_lang("pt")
    assert "não encontra suporte a ferramentas" in _friendly_llm_error(exc, project)
    set_lang("en")


def test_refusal_names_a_library_model_as_the_user_typed_it():
    message = _friendly_llm_error(Exception(REFUSAL % "registry.ollama.ai/library/smollm:135m"))
    assert "`smollm:135m`" in message
    assert "registry.ollama.ai" not in message


def test_other_bad_requests_keep_their_message():
    assert "rejected a parameter value" in _friendly_llm_error(Exception("BadRequestError: invalid value for top_k"))


# --- the check --------------------------------------------------------------


@pytest.mark.parametrize("payload, problem", [
    ({"capabilities": ["completion"]}, "no_tools"),
    ({"capabilities": ["completion", "tools"]}, None),
    ({"details": {}}, None),  # an Ollama too old to report capabilities
])
def test_the_reported_capabilities_decide(payload, problem):
    calls = []

    def http(url, headers=None, body=None):
        calls.append((url, headers, body))
        return payload

    entry = {"provider": "ollama", "name": "m", "api_base": "http://box:11434/v1", "api_key": "k",
             "prompt_features": ["web"]}
    found = check_model(entry, http)
    assert (found or {}).get("problem") == problem
    assert calls == [("http://box:11434/api/show", {"Authorization": "Bearer k"}, {"model": "m"})]


def test_an_unreachable_server_is_unknown_not_a_refusal():
    def http(*_args, **_kwargs):
        raise urllib.error.URLError("refused")

    assert check_model({"provider": "ollama", "name": "m", "prompt_features": ["web"]}, http) is None


def test_other_providers_are_not_asked():
    def http(*_args, **_kwargs):
        raise AssertionError("must not be called")

    assert check_model({"provider": "openai", "name": "m", "api_base": "http://x/v1"}, http) is None


def test_only_models_ollama_would_refuse_are_reported(store):
    for name in ("talker", "agent", "missing", "broken"):
        store.add_or_update_model(_entry(name))
    ids = [f"ollama/{name}" for name in ("talker", "agent", "missing", "broken", "unregistered")]
    broken = {"name": "broken", "problem": "unreadable", "detail": UNREADABLE_ERROR}
    assert check_models(ids) == [NO_TOOLS_TALKER, broken]

    # With no feature the request declares no tools, so Ollama accepts it. A file
    # Ollama cannot open does not even talk.
    for name in ("talker", "broken"):
        store.add_or_update_model({**_entry(name, prompt_features=[]), "previous_id": f"ollama/{name}"})
    assert check_models(ids) == [broken]


# --- where it is shown ------------------------------------------------------


@pytest.mark.asyncio
async def test_the_command_line_warns_after_adding(store, monkeypatch):
    warnings = []
    monkeypatch.setattr(cli_catalog.T, "warning", warnings.append)
    await cli_catalog.catalog_models(None, "add", ["name=agent", "connection=box", "num_ctx=8192"])
    assert warnings == []
    await cli_catalog.catalog_models(None, "add", ["name=talker", "connection=box", "num_ctx=8192"])
    assert len(warnings) == 1 and "`talker`" in warnings[0]


@pytest.mark.asyncio
async def test_the_agent_tools_get_the_same_warning(store):
    store.add_or_update_model(_entry("talker"))
    store.add_or_update_model(_entry("broken"))
    assert "does not accept tools" in await catalog_agent_tools._ollama_problem_warning("ollama/talker")
    assert UNREADABLE_ERROR in await catalog_agent_tools._ollama_problem_warning("ollama/broken")
