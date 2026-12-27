"""`opalabotcli setup local`: the quick start's local model for a front-end (contract §13)."""

import json
import os
import signal

import pytest

from opalabotcli import local_models, models_store, ollama_manager, quickstart, setup_cli

QWEN = "qwen3.5:2b"


@pytest.fixture
def ready(tmp_path, monkeypatch):
    """An empty catalog and an Ollama that works; returns the pulled names."""
    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models.json")
    models_store._invalidate_models_cache()
    pulls = []

    def pull(name, on_progress=None):
        pulls.append(name)
        print("a library talking")
        for done in range(0, 1001):
            on_progress("pulling abc", done, 1000)
        on_progress("success", None, None)

    set_ollama(monkeypatch, installed=True)
    monkeypatch.setattr(ollama_manager, "ensure_ollama_running", lambda: True)
    monkeypatch.setattr(ollama_manager, "list_local_model_names", lambda: set())
    monkeypatch.setattr(ollama_manager, "pull_model", pull)
    monkeypatch.setattr(local_models, "free_disk_gb", lambda: 500.0)
    monkeypatch.setattr(local_models, "total_memory_gb", lambda: 6.0)
    yield pulls
    models_store._invalidate_models_cache()


def set_ollama(monkeypatch, installed):
    monkeypatch.setattr(ollama_manager, "check_ollama_status", lambda: {
        "installed": installed, "running": installed, "version": "0.40.25" if installed else None,
        "is_supported": installed})


def run(capsys, *argv):
    code = setup_cli.main(["local", *argv, "--json"])
    return code, [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def test_the_list_describes_every_model_and_the_machine(ready, capsys, monkeypatch):
    assert setup_cli.main(["local", "--list", "--json"]) == 0
    info = json.loads(capsys.readouterr().out)
    assert [m["id"] for m in info["models"]] == [m.name for m in local_models.load_local_models()]
    fits = {m["id"]: m["fits_memory"] for m in info["models"]}
    assert fits[QWEN] and not fits["gemma4:e2b"]
    assert info["ollama"]["installed"] and info["models"][0]["downloaded"] is False
    assert ready == [] and quickstart.catalog_is_empty()
    monkeypatch.setattr(ollama_manager, "list_local_model_names", lambda: None)
    assert setup_cli.describe()["models"][0]["downloaded"] is None
    assert setup_cli.main(["local", "--list"]) == 0
    assert "too large for this machine (6.0 GB)" in capsys.readouterr().out


def test_a_model_is_downloaded_registered_and_made_the_first_default(ready, capsys):
    code, events = run(capsys, "--model", QWEN)
    assert code == 0 and ready == [QWEN]
    assert [e["step"] for e in events if e["event"] == "step"] == ["start_ollama", "download"]
    progress = [e for e in events if e["event"] == "progress"]
    assert len(progress) == 102 and progress[50]["percent"] == 50  # not one per chunk
    assert events[-1]["event"] == "done" and events[-1]["default"] is True
    entry = models_store.get_model(events[-1]["model"])
    assert entry["name"] == QWEN and entry["force_vision"]


def test_an_existing_default_is_replaced_only_when_asked(ready, capsys):
    run(capsys, "--model", QWEN)
    first = models_store.get_default_model_id()
    _code, events = run(capsys, "--model", "gemma4:e2b")
    assert events[-1]["default"] is False and models_store.get_default_model_id() == first
    _code, events = run(capsys, "--model", "gemma4:e2b", "--default")
    assert events[-1]["default"] is True and models_store.get_default_model_id() == events[-1]["model"]


def test_what_needs_consent_is_refused_with_a_code(ready, capsys, monkeypatch):
    def refused(*argv):
        code, events = run(capsys, *argv)
        assert code == 1 and events[-1]["event"] == "error"
        return events[-1]["code"]

    assert refused("--model", "mistral") == "unknown_model"
    monkeypatch.setattr(local_models, "free_disk_gb", lambda: 1.0)
    assert refused("--model", QWEN) == "low_disk"
    set_ollama(monkeypatch, installed=False)
    monkeypatch.setattr(ollama_manager, "latest_linux_release", lambda: pytest.fail("not asked for"))
    assert refused("--model", QWEN) == "ollama_missing"
    assert ready == [] and quickstart.catalog_is_empty()
    set_ollama(monkeypatch, installed=True)
    assert run(capsys, "--model", QWEN, "--ignore-disk")[0] == 0


@pytest.mark.parametrize("own", [True, False])
def test_ollama_is_installed_when_consented(ready, capsys, monkeypatch, own):
    set_ollama(monkeypatch, installed=False)
    monkeypatch.setattr(ollama_manager, "installs_ollama_itself", lambda: own)
    monkeypatch.setattr(ollama_manager, "latest_linux_release", lambda: {"name": "ollama.tar.zst"})

    def unpack(release, on_progress):
        on_progress(5, 10)
        set_ollama(monkeypatch, installed=True)

    def installer(command, **_kwargs):
        set_ollama(monkeypatch, installed=True)
        return 0

    monkeypatch.setattr(ollama_manager, "install_ollama_for_user", unpack)
    monkeypatch.setattr(setup_cli.subprocess, "call", installer)
    code, events = run(capsys, "--model", QWEN, "--install-ollama")
    assert code == 0 and events[0]["step"] == "install_ollama" and events[-1]["event"] == "done"
    assert any(e["event"] == "progress" and e["step"] == "install_ollama" for e in events) is own


@pytest.mark.skipif(os.name != "posix", reason="Windows ends the process without a signal")
def test_ending_the_process_unwinds_and_registers_nothing(ready, capsys, monkeypatch):
    unwound = []

    def pull(name, on_progress=None):
        try:
            os.kill(os.getpid(), signal.SIGTERM)
            signal.pause()
        finally:
            unwound.append(name)

    monkeypatch.setattr(ollama_manager, "pull_model", pull)
    before = signal.getsignal(signal.SIGTERM)
    code, events = run(capsys, "--model", QWEN)
    assert code == 130 and events[-1]["code"] == "cancelled" and unwound == [QWEN]
    assert quickstart.catalog_is_empty() and signal.getsignal(signal.SIGTERM) == before


def test_usage_errors(capsys):
    for argv in ([], ["local"], ["local", "--list", "--default"], ["local", "--list", "--model", QWEN]):
        with pytest.raises(SystemExit) as stop:
            setup_cli.main(argv)
        assert stop.value.code == 2


def test_the_status_names_the_default_model_and_what_it_may_use(ready, capsys):
    from opalabotcli import CONTRACT_VERSION

    assert setup_cli.main(["status", "--json"]) == 0
    empty = json.loads(capsys.readouterr().out)
    assert empty["models"] == 0 and empty["default_model"] is None and empty["contract"] == CONTRACT_VERSION
    run(capsys, "--model", QWEN)
    assert setup_cli.main(["status", "--json"]) == 0
    model = json.loads(capsys.readouterr().out)["default_model"]
    assert "write" not in model["features"] and model["context_window"] >= model["context_needed"]


def test_features_are_added_and_the_others_kept(ready, capsys):
    _code, events = run(capsys, "--model", QWEN)
    model_id = events[-1]["model"]
    before = models_store.get_model(model_id)
    assert setup_cli.main(["features", "--model", model_id, "--add", "read, write", "--json"]) == 0
    model = json.loads(capsys.readouterr().out)["model"]
    after = models_store.get_model(model_id)
    assert set(after["prompt_features"]) == {*before["prompt_features"], "read", "write"} == set(model["features"])
    assert after["is_default"] and after["num_ctx"] == before["num_ctx"]


@pytest.mark.parametrize("model, add, code", [("nope", "read", "unknown_model"), ("nope", "raed", "unknown_feature")])
def test_a_feature_that_cannot_be_added_changes_nothing(ready, capsys, model, add, code):
    assert setup_cli.main(["features", "--model", model, "--add", add, "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["error"]["code"] == code
