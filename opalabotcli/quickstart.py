"""Quick start: a working model in one choice, for a catalog that holds nothing.

Registering a model by hand is two records (a provider connection and a catalog
model) and a dozen fields. On a fresh install that is the whole distance between
installing OpalaBot and the first answer. The quick start offers three ready
configurations and registers each with fields known to work:

* **Local Ollama** -- a small model with tool calling, served on this machine,
  which the user picks from a short list (``opalabotcli/local_models.py``).
  It runs under the ``concise`` prompt profile with ``QUICKSTART_FEATURES``: the
  request with every feature in detail (~23k tokens) is read from scratch, at a
  few hundred tokens per second, on a CPU-only host (PROJECT_DESIGN 2.8, prompt
  profiles). Its window is set to 32,768 tokens, which every listed model
  supports, above the selection's 8,192 minimum.
* **OpenRouter** -- the OAuth sign-in the desktop app uses
  (``opalabotcli/openrouter_oauth.py``), which provisions ``openrouter/free``.
* **OpenCode Go** -- ``claude-haiku-5-5`` through OpenCode Go's
  OpenAI-compatible gateway, with its 1,000,000-token window as the gateway's
  model listing reports it (``GET https://opencode.ai/zen/go/v1/models``).

Each model the quick start sets up holds the default features plus
``catalog`` (``QUICKSTART_FEATURES``): it is the user's first and often only
model, so it is the one asked to "add OpenRouter" or "register this model",
and without the catalog tools it could only say it could not. The changes
still ask the user in every mode, and keys go through a password field, never
the chat (``opalabotcli/catalog_agent_tools.py``).

This module only provisions the catalog; asking the user is the front-end's
job (``opalabotcli/cli_quickstart.py``).
"""

from __future__ import annotations

from typing import Any, Dict

from . import models_store
from .prompt_profiles import DEFAULT_FEATURES, normalize_features

#: The features of a model the quick start sets up: the defaults, plus the
#: catalog tools, so the first model can register providers and models.
QUICKSTART_FEATURES: tuple[str, ...] = tuple(normalize_features([*DEFAULT_FEATURES, "catalog"]))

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


def grant_catalog_feature(model_id: str) -> Dict[str, Any]:
    """Add ``catalog`` to the features of *model_id*, keeping the others.

    For the model the OpenRouter sign-in registered, which the sign-in creates
    with the default features. Returns the updated entry.
    """
    model = models_store.get_model(model_id)
    if model is None:
        raise ValueError(f"No model '{model_id}' in the catalog.")
    features = list(model.get("prompt_features") or [])
    if "catalog" not in features:
        models_store.add_or_update_model({
            **model, "prompt_features": normalize_features([*features, "catalog"]), "previous_id": model_id,
        })
    return models_store.get_model(model_id) or {}


def make_default(model_id: str) -> Dict[str, Any]:
    """Make *model_id* the global default, so every chat without a choice runs on it."""
    return models_store.set_default_model(model_id)


def register_local_ollama_model(name: str, *, thinking: bool = True, images: bool = False) -> Dict[str, Any]:
    """Register *name* under the local Ollama connection and return its entry.

    *images* declares a vision model (``force_vision``): LiteLLM's registry does
    not know the local ones, and images would not be sent to it.

    The model must already be downloaded; registering one that is not would
    leave a default that fails on the first message. A model already registered
    under that connection is returned as it is, never overwritten.
    """
    connection_id = models_store.ensure_local_ollama_connection()
    existing = _model_under_connection(connection_id, name)
    if existing is not None:
        return existing
    model_id = models_store.suggest_model_id("ollama", name, connection_id)
    vision = {"force_vision": True} if images else {}
    models_store.add_or_update_model({
        **vision,
        "id": model_id,
        "connection_id": connection_id,
        "provider": "ollama",
        "name": name,
        "supports_thinking": thinking,
        "num_ctx": LOCAL_MODEL_NUM_CTX,
        "prompt_profile": LOCAL_MODEL_PROMPT_PROFILE,
        "prompt_features": list(QUICKSTART_FEATURES),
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
        "prompt_features": list(QUICKSTART_FEATURES),
    })
    return models_store.get_model(model_id) or {}
