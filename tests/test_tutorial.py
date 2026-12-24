"""Tests for the built-in tutorial chat.

Covers the three contracts the feature rests on:
  1. the guide files are the single source of truth and stay in language parity;
  2. the usage guide reaches the orchestrator's system prompt for the tutorial chat
     only, so no other conversation pays context for it;
  3. `/guide` shows a topic without a model, and refuses an unknown one instead of
     answering the nearest;
  4. what the guide tells the user to type exists.
"""

import asyncio
import json
import os
import re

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
        "command-line", "cli-models", "models", "settings", "projects",
        "project-settings", "asset-store", "tools-features",
        "docker-sandbox", "local-models", "local-skills", "cloud-for-big-data",
        "monitors", "skill-pack", "self-config", "prompt-profiles",
        "undo", "plugins-hooks", "editors",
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


# ---------------------------------------------------------------------------
# 3. /guide
# ---------------------------------------------------------------------------


@pytest.fixture
def guide(monkeypatch, capsys):
    from opalabotcli import i18n
    from opalabotcli.cli_guide import cmd_guide

    before = i18n.get_lang()

    def run(*args, lang="en"):
        i18n.set_lang(lang)
        asyncio.run(cmd_guide(None, list(args)))
        return " ".join(capsys.readouterr().out.split())

    yield run
    i18n.set_lang(before)


def test_guide_opens_a_topic_in_the_clis_language(guide):
    assert "How do I undo what the agent did?" in guide("undo")
    assert "Como desfaço o que o agente fez?" in guide("undo", lang="pt")


def test_guide_offers_every_topic_and_leaving_the_menu_prints_nothing(guide, monkeypatch):
    offered = []

    async def pick(_title, options, current=None):
        offered.extend(option[0] for option in options)
        return None

    monkeypatch.setattr("opalabotcli.terminal.achoose", pick)
    assert guide() == ""
    assert offered == [t["id"] for t in load_topics("en")]


def test_guide_refuses_an_unknown_topic_and_names_the_known(guide):
    out = guide("undoo")
    assert "undoo" in out and "editors" in out


# ---------------------------------------------------------------------------
# 4. What the guide says exists
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_every_command_the_guide_names_exists(lang):
    """The guide once told people to run `/compile`, which had left the program."""
    import yaml

    from opalabotcli.cli_commands import _registry

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "assetstore_sources", "skills", "manifest.yaml"), encoding="utf-8") as f:
        skills = set(yaml.safe_load(f)["skills"])
    text = load_guide(lang)
    named = set(re.findall(r"(?:`|^|`/help )(/[a-z][a-z_-]*)", text, flags=re.MULTILINE))
    assert len(named) > 40
    # `/workspace` is a folder in the sandbox.
    unknown = {name for name in named - {"/workspace"}
               if name not in _registry and _registry.alias(name) is None and name[1:] not in skills}
    assert not unknown


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_every_parameter_and_group_the_guide_names_exists(lang):
    from opalabotcli.config import _MODEL_PARAMS_SCHEMA
    from opalabotcli.prompt_profiles import FEATURE_IDS

    text = load_guide(lang)
    listed = get_topic("project-settings", lang)["answer"].split("\n- ")[1:]
    parameters = {name for item in listed for name in re.findall(r"`([a-z_]+)", item.split("—")[0])}
    parameters |= set(re.findall(r"/set-model-param ([a-z_]+)", text))
    assert "auto_compact_threshold" in parameters and parameters <= set(_MODEL_PARAMS_SCHEMA)
    table = re.findall(r"^\| `([a-z_]+)` \|", get_topic("tools-features", lang)["answer"], flags=re.MULTILINE)
    assert table == list(FEATURE_IDS)


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_every_topic_the_guide_points_to_exists(lang):
    questions = {t["question"] for t in load_topics(lang)}
    text = " ".join(load_guide(lang).split())
    pointed = set(re.findall(r"(?<!\*)\*([A-Z][^*\"]+\?)\*(?!\*)", text))
    assert len(pointed) >= 10 and pointed <= questions


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_the_json_examples_are_valid_and_the_hook_is_accepted(lang, tmp_path, monkeypatch):
    from opalabotcli import hooks

    monkeypatch.setenv("OPALABOTCLI_HOME", str(tmp_path))
    examples = [json.loads(e) for e in re.findall(r"```json\n(.+?)```", load_guide(lang), flags=re.DOTALL)]
    [hook] = [e for e in examples if "hooks" in e]
    (tmp_path / "hooks.json").write_text(json.dumps(hook), encoding="utf-8")
    loaded = hooks.load_hooks()
    assert "Stop" in str(loaded)


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_the_guide_no_longer_describes_the_window(lang):
    text = load_guide(lang)
    for word in ("ActivityBar", "SyncTeX", "Tectonic", "Edit Models", "Editar Modelos", "LaTeX", "Asset Store",
                 "Project Settings", "Configurações do Projeto"):
        assert word not in text, word
