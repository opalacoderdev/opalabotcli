"""Quick start: a fresh install gets a working default model in one choice (PROJECT_DESIGN 2.20.3).

The menu offers local Ollama (installed when missing, the small model pulled
with progress), OpenRouter (the existing OAuth sign-in) and OpenCode Go (a key
read without echo). Every ready option ends with a catalog entry made the global
default; a failed one registers nothing and returns to the menu.
"""

import asyncio
import io
import json

import pytest

import opalabotcli.terminal as T
from opalabotcli import cli_catalog, cli_quickstart, local_models, models_store, ollama_manager, quickstart
from opalabotcli.cli_commands import COMMAND_GROUPS, _registry

LFM = "lfm2.5-thinking:latest"
LOCAL_ID = f"ollama/{LFM}"
OPENCODE_ID = "openai/claude-haiku-5-5"


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models.json")
    models_store._invalidate_models_cache()
    yield
    models_store._invalidate_models_cache()


@pytest.fixture
def menu(monkeypatch):
    """Answer `T.choose` with option indexes, in order; record each prompt's options."""
    answers: list[int] = []
    shown: list[list[str]] = []

    def fake_choose(prompt, options, default=None):
        shown.append(list(options))
        return options[answers.pop(0)]

    monkeypatch.setattr(T, "choose", fake_choose)
    return answers, shown


LOCAL, OPENROUTER, OPENCODE, MANUAL, SKIP = range(5)
# The second menu, after LOCAL.
PICK_LFM, PICK_GRANITE, PICK_QWEN, PICK_GEMMA, PICK_NONE = range(5)


def ollama_ready(monkeypatch, *, installed=True, pulls=None):
    monkeypatch.setattr(
        ollama_manager, "check_ollama_status",
        lambda: {"installed": installed, "running": installed, "version": "0.40.21", "is_supported": True},
    )
    monkeypatch.setattr(ollama_manager, "ensure_ollama_running", lambda: True)
    monkeypatch.setattr(ollama_manager, "list_local_model_names", lambda: set())
    monkeypatch.setattr(local_models, "free_disk_gb", lambda: 500.0)

    def fake_pull(name, on_progress=None):
        if pulls is not None:
            pulls.append(name)
        if on_progress:
            on_progress("pulling 1234567890abcdef", 50, 100)
            on_progress("success", None, None)

    monkeypatch.setattr(ollama_manager, "pull_model", fake_pull)


# ── provisioning ─────────────────────────────────────────────────────────────


def test_catalog_is_empty_only_without_connections_and_models(catalog):
    assert quickstart.catalog_is_empty()
    models_store.add_or_update_connection({"id": "x", "label": "X", "provider": "openai", "api_key": "", "api_base": ""})
    assert not quickstart.catalog_is_empty()


def test_local_model_is_registered_for_a_small_host(catalog):
    model = quickstart.register_local_ollama_model(LFM)
    assert model["id"] == LOCAL_ID
    assert model["connection_id"] == "ollama-local"
    assert model["provider"] == "ollama"
    assert model["supports_thinking"] is True
    # The concise profile with the default features plus the catalog tools
    # (the first model registers the next ones); that selection's minimum
    # window is 8192.
    assert model["prompt_profile"] == "concise"
    assert model["prompt_features"] == ["web", "commands", "catalog", "ask"]
    assert model["num_ctx"] == 32768
    assert model["is_default"] is True


def test_local_model_keeps_the_users_ollama_connection_and_is_not_duplicated(catalog):
    models_store.add_or_update_connection({
        "id": "ollama-local", "label": "Mine", "provider": "ollama_chat",
        "api_key": "", "api_base": "http://localhost:11434",
    })
    first = quickstart.register_local_ollama_model(LFM)
    second = quickstart.register_local_ollama_model(LFM)
    assert first["id"] == second["id"]
    assert len(models_store.load_models()) == 1
    assert models_store.get_connection("ollama-local")["label"] == "Mine"


def test_opencode_go_registers_haiku_with_the_gateway_window(catalog):
    model = quickstart.register_opencode_go("sk-go-123")
    assert model["id"] == OPENCODE_ID
    assert model["name"] == "claude-haiku-5-5"
    assert model["num_ctx"] == 1_000_000
    assert model["supports_thinking"] is True
    connection = models_store.get_connection(model["connection_id"])
    assert connection["label"] == "OpenCode Go"
    assert connection["provider"] == "openai"
    assert connection["api_base"] == "https://opencode.ai/zen/go/v1"
    assert connection["api_key"] == "sk-go-123"


def test_opencode_go_reuses_an_existing_gateway_connection_and_only_rekeys_it(catalog):
    models_store.add_or_update_connection({
        "id": "opencodego", "label": "OpenCodeGo", "provider": "openai",
        "api_key": "old", "api_base": "https://opencode.ai/zen/go/v1",
    })
    model = quickstart.register_opencode_go("new")
    assert model["connection_id"] == "opencodego"
    connection = models_store.get_connection("opencodego")
    assert connection["api_key"] == "new"
    assert connection["label"] == "OpenCodeGo"
    assert len(models_store.load_connections()) == 1


def test_opencode_go_refuses_an_empty_key(catalog):
    with pytest.raises(ValueError):
        quickstart.register_opencode_go("  ")
    assert quickstart.catalog_is_empty()


# ── the terminal menu ────────────────────────────────────────────────────────


def test_local_option_pulls_the_model_and_makes_it_the_default(catalog, menu, monkeypatch):
    answers, _shown = menu
    answers.extend([LOCAL, PICK_LFM])
    pulls: list[str] = []
    ollama_ready(monkeypatch, pulls=pulls)

    model = asyncio.run(cli_quickstart.run_quickstart())

    assert pulls == ["lfm2.5-thinking:latest"]
    assert model["id"] == LOCAL_ID
    assert models_store.get_default_model_id() == LOCAL_ID


def test_a_failed_pull_registers_nothing_and_returns_to_the_menu(catalog, menu, monkeypatch):
    answers, shown = menu
    answers.extend([LOCAL, PICK_LFM, SKIP])
    ollama_ready(monkeypatch)

    def failing_pull(name, on_progress=None):
        raise ollama_manager.OllamaPullError("pull model manifest: file does not exist")

    monkeypatch.setattr(ollama_manager, "pull_model", failing_pull)

    assert asyncio.run(cli_quickstart.run_quickstart()) is None
    assert len(shown) == 3  # the menu, the models, the menu again
    assert quickstart.catalog_is_empty()


@pytest.mark.parametrize("pick, name, thinking, images", [
    (PICK_GRANITE, "hf.co/ibm-granite/granite-4.0-1b-GGUF:Q4_K_M", False, False),
    (PICK_QWEN, "qwen3.5:2b", True, True),
    (PICK_GEMMA, "gemma4:e2b", True, True),
])
def test_the_picked_local_model_is_pulled_and_registered_with_what_it_accepts(
    catalog, menu, monkeypatch, pick, name, thinking, images,
):
    from opalabotcli.config import model_supports_vision

    answers, _shown = menu
    answers.extend([LOCAL, pick])
    pulls: list[str] = []
    ollama_ready(monkeypatch, pulls=pulls)

    model = asyncio.run(cli_quickstart.run_quickstart())

    assert pulls == [name] and model["name"] == name
    assert bool(model.get("supports_thinking")) is thinking
    assert model_supports_vision(model["id"], model) is images
    assert models_store.get_default_model_id() == model["id"]


def test_no_local_model_installs_nothing_and_returns_to_the_menu(catalog, menu, monkeypatch):
    answers, _shown = menu
    answers.extend([LOCAL, PICK_NONE, SKIP])
    ollama_ready(monkeypatch, installed=False)
    monkeypatch.setattr(cli_quickstart, "_install_ollama", lambda: pytest.fail("nothing was picked"))
    assert asyncio.run(cli_quickstart.run_quickstart()) is None
    assert quickstart.catalog_is_empty()


def test_the_list_marks_what_does_not_fit_is_restricted_or_already_there(catalog, menu, monkeypatch):
    answers, shown = menu
    answers.append(PICK_NONE)
    ollama_ready(monkeypatch)
    monkeypatch.setattr(ollama_manager, "list_local_model_names", lambda: {"qwen3.5:2b"})
    monkeypatch.setattr(local_models, "total_memory_gb", lambda: 6.0)
    assert cli_quickstart.choose_local_model() is None
    lfm, granite, qwen, gemma, _none = shown[0]
    assert "US$ 10" in lfm and "US$ 10" not in granite + qwen + gemma
    assert "6.0 GB" in gemma and "6.0 GB" not in lfm + granite + qwen
    assert cli_quickstart._("cli_quickstart_local_downloaded") in qwen


def test_a_full_disk_is_asked_about_before_the_download(catalog, menu, monkeypatch):
    answers, _shown = menu
    answers.extend([LOCAL, PICK_GEMMA, SKIP])
    pulls: list[str] = []
    ollama_ready(monkeypatch, pulls=pulls)
    monkeypatch.setattr(local_models, "free_disk_gb", lambda: 1.0)
    monkeypatch.setattr(T, "confirm", lambda prompt, default=True: default)
    assert asyncio.run(cli_quickstart.run_quickstart()) is None
    assert pulls == [] and quickstart.catalog_is_empty()


def test_this_machines_memory_and_disk_are_read():
    assert local_models.total_memory_gb() > 0
    assert local_models.free_disk_gb() > 0


def test_installing_ollama_asks_first_and_runs_the_official_installer(catalog, menu, monkeypatch):
    """Windows and macOS: Ollama's own installer."""
    monkeypatch.setattr(ollama_manager, "installs_ollama_itself", lambda: False)
    answers, _shown = menu
    answers.extend([LOCAL, PICK_LFM, SKIP])
    ollama_ready(monkeypatch, installed=False)
    calls = []
    monkeypatch.setattr(cli_quickstart.subprocess, "call", lambda cmd: calls.append(cmd) or 0)

    # Declined: nothing runs, nothing is registered.
    monkeypatch.setattr(T, "confirm", lambda prompt, default=True: False)
    assert asyncio.run(cli_quickstart.run_quickstart()) is None
    assert calls == []
    assert quickstart.catalog_is_empty()

    # Accepted: the installer runs, then the model is pulled and registered.
    answers.extend([LOCAL, PICK_LFM])
    monkeypatch.setattr(T, "confirm", lambda prompt, default=True: True)
    statuses = iter([
        {"installed": False, "running": False, "version": None, "is_supported": False},
        {"installed": True, "running": True, "version": "0.40.21", "is_supported": True},
    ])
    monkeypatch.setattr(ollama_manager, "check_ollama_status", lambda: next(statuses))
    model = asyncio.run(cli_quickstart.run_quickstart())
    assert calls == [ollama_manager.ollama_install_command()]
    assert model["id"] == LOCAL_ID


def test_a_failed_installer_registers_nothing(catalog, menu, monkeypatch):
    monkeypatch.setattr(ollama_manager, "installs_ollama_itself", lambda: False)
    answers, _shown = menu
    answers.extend([LOCAL, PICK_LFM, SKIP])
    ollama_ready(monkeypatch, installed=False)
    monkeypatch.setattr(T, "confirm", lambda prompt, default=True: True)
    monkeypatch.setattr(cli_quickstart.subprocess, "call", lambda cmd: 1)
    assert asyncio.run(cli_quickstart.run_quickstart()) is None
    assert quickstart.catalog_is_empty()


def test_opencode_option_reads_the_key_and_takes_over_the_default(catalog, menu, monkeypatch):
    answers, _shown = menu
    answers.append(OPENCODE)
    quickstart.register_local_ollama_model(LFM)  # an existing default
    prompts = []

    def fake_prompt_line(label, default="", *, secret=False):
        prompts.append(secret)
        return "sk-go-xyz"

    monkeypatch.setattr(cli_catalog, "_prompt_line", fake_prompt_line)
    model = asyncio.run(cli_quickstart.run_quickstart())
    assert prompts == [True]  # read without echo
    assert model["id"] == OPENCODE_ID
    assert models_store.get_default_model_id() == OPENCODE_ID


def test_opencode_option_with_an_empty_key_returns_to_the_menu(catalog, menu, monkeypatch):
    answers, shown = menu
    answers.extend([OPENCODE, SKIP])
    monkeypatch.setattr(cli_catalog, "_prompt_line", lambda label, default="", *, secret=False: "")
    assert asyncio.run(cli_quickstart.run_quickstart()) is None
    assert len(shown) == 2
    assert quickstart.catalog_is_empty()


def test_openrouter_option_uses_the_model_the_sign_in_provisioned(catalog, menu, monkeypatch):
    answers, _shown = menu
    answers.append(OPENROUTER)

    async def fake_sign_in(**_kwargs):
        models_store.add_or_update_connection({
            "id": "openrouter", "label": "OpenRouter", "provider": "openrouter",
            "api_key": "sk-or", "api_base": models_store.OPENROUTER_API_BASE,
        })
        return {"default_model": models_store.ensure_default_openrouter_free_model("openrouter")}

    monkeypatch.setattr(cli_catalog, "openrouter_sign_in", fake_sign_in)
    model = asyncio.run(cli_quickstart.run_quickstart())
    assert model["id"] == "openrouter/openrouter/free"
    assert models_store.get_default_model_id() == "openrouter/openrouter/free"
    # The sign-in creates it with the defaults; the quick start adds the catalog tools.
    assert "catalog" in models_store.get_model(model["id"])["prompt_features"]


def test_openrouter_without_a_model_sets_nothing(catalog, menu, monkeypatch):
    answers, _shown = menu
    answers.extend([OPENROUTER, SKIP])

    async def fake_sign_in(**_kwargs):
        return {"default_model": None}

    monkeypatch.setattr(cli_catalog, "openrouter_sign_in", fake_sign_in)
    assert asyncio.run(cli_quickstart.run_quickstart()) is None
    assert models_store.get_default_model_id() == ""


def test_manual_and_skip_leave_the_catalog_alone(catalog, menu):
    answers, _shown = menu
    answers.extend([MANUAL, SKIP])
    assert asyncio.run(cli_quickstart.run_quickstart()) is None
    assert asyncio.run(cli_quickstart.run_quickstart()) is None
    assert quickstart.catalog_is_empty()


def test_startup_offer_only_for_an_empty_catalog_at_a_terminal(catalog, menu, monkeypatch):
    answers, shown = menu
    answers.append(SKIP)

    monkeypatch.setattr(cli_quickstart.sys, "stdin", io.StringIO(""))  # not a TTY
    assert asyncio.run(cli_quickstart.offer_at_startup()) is None
    assert shown == []

    class Tty(io.StringIO):
        def isatty(self):
            return True

    monkeypatch.setattr(cli_quickstart.sys, "stdin", Tty(""))
    asyncio.run(cli_quickstart.offer_at_startup())
    assert len(shown) == 1

    quickstart.register_local_ollama_model(LFM)
    asyncio.run(cli_quickstart.offer_at_startup())
    assert len(shown) == 1  # not offered again once something is registered


def test_quickstart_command_is_terminal_only_and_listed_with_the_model_commands():
    assert "/quickstart" in _registry
    assert _registry.is_cli_only("/quickstart")
    assert "/quickstart" in COMMAND_GROUPS["help_group_models"]


# ── Ollama helpers ───────────────────────────────────────────────────────────


class _FakeResponse:
    def __init__(self, events):
        self._lines = [json.dumps(e).encode() + b"\n" for e in events]

    def __iter__(self):
        return iter(self._lines)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_pull_model_reports_progress_until_success(monkeypatch):
    events = [
        {"status": "pulling manifest"},
        {"status": "pulling abc", "total": 100, "completed": 40},
        {"status": "pulling abc", "total": 100, "completed": 100},
        {"status": "success"},
    ]
    sent = {}

    def fake_urlopen(req, timeout=None):
        sent["body"] = json.loads(req.data)
        sent["url"] = req.full_url
        return _FakeResponse(events)

    monkeypatch.setattr(ollama_manager.urllib.request, "urlopen", fake_urlopen)
    seen = []
    ollama_manager.pull_model("lfm2.5-thinking:latest", lambda s, c, t: seen.append((s, c, t)))
    assert sent["url"].endswith("/api/pull")
    assert sent["body"] == {"model": "lfm2.5-thinking:latest", "stream": True}
    assert seen[1] == ("pulling abc", 40, 100)
    assert seen[-1][0] == "success"


@pytest.mark.parametrize("events", [
    [{"status": "pulling manifest"}, {"error": "file does not exist"}],
    [{"status": "pulling manifest"}],
])
def test_pull_model_fails_on_an_error_or_without_success(monkeypatch, events):
    monkeypatch.setattr(ollama_manager.urllib.request, "urlopen", lambda req, timeout=None: _FakeResponse(events))
    with pytest.raises(ollama_manager.OllamaPullError):
        ollama_manager.pull_model("x")


def test_find_ollama_executable_sees_a_fresh_windows_install_off_path(monkeypatch, tmp_path):
    exe = tmp_path / "Programs" / "Ollama" / "ollama.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setattr(ollama_manager.shutil, "which", lambda name: None)
    monkeypatch.setattr(ollama_manager.platform, "system", lambda: "Windows")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert ollama_manager.find_ollama_executable() == str(exe)


def test_install_command_is_the_official_script_per_platform(monkeypatch):
    monkeypatch.setattr(ollama_manager.platform, "system", lambda: "Windows")
    assert ollama_manager.ollama_install_command()[-1] == "irm https://ollama.com/install.ps1 | iex"
    monkeypatch.setattr(ollama_manager.platform, "system", lambda: "Linux")
    assert ollama_manager.ollama_install_command() == ["sh", "-c", "curl -fsSL https://ollama.com/install.sh | sh"]


def test_ensure_running_starts_the_server_only_when_it_does_not_answer(monkeypatch):
    started = []
    monkeypatch.setattr(ollama_manager, "find_ollama_executable", lambda: "/usr/bin/ollama")
    monkeypatch.setattr(ollama_manager.subprocess, "Popen", lambda argv, **kw: started.append(argv))

    monkeypatch.setattr(ollama_manager, "ollama_server_version", lambda timeout=1.0: "0.40.21")
    assert ollama_manager.ensure_ollama_running() is True
    assert started == []

    answers = iter([None, None, "0.40.21"])
    monkeypatch.setattr(ollama_manager, "ollama_server_version", lambda timeout=1.0: next(answers))
    assert ollama_manager.ensure_ollama_running(timeout=5, poll_interval=0) is True
    assert started == [["/usr/bin/ollama", "serve"]]


def test_ensure_running_without_ollama_reports_false(monkeypatch):
    monkeypatch.setattr(ollama_manager, "ollama_server_version", lambda timeout=1.0: None)
    monkeypatch.setattr(ollama_manager, "find_ollama_executable", lambda: None)
    assert ollama_manager.ensure_ollama_running() is False


def test_the_first_model_can_register_providers_and_models(catalog):
    """The quick start's models hold the catalog tools besides the defaults."""
    from opalabotcli.prompt_profiles import DEFAULT_FEATURES

    assert set(quickstart.QUICKSTART_FEATURES) == {*DEFAULT_FEATURES, "catalog"}
    local = quickstart.register_local_ollama_model(LFM)
    opencode = quickstart.register_opencode_go("sk-go")
    for model in (local, opencode):
        assert list(models_store.get_model(model["id"])["prompt_features"]) == list(quickstart.QUICKSTART_FEATURES)


def test_granting_the_catalog_feature_keeps_the_others(catalog):
    connection_id = models_store.ensure_local_ollama_connection()
    models_store.add_or_update_model({"id": "ollama/x", "connection_id": connection_id, "provider": "ollama",
                                      "name": "x", "prompt_features": ["web", "read"]})
    assert quickstart.grant_catalog_feature("ollama/x")["prompt_features"] == ["web", "read", "catalog"]
    # Granting twice changes nothing.
    assert quickstart.grant_catalog_feature("ollama/x")["prompt_features"] == ["web", "read", "catalog"]
    with pytest.raises(ValueError):
        quickstart.grant_catalog_feature("ollama/missing")
