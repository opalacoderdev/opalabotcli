import json
from unittest.mock import AsyncMock
import pytest


def _catalog(monkeypatch, entry):
    import opalabotcli.models_store as store
    monkeypatch.setattr(store, "get_model", lambda _id: dict(entry))
    monkeypatch.setattr(store, "get_model_by_runtime_id", lambda _id: dict(entry))
    monkeypatch.setattr("opalabotcli.tools._PROJECT_SESSION", None, raising=False)


@pytest.mark.parametrize(
    "model, entry, expected",
    [
        # Ollama: the effort travels as the `think` level, never as its own field.
        (
            "ollama/glm-5.3-flash:cloud",
            {"supports_thinking": True, "api_base": "https://ollama.com"},
            {"think": "low"},
        ),
        # A catalog effort is replaced, not merged with.
        (
            "ollama/glm-5.3:cloud",
            {"supports_thinking": True, "reasoning_effort": "high", "api_base": "https://ollama.com"},
            {"think": "low"},
        ),
        # OpenAI-compatible providers take the parameter itself.
        (
            "openai/google/gemini-3.7-flash",
            {"supports_thinking": True, "api_base": "https://openrouter.ai/api/v1"},
            {"reasoning_effort": "low"},
        ),
    ],
)
def test_reasoning_effort_override_reaches_the_provider(monkeypatch, model, entry, expected):
    from opalabotcli.config import get_agent_llm_kwargs

    _catalog(monkeypatch, entry)
    kwargs = get_agent_llm_kwargs(
        "orchestrator", model_override=model, reasoning_effort_override="low"
    )
    for key, value in expected.items():
        assert kwargs.get(key) == value
    if "think" in expected:
        assert "reasoning_effort" not in kwargs


def test_reasoning_effort_override_skips_models_that_do_not_reason(monkeypatch):
    from opalabotcli.config import get_agent_llm_kwargs

    _catalog(monkeypatch, {"supports_thinking": False, "api_base": "https://openrouter.ai/api/v1"})
    kwargs = get_agent_llm_kwargs(
        "orchestrator",
        model_override="openai/some/plain-model",
        reasoning_effort_override="low",
    )
    assert "reasoning_effort" not in kwargs
    assert "think" not in kwargs


def test_without_override_the_catalog_effort_still_applies(monkeypatch):
    from opalabotcli.config import get_agent_llm_kwargs

    _catalog(monkeypatch, {"supports_thinking": True, "api_base": "https://ollama.com"})
    kwargs = get_agent_llm_kwargs("orchestrator", model_override="ollama/glm-5.3:cloud")
    assert kwargs["think"] is True
