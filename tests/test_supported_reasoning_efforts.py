"""A model may declare the reasoning-effort levels its provider accepts.

GLM-5.4 behind OpenCode Go takes `low`/`high`/`max` and answers `medium` with
`[400005] Model does not support disabling thinking. Please use low, high, or
max.` The catalog records such a set in `supported_reasoning_efforts`; the chat
selectors offer only those levels, and a request for another one fails before it
leaves, with a message naming the accepted levels. No level is ever replaced by
a neighbouring one.
"""

import asyncio

import pytest

import opalabotcli.terminal as T
from opalabotcli.project import ProjectStore
from opalabotcli.reasoning_effort import (
    DEFAULT_OFFERED_REASONING_EFFORTS,
    UnsupportedReasoningEffortError,
    effort_is_supported,
    normalize_supported_reasoning_efforts,
    offered_reasoning_efforts,
)

GLM_LEVELS = ["low", "high", "max"]


@pytest.fixture(autouse=True)
def _no_leaked_session():
    yield
    import opalabotcli.tools as tools

    tools._PROJECT_SESSION = None


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    from opalabotcli import models_store

    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models_store.json")

    def register(model_id, provider="openai", **fields):
        connection = f"c-{provider}"
        if models_store.get_connection(connection) is None:
            models_store.add_or_update_connection({
                "id": connection, "label": provider, "provider": provider,
                "api_key": "k", "api_base": fields.pop("api_base", "https://example.test/v1"),
            })
        else:
            fields.pop("api_base", None)
        existing = {"previous_id": model_id} if models_store.get_model(model_id) else {}
        models_store.add_or_update_model(
            {"id": model_id, "connection_id": connection, "name": model_id.split("/", 1)[-1],
             **existing, **fields}
        )
        return models_store.get_model(model_id)

    return register


@pytest.fixture
def store(tmp_path):
    store = ProjectStore(db_path=str(tmp_path / "projects.db"))
    store.create(
        name="myproj", mode="auto", model="openai/glm-5.4",
        project_name="My Project", project_path=str(tmp_path),
    )
    store.create_chat("myproj", "c1", "Chat")
    return store


# ── The level sets ───────────────────────────────────────────────────────────


def test_levels_are_normalized_to_known_ones_in_depth_order():
    assert normalize_supported_reasoning_efforts("max, LOW high") == GLM_LEVELS
    assert normalize_supported_reasoning_efforts(["high", "low", "high"]) == ["low", "high"]
    assert normalize_supported_reasoning_efforts(None) == []
    # Loading tolerates an unknown level; a form or command does not.
    assert normalize_supported_reasoning_efforts(["low", "turbo"]) == ["low"]
    with pytest.raises(ValueError, match="turbo"):
        normalize_supported_reasoning_efforts(["low", "turbo"], strict=True)


def test_an_undeclared_list_lets_every_level_through_and_none_is_never_refused():
    assert effort_is_supported([], "medium")
    assert effort_is_supported(GLM_LEVELS, "high")
    assert not effort_is_supported(GLM_LEVELS, "medium")
    assert effort_is_supported(GLM_LEVELS, "none")
    assert effort_is_supported(GLM_LEVELS, None)


def test_a_level_is_offered_only_when_every_declaring_model_accepts_it():
    assert offered_reasoning_efforts([None, []]) == list(DEFAULT_OFFERED_REASONING_EFFORTS)
    assert offered_reasoning_efforts([GLM_LEVELS, None]) == GLM_LEVELS
    assert offered_reasoning_efforts([GLM_LEVELS, ["low", "medium", "high"]]) == ["low", "high"]


# ── The catalog ──────────────────────────────────────────────────────────────


def test_the_catalog_stores_the_levels_a_model_accepts(catalog):
    entry = catalog("openai/glm-5.4", supports_thinking=True, supported_reasoning_efforts=["max", "low", "high"])
    assert entry["supported_reasoning_efforts"] == GLM_LEVELS

    plain = catalog("openai/other", supports_thinking=True)
    assert plain["supported_reasoning_efforts"] == []


def test_the_catalog_refuses_an_unknown_level(catalog):
    with pytest.raises(ValueError, match="turbo"):
        catalog("openai/glm-5.4", supports_thinking=True, supported_reasoning_efforts=["low", "turbo"])


def test_the_catalog_default_effort_must_be_one_the_model_accepts(catalog):
    with pytest.raises(ValueError, match="medium"):
        catalog(
            "openai/glm-5.4", supports_thinking=True,
            supported_reasoning_efforts=GLM_LEVELS, reasoning_effort="medium",
        )
    entry = catalog(
        "openai/glm-5.4", supports_thinking=True,
        supported_reasoning_efforts=GLM_LEVELS, reasoning_effort="max",
    )
    assert entry["reasoning_effort"] == "max"
    # `none` sends no effort, so no list can refuse it.
    entry = catalog(
        "openai/glm-5.4", supports_thinking=True,
        supported_reasoning_efforts=GLM_LEVELS, reasoning_effort="none",
    )
    assert entry["reasoning_effort"] == "none"


# ── What reaches the provider ────────────────────────────────────────────────


def test_a_supported_override_reaches_the_provider(catalog):
    from opalabotcli.config import get_agent_llm_kwargs

    catalog("openai/glm-5.4", supports_thinking=True, supported_reasoning_efforts=GLM_LEVELS)
    kwargs = get_agent_llm_kwargs("memgpt", model_override="openai/glm-5.4", reasoning_effort_override="high")

    assert kwargs["reasoning_effort"] == "high"
    # The declaration describes the model; it is never sent.
    assert "supported_reasoning_efforts" not in kwargs


def test_an_unsupported_override_fails_before_the_request_naming_the_accepted_levels(catalog):
    from opalabotcli.config import get_agent_llm_kwargs

    catalog("openai/glm-5.4", supports_thinking=True, supported_reasoning_efforts=GLM_LEVELS)
    with pytest.raises(UnsupportedReasoningEffortError) as raised:
        get_agent_llm_kwargs("memgpt", model_override="openai/glm-5.4", reasoning_effort_override="medium")

    message = str(raised.value)
    assert "openai/glm-5.4" in message
    assert "low, high, max" in message
    assert "'medium'" in message


def test_following_the_catalog_sends_no_effort_and_is_never_refused(catalog):
    from opalabotcli.config import get_agent_llm_kwargs

    catalog("openai/glm-5.4", supports_thinking=True, supported_reasoning_efforts=GLM_LEVELS)
    kwargs = get_agent_llm_kwargs("memgpt", model_override="openai/glm-5.4")

    assert "reasoning_effort" not in kwargs


def test_a_model_that_does_not_reason_is_not_checked(catalog):
    from opalabotcli.config import get_agent_llm_kwargs

    catalog("openai/plain", supports_thinking=False, supported_reasoning_efforts=["high"])
    kwargs = get_agent_llm_kwargs("memgpt", model_override="openai/plain", reasoning_effort_override="medium")

    assert "reasoning_effort" not in kwargs


def test_an_undeclared_model_is_sent_whatever_level_was_chosen(catalog):
    from opalabotcli.config import get_agent_llm_kwargs

    catalog("openai/other", supports_thinking=True)
    kwargs = get_agent_llm_kwargs("memgpt", model_override="openai/other", reasoning_effort_override="medium")

    assert kwargs["reasoning_effort"] == "medium"


def test_max_travels_as_a_think_level_on_ollama(catalog):
    from opalabotcli.config import get_agent_llm_kwargs

    catalog(
        "ollama/glm:cloud", provider="ollama", api_base="http://localhost:11434",
        supports_thinking=True, supported_reasoning_efforts=["low", "high", "max"],
    )
    kwargs = get_agent_llm_kwargs("memgpt", model_override="ollama/glm:cloud", reasoning_effort_override="max")

    assert kwargs["think"] == "max"


def test_a_chat_at_an_unsupported_level_does_not_reach_the_provider(store, catalog):
    from opalabotcli.memgpt_runtime import build_chat_orchestrator

    catalog("openai/glm-5.4", supports_thinking=True, supported_reasoning_efforts=GLM_LEVELS)
    store.set_chat_reasoning_effort("myproj", "c1", "medium")

    with pytest.raises(UnsupportedReasoningEffortError, match="low, high, max"):
        build_chat_orchestrator(store.load("myproj", chat_id="c1"), store)

    store.set_chat_reasoning_effort("myproj", "c1", "max")
    kwargs = build_chat_orchestrator(store.load("myproj", chat_id="c1"), store).model_kwargs
    assert kwargs["reasoning_effort"] == "max"


# ── Command-line interface ───────────────────────────────────────────────────


@pytest.fixture
def cli(store, monkeypatch):
    from opalabotcli.cli_commands import REPLState

    said = []
    for level in ("info", "success", "warning", "error"):
        monkeypatch.setattr(T, level, lambda msg, level=level: said.append((level, msg)))
    state = REPLState(store.load("myproj", chat_id="c1"), store, renderer=object())
    return state, said


def _effort(state, *args):
    from opalabotcli.cli_commands import _registry

    return asyncio.run(_registry.dispatch(state, "/effort", list(args)))


def test_the_cli_menu_offers_only_the_levels_the_model_accepts(store, catalog, cli, monkeypatch):
    state, _said = cli
    catalog("openai/glm-5.4", supports_thinking=True, supported_reasoning_efforts=GLM_LEVELS)
    offered = []

    async def closed(title, options, current):
        offered.extend(key for key, _label in options)
        return None

    monkeypatch.setattr(T, "_async_choose_hook", closed)
    _effort(state)

    assert offered == ["default", *GLM_LEVELS]


def test_the_cli_refuses_a_level_the_model_does_not_accept(store, catalog, cli):
    state, said = cli
    catalog("openai/glm-5.4", supports_thinking=True, supported_reasoning_efforts=GLM_LEVELS)
    store.set_chat_reasoning_effort("myproj", "c1", "low")

    _effort(state, "medium")

    assert said[-1][0] == "error"
    assert "low, high, max" in said[-1][1]
    assert store.get_chat_reasoning_effort("myproj", "c1") == "low"

    _effort(state, "max")
    assert store.get_chat_reasoning_effort("myproj", "c1") == "max"


def test_the_cli_model_command_reads_the_levels(tmp_path, monkeypatch):
    from opalabotcli.cli_catalog import ArgumentError, _MODEL_ALIASES, _MODEL_FIELDS, parse_pairs

    values, _extra = parse_pairs(["efforts=low,high,max"], _MODEL_FIELDS, _MODEL_ALIASES)
    assert values == {"supported_reasoning_efforts": GLM_LEVELS}

    values, _extra = parse_pairs(["supported_reasoning_efforts=none"], _MODEL_FIELDS, _MODEL_ALIASES)
    assert values == {"supported_reasoning_efforts": []}

    with pytest.raises(ArgumentError, match="turbo"):
        parse_pairs(["efforts=low,turbo"], _MODEL_FIELDS, _MODEL_ALIASES)
