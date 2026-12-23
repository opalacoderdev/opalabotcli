"""Quick start: a working model in one choice, for a catalog that holds nothing.

Registering a model by hand is two records (a provider connection and a catalog
model) and a dozen fields. On a fresh install that is the whole distance between
installing OpalaBot and the first answer. The quick start offers three ready
configurations and registers each with fields known to work:

* **Local Ollama** -- a small reasoning model with tool calling
  (``lfm2.5-thinking:latest``, 1.2B parameters, ~730 MB), served on this machine.
  It runs under the ``concise`` prompt profile with the default features: the
  request with every feature in detail (~23k tokens) is read from scratch, at a
  few hundred tokens per second, on a CPU-only host (PROJECT_DESIGN 2.8, prompt
  profiles). Its window is set to 32,768 tokens, the context length on the
  model card, above the selection's 8,192 minimum.
* **OpenRouter** -- the OAuth sign-in the desktop app uses
  (``opalabotcli/openrouter_oauth.py``), which provisions ``openrouter/free``.
* **OpenCode Go** -- ``claude-haiku-5-5`` through OpenCode Go's
  OpenAI-compatible gateway, with its 1,000,000-token window as the gateway's
  model listing reports it (``GET https://opencode.ai/zen/go/v1/models``).

This module only provisions the catalog; asking the user is the front-end's
job (``opalabotcli/cli_quickstart.py``).
"""

from __future__ import annotations

from typing import Any, Dict

from . import models_store

LOCAL_MODEL_NAME = "lfm2.5-thinking:latest"
LOCAL_MODEL_NUM_CTX = 32768
#: A small model on a CPU-bound host reads every prompt token from scratch:
#: the concise profile with the default features keeps the request near 3k.
LOCAL_MODEL_PROMPT_PROFILE = "concise"

OPENCODE_GO_LABEL = "OpenCode Go"
OPENCODE_GO_API_BASE = "https://opencode.ai/zen/go/v1"
OPENCODE_GO_PROVIDER = "openai"
OPENCODE_GO_MODEL_NAME = "claude-haiku-5-5"
OPENCODE_GO_NUM_CTX = 1_000_000
#: Where an OpenCode Go subscriber finds the key.
OPENCODE_GO_DOCS_URL = "https://opencode.ai/docs/go/"


def catalog_is_empty() -> bool:
    """True when neither a provider connection nor a model is registered."""
    return not models_store.load_models() and not models_store.load_connections()


def _model_under_connection(connection_id: str, name: str) -> Dict[str, Any] | None:
    for model in models_store.load_models():
        if model.get("connection_id") == connection_id and str(model.get("name") or "").strip() == name:
            return model
    return None


def make_default(model_id: str) -> Dict[str, Any]:
    """Make *model_id* the global default, so every chat without a choice runs on it."""
    return models_store.set_default_model(model_id)


def register_local_ollama_model(name: str = LOCAL_MODEL_NAME) -> Dict[str, Any]:
    """Register *name* under the local Ollama connection and return its entry.

    The model must already be downloaded; registering one that is not would
    leave a default that fails on the first message. A model already registered
    under that connection is returned as it is, never overwritten.
    """
    connection_id = models_store.ensure_local_ollama_connection()
    existing = _model_under_connection(connection_id, name)
    if existing is not None:
        return existing
    model_id = models_store.suggest_model_id("ollama", name, connection_id)
    models_store.add_or_update_model({
        "id": model_id,
        "connection_id": connection_id,
        "provider": "ollama",
        "name": name,
        "supports_thinking": True,
        "num_ctx": LOCAL_MODEL_NUM_CTX,
        "prompt_profile": LOCAL_MODEL_PROMPT_PROFILE,
    })
    return models_store.get_model(model_id) or {}


def _opencode_go_connection() -> Dict[str, Any] | None:
    """An OpenCode Go connection the user already has, matched by its gateway URL."""
    for connection in models_store.load_connections():
        base = str(connection.get("api_base") or "").strip().rstrip("/")
        if base == OPENCODE_GO_API_BASE:
            return connection
    return None


def register_opencode_go(api_key: str) -> Dict[str, Any]:
    """Register (or re-key) the OpenCode Go connection and its Haiku model.

    An existing connection to the same gateway is reused and only its key is
    replaced, so models already registered under it keep working with the new
    key. Returns the model's catalog entry.
    """
    key = str(api_key or "").strip()
    if not key:
        raise ValueError("An OpenCode Go API key is required.")
    connection = _opencode_go_connection()
    if connection is not None:
        connection_id = connection["id"]
        models_store.add_or_update_connection({**connection, "api_key": key})
    else:
        connection_id = models_store.suggest_connection_id(OPENCODE_GO_LABEL)
        models_store.add_or_update_connection({
            "id": connection_id,
            "label": OPENCODE_GO_LABEL,
            "provider": OPENCODE_GO_PROVIDER,
            "api_key": key,
            "api_base": OPENCODE_GO_API_BASE,
        })
    existing = _model_under_connection(connection_id, OPENCODE_GO_MODEL_NAME)
    if existing is not None:
        return existing
    model_id = models_store.suggest_model_id(OPENCODE_GO_PROVIDER, OPENCODE_GO_MODEL_NAME, connection_id)
    models_store.add_or_update_model({
        "id": model_id,
        "connection_id": connection_id,
        "provider": OPENCODE_GO_PROVIDER,
        "name": OPENCODE_GO_MODEL_NAME,
        "supports_thinking": True,
        "num_ctx": OPENCODE_GO_NUM_CTX,
    })
    return models_store.get_model(model_id) or {}
