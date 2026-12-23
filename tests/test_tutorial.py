"""Tests for the built-in tutorial chat.

Covers the three contracts the feature rests on:
  1. the guide files are the single source of truth and stay in language parity;
  2. the usage guide reaches the orchestrator's system prompt for the tutorial chat
     only, so no other conversation pays context for it;
  3. the endpoints are idempotent (reopening returns the same chat, not a new welcome)
     and fail loudly on an unknown topic instead of answering the nearest one.
"""

import json
from unittest.mock import AsyncMock

import pytest

from opalabotcli.memgpt_runtime import build_chat_orchestrator
from opalabotcli.project import ProjectData, ProjectStore, tutorial_chat_id
from opalabotcli.tutorial import (
    get_topic,
    load_guide,
    load_intro,
    load_topics,
    normalize_lang,
    resolve_lang,
    topic_menu,
    tutorial_system_block,
)


# ---------------------------------------------------------------------------
# 1. The guide files
# ---------------------------------------------------------------------------

def test_normalize_lang_maps_ui_tags_onto_the_two_guides():
    assert normalize_lang("en") == "en"
    assert normalize_lang("en-US") == "en"
    assert normalize_lang("pt") == "pt"
    assert normalize_lang("pt-BR") == "pt"
    # Anything unrecognised falls back to the same default load_ui_settings uses.
    assert normalize_lang("") == "pt"
    assert normalize_lang(None) == "pt"
    assert normalize_lang("de") == "pt"


def _stored_lang(monkeypatch, stored, os_lang):
    """Pretend the saved setting and the OS language are ``stored`` and ``os_lang``."""
    monkeypatch.setattr("opalabotcli.ui_settings.load_ui_settings", lambda: {"lang": stored})
    monkeypatch.setattr("opalabotcli.config.DEFAULT_LANG", os_lang)


def test_resolve_lang_prefers_the_language_the_caller_names(monkeypatch):
    _stored_lang(monkeypatch, "pt-BR", "pt")
    assert resolve_lang("en") == "en"


def test_resolve_lang_uses_the_saved_setting_when_the_caller_names_none(monkeypatch):
    _stored_lang(monkeypatch, "en", "pt")
    assert resolve_lang() == "en"
    assert resolve_lang("") == "en"


def test_resolve_lang_follows_the_os_when_nothing_was_ever_chosen(monkeypatch):
    # The saved setting is "" until the user picks a language. That used to reach
    # normalize_lang as-is and select the Portuguese guide, and with it a Portuguese
    # pilot skill, for an English interface.
    _stored_lang(monkeypatch, "", "en")
    assert resolve_lang() == "en"
    _stored_lang(monkeypatch, "", "pt")
    assert resolve_lang() == "pt"


def test_both_guides_expose_the_same_topics_in_the_same_order():
    en = [t["id"] for t in load_topics("en")]
    pt = [t["id"] for t in load_topics("pt")]
    assert en == pt, "the two guides drifted apart"
    assert len(en) == len(set(en)), f"duplicate topic ids: {en}"


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_every_topic_has_a_question_and_an_answer(lang):
    topics = load_topics(lang)
    assert topics, f"[{lang}] no topics parsed from the guide"
    for topic in topics:
        assert topic["question"].strip(), f"[{lang}] topic '{topic['id']}' has no question"
        assert topic["answer"].strip(), f"[{lang}] topic '{topic['id']}' has no answer"


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_intro_is_present_and_drops_the_file_title(lang):
    intro = load_intro(lang)
    assert intro.strip()
    # The `# OpalaBot …` title is useful in the file but redundant as the first line
    # of a chat message.
    assert not intro.startswith("# ")


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_guide_covers_the_topics_the_tutorial_promises(lang):
    ids = {t["id"] for t in load_topics(lang)}
    assert {
        "providers", "models", "settings", "projects",
        "project-settings", "asset-store", "tools-features",
        "docker-sandbox", "local-models", "local-skills", "cloud-for-big-data",
        "monitors", "skill-pack", "self-config", "prompt-profiles",
    } <= ids


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_prompt_profiles_topic_weighs_both_profiles(lang):
    """The topic explains both profiles with their pros and cons, says the tools
    are the same under both (the profile never changes what the agent can do),
    and comes right after the models topic that links to it."""
    answer = get_topic("prompt-profiles", lang)["answer"]
    words = {
        "en": ("Detailed: pros and cons", "Concise: pros and cons", "The tools are the same",
               "truncating input prompt", "Which one to use"),
        "pt": ("Detalhado: prós e contras", "Conciso: prós e contras", "As ferramentas são as mesmas",
               "truncating input prompt", "Qual usar"),
    }[lang]
    for word in words:
        assert word in answer, word
    ids = [t["id"] for t in load_topics(lang)]
    assert ids[ids.index("models") + 1] == "prompt-profiles"
    question = get_topic("prompt-profiles", lang)["question"]
    assert question in get_topic("models", lang)["answer"].replace("\n  ", " ")


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_self_config_topic_explains_the_key_the_approval_and_plan_mode(lang):
    """The assistant configures providers and models itself (PROJECT_DESIGN 2.20.2);
    the guide must say the key never reaches it, that every change is approved,
    and what happens in plan mode -- the three things a user needs to trust it."""
    answer = get_topic("self-config", lang)["answer"]
    words = {
        "en": ("password field", "never paste an API key", "even in auto mode", "plan"),
        "pt": ("campo de senha", "nunca cole uma chave de API", "inclusive no modo auto", "plan"),
    }[lang]
    for word in words:
        assert word in answer, word
    overview = get_topic("overview", lang)["answer"]
    assert ("self-awareness" if lang == "en" else "consciência de si mesmo") in overview


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_docker_sandbox_topic_clarifies_experimental_status(lang):
    """The user requires making it clear that Docker sandbox is experimental."""
    topic = get_topic("docker-sandbox", lang)
    assert topic is not None, f"[{lang}] topic 'docker-sandbox' missing"
    answer = topic["answer"]
    assert "experimental" in answer.lower(), f"[{lang}] 'docker-sandbox' answer must state it is experimental"


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_monitors_topic_clarifies_experimental_status(lang):
    """The user requires making it clear that monitor agents are experimental."""
    topic = get_topic("monitors", lang)
    assert topic is not None, f"[{lang}] topic 'monitors' missing"
    answer = topic["answer"]
    assert "EXPERIMENTAL" in answer, f"[{lang}] 'monitors' answer must state it is experimental"
    # The warning opens the answer, before anything about how to use the feature.
    assert answer.lstrip().startswith(">") and "EXPERIMENTAL" in answer.split("\n\n", 1)[0]
    assert "opalabotcli monitors" in answer and "register" not in answer.split("\n\n", 1)[0]
    tools = get_topic("tools-features", lang)["answer"]
    assert "(Experimental)" in tools and ("Monitor Agents" in tools or "Agentes Monitores" in tools)


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_asset_store_topic_covers_skills_and_templates(lang):
    answer = get_topic("asset-store", lang)["answer"]
    assert "Skills" in answer or "skills" in answer
    assert "template" in answer.lower()


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_skill_pack_topic_names_every_skill_of_the_pack(lang):
    """The guide is how users learn the pack exists: a skill added to the pack
    (assetstore_sources/skills/manifest.yaml) and left out of the topic is one
    nobody is told about."""
    import os
    import yaml

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "assetstore_sources", "skills", "manifest.yaml"), encoding="utf-8") as f:
        pack = list(yaml.safe_load(f)["skills"])
    answer = get_topic("skill-pack", lang)["answer"]
    missing = [name for name in pack if f"`{name}`" not in answer and f"`/{name}" not in answer]
    assert not missing, f"[{lang}] skill-pack topic does not mention {missing}"
    # /clear_project_data erases every chat: the topic must steer away from it
    # and point at the commands that start a fresh chat instead.
    assert "/clear_project_data" in answer and "/clear`" in answer and "/chat new" in answer


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_project_settings_covers_empty_response_fallback(lang):
    settings_ans = get_topic("project-settings", lang)["answer"]
    assert "empty_response_reasoning_fallback" in settings_ans
    general_settings_ans = get_topic("settings", lang)["answer"]
    assert "empty_response_reasoning_fallback" in general_settings_ans


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_cloud_topic_names_ollama_cloud_and_openrouter(lang):
    """The user's core ask: steer large-data work at cloud models."""
    answer = get_topic("cloud-for-big-data", lang)["answer"]
    assert "https://ollama.com" in answer
    assert "OpenRouter" in answer
    assert ":cloud" in answer


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_topic_menu_carries_ids_and_questions_only(lang):
    menu = topic_menu(lang)
    assert menu
    for entry in menu:
        assert set(entry) == {"id", "question"}


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_get_topic_returns_none_for_an_unknown_id(lang):
    assert get_topic("no-such-topic", lang) is None
    assert get_topic("", lang) is None


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_system_block_contains_the_whole_guide(lang):
    block = tutorial_system_block(lang)
    assert load_guide(lang).strip() in block
    for topic in load_topics(lang):
        assert topic["question"] in block


# ---------------------------------------------------------------------------
# 2. The guide reaches the orchestrator for the tutorial chat only
# ---------------------------------------------------------------------------

def _project(tmp_path, chat_id):
    return ProjectData(
        name="t", project_name="t",
        project_path=str(tmp_path), model="ollama/proj-model",
        current_chat_id=chat_id,
    )


def test_tutorial_chat_id_is_reserved_and_derived():
    assert tutorial_chat_id("myproj") == "tutorial_myproj"


def test_orchestrator_loads_the_guide_in_the_tutorial_chat(tmp_path):
    agent = build_chat_orchestrator(_project(tmp_path, tutorial_chat_id("t")), None)
    assert "OpalaBot Tutorial (this chat only)" in agent.system_prompt
    assert "cloud-for-big-data ::" in agent.system_prompt


def test_orchestrator_does_not_load_the_guide_in_other_chats(tmp_path):
    agent = build_chat_orchestrator(_project(tmp_path, "main_t"), None)
    assert "OpalaBot Tutorial (this chat only)" not in agent.system_prompt


# ---------------------------------------------------------------------------
# 3. The endpoints
# ---------------------------------------------------------------------------


async def _post(server, path, payload):
    await server.route_api(
        "POST", path, {}, {}, json.dumps(payload).encode("utf-8"), AsyncMock()
    )


# ---------------------------------------------------------------------------
# 4. The pilot-project skill is generated from the same guide
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_external_agents_topic_says_what_is_lost_and_warns_about_the_snap(lang):
    """External agents work outside OpalaBot's turns: their turns are
    checkpointed through OpalaBot's plugin, only where OpalaBot has the project
    open; otherwise undo is up to the agent; their conversations reach the phone
    only when shared, without tool output; and in the snap they may not work."""
    en = lang == "en"
    text = " ".join(get_topic("external-agents", lang)["answer"].split())
    assert "Review" in text and "checkpoint" in text
    assert "snap" in text and ".deb" in text
    # The plugin, installed with the agent's own commands, checkpoints both agents.
    assert "plugin" in text
    assert "claude plugin install" in text and "agy plugin install" in text
    assert ("Agent checkpoint — Claude Code" if en else "Checkpoint do agente — Claude Code") in text
    assert ("Agent checkpoint — Antigravity CLI" if en else "Checkpoint do agente — Antigravity CLI") in text
    # Without OpalaBot on the project the turn passes silently; hooks need a trusted folder.
    assert ("OpalaBot must be open on that project" if en else "O OpalaBot precisa estar aberto naquele projeto") in text
    assert ("silently, without a checkpoint" if en else "em silêncio, sem checkpoint") in text
    assert ("folder you trusted" if en else "pasta em que você confiou") in text
    # The robot button still opens an agent; without the plugin Claude Code is per session.
    assert ("robot button" if en else "botão de robô") in text and "--mcp-config" in text
    # The phone: off by default, read-only, no tool output, Google Drive, no deletion when off.
    assert ("The agents' conversations on your phone" if en else "Conversas dos agentes no celular") in text
    assert ("does not send tool output" if en else "não envia a saída das ferramentas") in text
    assert ("read-only" if en else "somente leitura") in text
    assert ("your Google Drive" if en else "seu Google Drive") in text
    assert ("Conversations and history" if en else "Conversas e histórico") in text
    assert ("Remove shared conversations" if en else "Remover conversas compartilhadas") in text


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_agent_teams_topic_clarifies_experimental_status(lang):
    """The user requires marking agent teams as experimental (PROJECT_DESIGN 2.35)."""
    topic = get_topic("agent-teams", lang)
    assert topic is not None, f"[{lang}] topic 'agent-teams' missing"
    answer = topic["answer"]
    # The warning opens the answer, before anything about how to use the feature.
    assert answer.lstrip().startswith(">") and "EXPERIMENTAL" in answer.split("\n\n", 1)[0]
    assert "/set-team-model" in answer and ".opalabotcli/teams/" in answer
    tools = get_topic("tools-features", lang)["answer"]
    assert ("Agent Teams (Experimental)" in tools) or ("Times de Agentes (Experimental)" in tools)
