"""Find registered models the Ollama server will refuse, before the first chat.

Ollama refuses any request that declares tools when the installed model lacks
the ``tools`` capability (``<model> does not support tools``, HTTP 400), before
the model generates anything. Two different causes end in that same sentence,
and ``POST {root}/api/show`` tells them apart:

- **no_tools**: the package does not declare tool calling. The model still
  talks once its features are cleared, since a plain chat declares no tools.
- **unreadable**: Ollama cannot open the model file (``/api/show`` answers HTTP
  500), so it finds no capability at all. Seen with GGUF files whose tensors
  need a modified llama.cpp (``unsupported tensor ... size overflows``). The
  model does not run on that server in any way; a plain chat fails too.

This only reports. The entry is registered as the user asked, and tools are
never dropped from a request on its account.
"""
from __future__ import annotations

import json
import os
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, Iterable, List, Optional

NO_TOOLS = "no_tools"
UNREADABLE = "unreadable"

_PROBE_WORKERS = 8


def _error_detail(exc: urllib.error.HTTPError) -> str:
    """Ollama's own words from the body of a failed request."""
    try:
        body = exc.read().decode("utf-8", errors="replace")
    except OSError:
        return str(exc)
    try:
        return str(json.loads(body)["error"])
    except (ValueError, KeyError, TypeError):
        return body.strip() or str(exc)


def _runs_the_agent_with_tools(entry: Dict[str, Any]) -> bool:
    """Whether the main agent would declare tools with *entry*.

    With no feature selected it is a plain chat; an image or speech model is not
    registered to run the agent.
    """
    return bool(entry.get("prompt_features")) and not (
        entry.get("supports_image_generation") or entry.get("supports_speech_synthesis")
    )


def check_model(entry: Dict[str, Any], http: Callable | None = None) -> Optional[Dict[str, str]]:
    """The problem Ollama reports for catalog *entry*, or None.

    ``{"name", "problem", "detail"}``, with Ollama's message as the detail of an
    unreadable model. None also covers what cannot be known: other providers, a
    server that does not answer, a model not installed yet, and an Ollama too
    old to report capabilities.
    """
    from .api_keys import get_env_var_for_model
    from .config import is_ollama_cloud_model
    from .context_discovery import OLLAMA_CLOUD_ROOT, _bearer, _http_json
    from .provider_models import LOCAL_OLLAMA_ROOT

    provider = str(entry.get("provider") or "").strip().lower()
    name = str(entry.get("name") or "").strip()
    if provider not in ("ollama", "ollama_chat") or not name:
        return None
    root = str(entry.get("api_base") or "").strip().rstrip("/")
    if not root:
        root = OLLAMA_CLOUD_ROOT if is_ollama_cloud_model(f"{provider}/{name}") else LOCAL_OLLAMA_ROOT
    if root.endswith("/v1"):
        root = root[:-3]
    api_key = str(entry.get("api_key") or "") or os.getenv(
        get_env_var_for_model(f"{provider}/{name}") or "", ""
    )
    try:
        payload = (http or _http_json)(f"{root}/api/show", headers=_bearer(api_key), body={"model": name})
    except urllib.error.HTTPError as exc:
        if exc.code != 500:
            return None
        return {"name": name, "problem": UNREADABLE, "detail": _error_detail(exc)}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None
    capabilities = payload.get("capabilities") if isinstance(payload, dict) else None
    if not isinstance(capabilities, list) or "tools" in capabilities or not _runs_the_agent_with_tools(entry):
        return None
    return {"name": name, "problem": NO_TOOLS, "detail": ""}


def check_models(model_ids: Iterable[str], http: Callable | None = None) -> List[Dict[str, str]]:
    """The problems Ollama reports among catalog *model_ids*, in their order.

    Blocking (one request per Ollama model): call it off the event loop.
    """
    from .models_store import get_model

    entries = [
        entry for entry in map(get_model, model_ids)
        if entry and str(entry.get("provider") or "").lower() in ("ollama", "ollama_chat")
    ]
    if not entries:
        return []
    with ThreadPoolExecutor(max_workers=_PROBE_WORKERS) as pool:
        return [problem for problem in pool.map(lambda entry: check_model(entry, http), entries) if problem]
