"""User memory shared across projects and the user's own AGENTS.md (PROJECT_DESIGN 2.36).

The rules tested here: a project takes part only when opted in (off by
default), the memory reaches the prompt only of projects that read it, the
agent's tools exist only where the project writes to it and ask the user on
every call, the size is capped with a refusal rather than truncation, and an
edited question takes back what its discarded turns recorded.
"""
import asyncio

import pytest

from opalabotcli import memgpt_runtime as runtime
from opalabotcli import user_memory
from opalabotcli.project import ProjectData, ProjectStore
from opalabotcli.user_memory import (
    USER_MEMORY_ENTRY_MAX_CHARS,
    USER_MEMORY_MAX_CHARS,
    UserMemoryError,
    UserMemoryStore,
)


@pytest.fixture
def store(tmp_path):
    return ProjectStore(db_path=str(tmp_path / "s.db"))


@pytest.fixture
def memory(store):
    return UserMemoryStore(store.db_path)


def _create(store, tmp_path, name="p"):
    path = tmp_path / name
    path.mkdir(exist_ok=True)
    store.create(name=name, mode="auto", model="", project_name=name, project_path=str(path))
    store.create_chat(name, "c1", "Chat 1")
    return store.load(name, chat_id="c1")


# --- store --------------------------------------------------------------------

def test_entries_are_added_listed_edited_and_removed(memory):
    first = memory.add("Prefers answers in Portuguese.", source_project="p", source_chat_id="c1")
    second = memory.add("Writes papers  in\nLaTeX.", author="user")

    assert [e["content"] for e in memory.list()] == [
        "Prefers answers in Portuguese.", "Writes papers in LaTeX.",
    ]
    assert first["author"] == "agent" and first["source_project"] == "p"
    assert second["author"] == "user"

    edited = memory.update(first["id"], "Prefers answers in English.")
    # The user's edit makes the entry the user's own.
    assert edited["author"] == "user"

    memory.remove(second["id"])
    assert [e["id"] for e in memory.list()] == [first["id"]]
    with pytest.raises(UserMemoryError, match="no user memory entry"):
        memory.remove(second["id"])


@pytest.mark.parametrize("content", ["", "   ", "x" * (USER_MEMORY_ENTRY_MAX_CHARS + 1)])
def test_an_empty_or_oversized_entry_is_refused(memory, content):
    with pytest.raises(UserMemoryError):
        memory.add(content)
    assert memory.list() == []


def test_a_full_memory_refuses_instead_of_truncating(memory):
    fact = "f" * 400
    while True:
        try:
            memory.add(fact)
        except UserMemoryError as exc:
            assert "full" in str(exc) and "forget_user_memory" in str(exc)
            break
    kept = memory.list()
    assert len(user_memory.render_entries(kept)) <= USER_MEMORY_MAX_CHARS
    # The entry being edited is not counted twice: rewriting it at the same size
    # fits a memory that has no room for one more entry like it.
    memory.update(kept[0]["id"], "e" * len(fact))
    with pytest.raises(UserMemoryError, match="full"):
        memory.add(fact)
    # Removing an entry makes room again.
    memory.remove(kept[1]["id"])
    memory.add(fact)


# --- project setting ------------------------------------------------------------

def test_projects_are_off_by_default_and_the_mode_round_trips(store, tmp_path):
    project = _create(store, tmp_path)
    assert project.user_memory_mode == "off"

    project.user_memory_mode = "write"
    store.save(project)
    assert store.load("p").user_memory_mode == "write"
    assert {p["name"]: p["user_memory_mode"] for p in store.list_projects()} == {"p": "write"}


def test_an_unknown_stored_mode_reads_as_off_and_a_request_is_refused(store, tmp_path):
    from opalabotcli.project import _conn

    _create(store, tmp_path)
    with _conn(store.db_path) as conn:
        conn.execute("UPDATE projects SET user_memory_mode = 'sometimes' WHERE name = 'p'")
    assert store.load("p").user_memory_mode == "off"
    with pytest.raises(UserMemoryError):
        user_memory.require_mode("sometimes")


def test_renaming_a_project_keeps_the_provenance(store, memory, tmp_path):
    _create(store, tmp_path)
    memory.add("Fact.", source_project="p", source_chat_id="c1")
    assert store.rename("p", "q")
    assert memory.list()[0]["source_project"] == "q"


def test_entries_outlive_the_project_they_were_learned_in(store, memory, tmp_path):
    _create(store, tmp_path)
    memory.add("Fact.", source_project="p", source_chat_id="c1")
    store.delete("p")
    assert [e["content"] for e in memory.list()] == ["Fact."]


# --- editing a question takes back what its turns recorded -------------------

def test_an_edit_removes_entries_its_discarded_turns_recorded(store, memory, tmp_path):
    project = _create(store, tmp_path)
    store.append_message(project, "user", "first question")
    kept = memory.add("Learned in the kept turn.", source_project="p", source_chat_id="c1")
    store.append_message(project, "assistant", "first answer")

    edited_id = store.append_message(project, "user", "second question")
    memory.add("Learned in the discarded turn.", source_project="p", source_chat_id="c1")
    endorsed = memory.add("Also discarded, then edited.", source_project="p", source_chat_id="c1")
    memory.update(endorsed["id"], "Edited by the user.")
    memory.add("Another chat.", source_project="p", source_chat_id="c2")
    memory.add("Another project.", source_project="other", source_chat_id="c1")
    store.append_message(project, "assistant", "second answer")

    store.supersede_chat_history_from_message("p", "c1", message_id=edited_id)

    assert [e["content"] for e in memory.list()] == [
        kept["content"], "Edited by the user.", "Another chat.", "Another project.",
    ]


# --- prompt -----------------------------------------------------------------------

def _project(tmp_path, mode):
    project = ProjectData(name="t", project_name="t", project_path=str(tmp_path),
                          model="ollama_chat/small-model")
    project.user_memory_mode = mode
    return project


@pytest.mark.parametrize("profile", ["detailed", "concise"])
def test_only_projects_that_take_part_see_the_memory(store, memory, tmp_path, monkeypatch, profile):
    import opalabotcli.config as config

    monkeypatch.setattr(config, "model_prompt_profile", lambda _model: profile)
    entry = memory.add("Prefers concise answers.")

    assert "Prefers concise answers." not in runtime.chat_orchestrator_system_prompt(
        _project(tmp_path, "off"), store)
    for mode in ("read", "write"):
        prompt = runtime.chat_orchestrator_system_prompt(_project(tmp_path, mode), store)
        assert "### User Memory (shared across projects)" in prompt
        assert f"[#{entry['id']}] Prefers concise answers." in prompt


@pytest.mark.parametrize("profile", ["detailed", "concise"])
def test_the_memory_is_shown_only_with_the_memory_feature(store, memory, tmp_path, monkeypatch, profile):
    import opalabotcli.config as config

    monkeypatch.setattr(config, "model_prompt_profile", lambda _model: profile)
    memory.add("Prefers concise answers.")
    for features, shown in ((["web"], False), (["memory"], True)):
        monkeypatch.setattr(config, "model_prompt_features", lambda _model, f=features: f)
        prompt = runtime.chat_orchestrator_system_prompt(_project(tmp_path, "read"), store)
        assert ("Prefers concise answers." in prompt) is shown, features


def test_an_empty_memory_adds_nothing(store, tmp_path):
    prompt = runtime.chat_orchestrator_system_prompt(_project(tmp_path, "read"), store)
    assert "User Memory" not in prompt


# --- user instructions file ---------------------------------------------------------

def test_the_user_instructions_reach_every_prompt_before_the_projects(tmp_path):
    user_memory.write_user_instructions("Always cite sources.\n")
    (tmp_path / "AGENTS.md").write_text("Run `make check`.\n", encoding="utf-8")

    blocks = runtime.agent_instructions_blocks(str(tmp_path))
    assert blocks.index("Always cite sources.") < blocks.index("Run `make check`.")
    # Read whatever the project's memory setting: the user wrote it for every project.
    prompt = runtime.chat_orchestrator_system_prompt(_project(tmp_path, "off"))
    assert "## User instructions" in prompt and "Always cite sources." in prompt


def test_clearing_the_user_instructions_removes_the_file(tmp_path):
    path = user_memory.write_user_instructions("Something.")
    assert path.is_file()
    user_memory.write_user_instructions("  \n")
    assert not path.exists()
    assert runtime.user_instructions_block() == ""


def test_long_user_instructions_are_cut_and_say_where_the_rest_is(monkeypatch):
    monkeypatch.setattr(user_memory, "USER_INSTRUCTIONS_MAX_CHARS", 20)
    user_memory.write_user_instructions("a" * 100)
    block = runtime.user_instructions_block()
    assert "a" * 21 not in block
    assert "Only the first 20 of 100 characters" in block and "read_file(" in block


def test_subagents_receive_the_user_instructions(tmp_path):
    user_memory.write_user_instructions("Always cite sources.")
    assert "Always cite sources." in runtime.agent_instructions_blocks(str(tmp_path))
    import inspect
    from opalabotcli import subagents, teams
    assert "agent_instructions_blocks(project_path)" in inspect.getsource(subagents)
    assert "agent_instructions_blocks(project_path)" in inspect.getsource(teams)


# --- agent tools ---------------------------------------------------------------------

@pytest.fixture
def env(store, tmp_path, monkeypatch):
    import opalabotcli.agent_stdin as agent_stdin
    import opalabotcli.tools as tools_module

    project = _create(store, tmp_path)
    project.user_memory_mode = "write"
    record = {"requests": [], "answers": [], "project": project, "store": store}

    async def fake_request_user_input(prompt, **kwargs):
        record["requests"].append(prompt)
        return record["answers"].pop(0) if record["answers"] else "yes"

    monkeypatch.setattr(agent_stdin, "request_user_input", fake_request_user_input)
    monkeypatch.setattr(agent_stdin, "unattended_turn", lambda: None)
    monkeypatch.setattr(tools_module, "_PROJECT_SESSION", project)
    monkeypatch.setattr(tools_module, "_PROJECT_STORE", store)
    tools_module._DENIED_TOOLS.clear()
    yield record
    tools_module._DENIED_TOOLS.clear()


def call(tool, **arguments):
    return str(asyncio.run(tool.run(tool.input_schema()(**arguments))).result)


def test_recording_asks_the_user_even_in_auto_mode_and_keeps_provenance(env, memory):
    from opalabotcli.tools import append_user_memory

    result = call(append_user_memory, content="Prefers tables over lists.")

    assert len(env["requests"]) == 1 and "Prefers tables over lists." in env["requests"][0]
    [entry] = memory.list()
    assert f"#{entry['id']}" in result
    assert (entry["author"], entry["source_project"], entry["source_chat_id"]) == ("agent", "p", "c1")


def test_a_refusal_records_nothing(env, memory):
    from opalabotcli.tools import append_user_memory

    env["answers"] = ["no"]
    assert "Execution blocked" in call(append_user_memory, content="Something.")
    assert memory.list() == []


def test_plan_mode_still_records_with_the_users_approval(env, memory):
    from opalabotcli.tools import append_user_memory

    env["project"].mode = "plan"
    call(append_user_memory, content="Plans before coding.")
    assert len(env["requests"]) == 1
    assert [e["content"] for e in memory.list()] == ["Plans before coding."]


@pytest.mark.parametrize("mode", ["off", "read"])
def test_a_project_that_does_not_write_is_refused_without_asking(env, memory, mode):
    from opalabotcli.tools import append_user_memory, forget_user_memory

    env["project"].user_memory_mode = mode
    for tool, args in ((append_user_memory, {"content": "x"}), (forget_user_memory, {"entry_id": 1})):
        with pytest.raises(ValueError, match="does not write to the user memory"):
            call(tool, **args)
    assert env["requests"] == []


def test_forgetting_asks_and_names_the_entry(env, memory):
    from opalabotcli.tools import forget_user_memory

    entry = memory.add("Stale fact.")
    with pytest.raises(ValueError, match="no user memory entry #999"):
        call(forget_user_memory, entry_id=999)
    assert env["requests"] == []

    call(forget_user_memory, entry_id=entry["id"])
    assert "Stale fact." in env["requests"][0]
    assert memory.list() == []


def test_read_core_memory_includes_the_user_memory_where_the_project_reads_it(env, memory):
    from opalabotcli.tools import read_core_memory

    memory.add("Prefers tables.")
    assert "Prefers tables." in call(read_core_memory)
    env["project"].user_memory_mode = "off"
    assert "Prefers tables." not in call(read_core_memory)


# --- REST API ----------------------------------------------------------------------


