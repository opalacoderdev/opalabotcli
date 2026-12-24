"""List the models a provider connection offers, from the provider itself.

The Add Model form asks for a model name "as the provider exposes it"; this
asks the provider for those names, so the user can pick one instead of looking
it up. The mobile app has the same function on its connections
(``mobile/src/agent/providers.js: listProviderModels``).

- OpenAI-compatible servers (OpenAI, OpenRouter, DeepSeek, Groq, Mistral, xAI,
  OpenCode, vLLM, LM Studio, LiteLLM proxy, ...): ``GET {api_base}/models``.
- Anthropic: ``GET /v1/models``, page by page.
- Gemini: ``GET /v1beta/models``, page by page; names lose their ``models/``
  prefix, which LiteLLM's ``gemini/<name>`` does not carry.
- Ollama, local or ollama.com: ``GET {root}/api/tags``.

Ids are returned exactly as the provider spells them: that spelling is what a
request must carry. A connection without an ``api_base`` uses the provider's
public address when it is one of the providers above; for any other provider
the listing fails and says that the connection needs its API base URL, rather
than guessing an address.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

LISTING_TIMEOUT_SECONDS = 15.0
# Paged listings (Anthropic, Gemini) stop here, so a provider that keeps
# answering "more" cannot hold the request open forever.
MAX_PAGES = 20

ANTHROPIC_API_BASE = "https://api.anthropic.com"
ANTHROPIC_VERSION = "2023-06-01"
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
LOCAL_OLLAMA_ROOT = "http://localhost:11434"

# The public address of each OpenAI-compatible provider whose connection may
# leave ``api_base`` empty, as LiteLLM does for these prefixes.
OPENAI_COMPATIBLE_BASES: Dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "deepseek": "https://api.deepseek.com",
    "groq": "https://api.groq.com/openai/v1",
    "mistral": "https://api.mistral.ai/v1",
    "xai": "https://api.x.ai/v1",
}


class ProviderModelsError(RuntimeError):
    """The provider's model list could not be read; the message says why."""


HttpGet = Callable[[str, Dict[str, str]], Tuple[int, str]]


def _http_get(url: str, headers: Dict[str, str]) -> Tuple[int, str]:
    """GET *url*; return (status, body). Network failures raise ProviderModelsError."""
    from .config import opalabot_user_agent

    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": opalabot_user_agent(), **headers},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=LISTING_TIMEOUT_SECONDS) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        return exc.code, body
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise ProviderModelsError(f"Could not reach {_without_query(url)}: {reason}") from exc


def _without_query(url: str) -> str:
    return url.split("?", 1)[0]


def _get_json(http: HttpGet, url: str, headers: Dict[str, str]) -> Any:
    status, body = http(url, headers)
    if status < 200 or status >= 300:
        detail = " ".join(str(body or "").split())[:300]
        raise ProviderModelsError(
            f"The provider answered HTTP {status} for {_without_query(url)}"
            + (f": {detail}" if detail else ".")
        )
    try:
        return json.loads(body)
    except ValueError as exc:
        raise ProviderModelsError(
            f"{_without_query(url)} did not return a model list (the answer is not JSON)."
        ) from exc


def _bearer(api_key: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {api_key}"} if api_key else {}


def _ids_from_listing(payload: Any) -> List[str]:
    """Model ids from an OpenAI-style listing (``data``) or a ``models`` array."""
    if isinstance(payload, dict):
        items = payload.get("data")
        if not isinstance(items, list):
            items = payload.get("models")
    else:
        items = payload
    if not isinstance(items, list):
        raise ProviderModelsError("The provider's answer holds no model list.")
    ids: List[str] = []
    for item in items:
        if isinstance(item, str):
            ids.append(item)
        elif isinstance(item, dict):
            ids.append(str(item.get("id") or item.get("name") or item.get("model") or ""))
    return [model_id.strip() for model_id in ids if model_id and model_id.strip()]


def _openai_compatible(api_base: str, api_key: str, http: HttpGet) -> List[str]:
    return _ids_from_listing(_get_json(http, f"{api_base.rstrip('/')}/models", _bearer(api_key)))


def _anthropic(api_base: str, api_key: str, http: HttpGet) -> List[str]:
    root = (api_base or ANTHROPIC_API_BASE).rstrip("/")
    if root.endswith("/v1"):
        root = root[:-3]
    headers = {"anthropic-version": ANTHROPIC_VERSION}
    if api_key:
        headers["x-api-key"] = api_key
    ids: List[str] = []
    after: Optional[str] = None
    for _ in range(MAX_PAGES):
        query = {"limit": "1000", **({"after_id": after} if after else {})}
        payload = _get_json(http, f"{root}/v1/models?{urllib.parse.urlencode(query)}", headers)
        ids.extend(_ids_from_listing(payload))
        if not (isinstance(payload, dict) and payload.get("has_more") and payload.get("last_id")):
            break
        after = str(payload["last_id"])
    return ids


def _gemini(api_base: str, api_key: str, http: HttpGet) -> List[str]:
    if api_base:
        # A configured address is Gemini's OpenAI-compatible endpoint or a proxy.
        ids = _openai_compatible(api_base, api_key, http)
    else:
        headers = {"x-goog-api-key": api_key} if api_key else {}
        ids = []
        token: Optional[str] = None
        for _ in range(MAX_PAGES):
            query = {"pageSize": "1000", **({"pageToken": token} if token else {})}
            payload = _get_json(http, f"{GEMINI_API_BASE}/models?{urllib.parse.urlencode(query)}", headers)
            ids.extend(_ids_from_listing(payload))
            token = payload.get("nextPageToken") if isinstance(payload, dict) else None
            if not token:
                break
    return [model_id[len("models/"):] if model_id.startswith("models/") else model_id for model_id in ids]


def _ollama(api_base: str, api_key: str, http: HttpGet) -> List[str]:
    root = (api_base or LOCAL_OLLAMA_ROOT).rstrip("/")
    if root.endswith("/v1"):
        root = root[:-3]
    payload = _get_json(http, f"{root}/api/tags", _bearer(api_key))
    return _ids_from_listing(payload)


def _api_key_for(connection: Dict[str, Any], provider: str) -> str:
    api_key = str(connection.get("api_key") or "")
    if api_key or not provider:
        return api_key
    # The same credential a request would use: a connection may leave the key
    # to the provider's environment variable, as LiteLLM does.
    from .api_keys import get_env_var_for_model

    return os.getenv(get_env_var_for_model(f"{provider}/model") or "", "")


def check_key(connection: Dict[str, Any], http: HttpGet | None = None) -> None:
    """Raise ProviderModelsError when the provider refuses the connection's key.

    Only for OpenRouter, whose model list is public: the other providers refuse
    a wrong key when asked for their models.
    """
    if str(connection.get("provider") or "").strip().lower() != "openrouter":
        return
    base = str(connection.get("api_base") or "").strip() or OPENAI_COMPATIBLE_BASES["openrouter"]
    _get_json(http or _http_get, f"{base.rstrip('/')}/key", _bearer(_api_key_for(connection, "openrouter")))


def list_provider_models(connection: Dict[str, Any], http: HttpGet | None = None) -> List[str]:
    """The model ids *connection*'s provider offers, sorted, without repeats.

    Raises ProviderModelsError with the reason when the list cannot be read.
    """
    http = http or _http_get
    provider = str(connection.get("provider") or "").strip().lower()
    api_base = str(connection.get("api_base") or "").strip()
    api_key = _api_key_for(connection, provider)

    if provider in ("ollama", "ollama_chat"):
        ids = _ollama(api_base, api_key, http)
    elif provider == "anthropic":
        ids = _anthropic(api_base, api_key, http)
    elif provider == "gemini":
        ids = _gemini(api_base, api_key, http)
    else:
        base = api_base or OPENAI_COMPATIBLE_BASES.get(provider, "")
        if not base:
            raise ProviderModelsError(
                f"OpalaBot does not know where the provider \"{provider or '(none)'}\" lists its models. "
                "Set the connection's API base URL (the address that answers /models) and try again."
            )
        ids = _openai_compatible(base, api_key, http)
    return sorted(set(ids), key=str.lower)
