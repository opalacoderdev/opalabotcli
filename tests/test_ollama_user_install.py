"""Linux: Ollama installed for the user from its official archive, by Python alone.

Ollama's install.sh unpacks a .tar.zst with the `zstd` program, which Ubuntu
does not install by default, and needs sudo. The quick start instead streams
the same archive through Python's zstd into tarfile, checks the release's
SHA-256, and unpacks it into the data folder (ollama_manager.install_ollama_for_user).
"""

import asyncio
import hashlib
import io
import json
import tarfile
import types

import pytest

import opalabotcli.terminal as T
from opalabotcli import agent_stdin, cli_quickstart, models_store, ollama_manager, quickstart

zstd = ollama_manager._zstd()


def _archive(entries):
    """A .tar.zst holding *entries*: {name: (bytes, mode)} or {name: ("->", target)} for a link."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as archive:
        for name, (data, mode) in entries.items():
            info = tarfile.TarInfo(name)
            if data == "->":
                info.type, info.linkname = tarfile.SYMTYPE, mode
                archive.addfile(info)
            else:
                info.size, info.mode = len(data), mode
                archive.addfile(info, io.BytesIO(data))
    return zstd.compress(raw.getvalue())


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _opener(files):
    def opener(url, timeout=60):
        if url not in files:
            raise OSError(f"unexpected URL {url}")
        return _Response(files[url])
    return opener


def _release(blob, sha256=None):
    return {"version": "0.40.25", "name": "ollama-linux-amd64.tar.zst", "url": "https://x/ollama.tar.zst",
            "size": len(blob), "sha256": sha256 or hashlib.sha256(blob).hexdigest()}


@pytest.fixture
def data_folder(tmp_path, monkeypatch):
    target = tmp_path / "home" / "ollama"
    monkeypatch.setattr(ollama_manager, "user_ollama_dir", lambda: str(target))
    return target


GOOD = {"bin/ollama": (b"#!/bin/sh\necho ollama\n", 0o755), "lib/ollama/libggml.so": (b"lib", 0o644),
        "lib/ollama/libggml.so.0": ("->", "libggml.so")}


def test_the_archive_is_unpacked_for_the_user_after_its_checksum_matches(data_folder):
    blob = _archive(GOOD)
    seen = []
    exe = ollama_manager.install_ollama_for_user(
        _release(blob), on_progress=lambda done, total: seen.append((done, total)),
        opener=_opener({"https://x/ollama.tar.zst": blob}))
    assert exe == str(data_folder / "bin" / "ollama")
    assert (data_folder / "bin" / "ollama").stat().st_mode & 0o111
    assert (data_folder / "lib" / "ollama" / "libggml.so.0").is_symlink()
    assert seen[-1] == (len(blob), len(blob))
    # No staging folder is left behind.
    assert sorted(p.name for p in data_folder.parent.iterdir()) == ["ollama"]


def test_a_checksum_mismatch_installs_nothing(data_folder):
    blob = _archive(GOOD)
    with pytest.raises(ollama_manager.OllamaInstallError, match="SHA-256"):
        ollama_manager.install_ollama_for_user(
            _release(blob, sha256="0" * 64), opener=_opener({"https://x/ollama.tar.zst": blob}))
    assert not data_folder.exists()
    assert list(data_folder.parent.iterdir()) == []


def test_an_entry_outside_the_folder_is_refused(data_folder):
    blob = _archive({"bin/ollama": (b"x", 0o755), "../../escape": (b"x", 0o644)})
    with pytest.raises(ollama_manager.OllamaInstallError):
        ollama_manager.install_ollama_for_user(_release(blob), opener=_opener({"https://x/ollama.tar.zst": blob}))
    assert not (data_folder.parent.parent / "escape").exists()
    assert not data_folder.exists()


def test_an_archive_without_the_executable_installs_nothing(data_folder):
    blob = _archive({"lib/ollama/libggml.so": (b"lib", 0o644)})
    with pytest.raises(ollama_manager.OllamaInstallError, match="bin/ollama"):
        ollama_manager.install_ollama_for_user(_release(blob), opener=_opener({"https://x/ollama.tar.zst": blob}))
    assert not data_folder.exists()


def test_a_new_install_replaces_the_previous_one(data_folder):
    (data_folder / "bin").mkdir(parents=True)
    (data_folder / "bin" / "ollama").write_bytes(b"old")
    (data_folder / "stale.txt").write_text("old")
    blob = _archive(GOOD)
    ollama_manager.install_ollama_for_user(_release(blob), opener=_opener({"https://x/ollama.tar.zst": blob}))
    assert (data_folder / "bin" / "ollama").read_bytes().startswith(b"#!/bin/sh")
    assert not (data_folder / "stale.txt").exists()
    assert sorted(p.name for p in data_folder.parent.iterdir()) == ["ollama"]


def test_too_little_disk_space_is_said_before_downloading(data_folder, monkeypatch):
    monkeypatch.setattr(ollama_manager.shutil, "disk_usage", lambda path: types.SimpleNamespace(free=10))
    with pytest.raises(ollama_manager.OllamaInstallError, match="GB free"):
        ollama_manager.install_ollama_for_user(
            {**_release(b"x"), "size": 1_000_000_000}, opener=_opener({}))


def _release_api(assets):
    return json.dumps({"tag_name": "v0.40.25", "assets": assets}).encode()


def test_the_release_checksum_comes_from_the_asset_digest():
    digest = "a" * 64
    api = _release_api([{"name": "ollama-linux-amd64.tar.zst", "size": 5, "digest": f"sha256:{digest}",
                         "browser_download_url": "https://x/a"}])
    release = ollama_manager.latest_linux_release("x86_64", opener=_opener({ollama_manager.OLLAMA_LATEST_RELEASE_API: api}))
    assert release == {"version": "0.40.25", "name": "ollama-linux-amd64.tar.zst", "url": "https://x/a",
                       "size": 5, "sha256": digest}


def test_the_release_checksum_falls_back_to_sha256sum_txt():
    digest = "b" * 64
    api = _release_api([
        {"name": "ollama-linux-arm64.tar.zst", "size": 5, "browser_download_url": "https://x/a"},
        {"name": "sha256sum.txt", "browser_download_url": "https://x/sums"},
    ])
    sums = f"{'c' * 64}  ./ollama-linux-amd64.tar.zst\n{digest}  ./ollama-linux-arm64.tar.zst\n".encode()
    release = ollama_manager.latest_linux_release(
        "aarch64", opener=_opener({ollama_manager.OLLAMA_LATEST_RELEASE_API: api, "https://x/sums": sums}))
    assert release["sha256"] == digest


def test_no_checksum_means_no_install():
    api = _release_api([{"name": "ollama-linux-amd64.tar.zst", "size": 5, "browser_download_url": "https://x/a"}])
    with pytest.raises(ollama_manager.OllamaInstallError, match="no SHA-256"):
        ollama_manager.latest_linux_release("x86_64", opener=_opener({ollama_manager.OLLAMA_LATEST_RELEASE_API: api}))


def test_an_unknown_processor_is_said():
    with pytest.raises(ollama_manager.OllamaInstallError, match="riscv64"):
        ollama_manager.linux_archive_name("riscv64")


def test_the_user_install_is_found_off_path(data_folder, monkeypatch):
    exe = data_folder / "bin" / "ollama"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setattr(ollama_manager.shutil, "which", lambda name: None)
    monkeypatch.setattr(ollama_manager.platform, "system", lambda: "Linux")
    monkeypatch.setattr(ollama_manager.os.path, "isfile",
                        lambda path, _isfile=ollama_manager.os.path.isfile: path == str(exe) and _isfile(path))
    assert ollama_manager.find_ollama_executable() == str(exe)


def test_only_linux_installs_ollama_itself(monkeypatch):
    for system, expected in (("Linux", True), ("Windows", False), ("Darwin", False)):
        monkeypatch.setattr(ollama_manager.platform, "system", lambda system=system: system)
        assert ollama_manager.installs_ollama_itself() is expected


# ─── The quick start on Linux ────────────────────────────────────────────────

@pytest.fixture
def catalog(tmp_path, monkeypatch):
    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models.json")
    models_store._invalidate_models_cache()
    yield
    models_store._invalidate_models_cache()


def test_the_linux_quick_start_asks_then_installs_for_the_user(catalog, data_folder, monkeypatch):
    blob = _archive(GOOD)
    monkeypatch.setattr(ollama_manager, "installs_ollama_itself", lambda: True)
    monkeypatch.setattr(ollama_manager, "latest_linux_release", lambda: _release(blob))
    installs = []
    monkeypatch.setattr(ollama_manager, "install_ollama_for_user",
                        lambda release, on_progress=None: installs.append(release["version"]) or "/x/ollama")
    monkeypatch.setattr(ollama_manager, "check_ollama_status", lambda: {"installed": bool(installs)})
    monkeypatch.setattr(cli_quickstart.subprocess, "call", lambda cmd: pytest.fail("no installer script on Linux"))

    monkeypatch.setattr(T, "confirm", lambda prompt, default=True: False)
    assert cli_quickstart._install_ollama() is False
    assert installs == []

    monkeypatch.setattr(T, "confirm", lambda prompt, default=True: True)
    assert cli_quickstart._install_ollama() is True
    assert installs == ["0.40.25"]


def test_a_failed_user_install_is_reported(catalog, monkeypatch, capsys):
    monkeypatch.setattr(ollama_manager, "installs_ollama_itself", lambda: True)
    monkeypatch.setattr(ollama_manager, "latest_linux_release", lambda: _release(b"x"))
    monkeypatch.setattr(T, "confirm", lambda prompt, default=True: True)

    def fail(release, on_progress=None):
        raise ollama_manager.OllamaInstallError("disk full")

    monkeypatch.setattr(ollama_manager, "install_ollama_for_user", fail)
    errors = []
    monkeypatch.setattr(T, "error", lambda message: errors.append(message))
    assert cli_quickstart._install_ollama() is False
    assert "disk full" in errors[0]


# ─── The server before a turn ────────────────────────────────────────────────

def _agent(model, api_base=""):
    return types.SimpleNamespace(model=model, model_kargs={"api_base": api_base} if api_base else {})


@pytest.mark.parametrize("model, api_base, starts", [
    ("ollama_chat/qwen3:1.7b", "", True),
    ("ollama_chat/qwen3:1.7b", "http://127.0.0.1:11434", True),
    ("ollama_chat/qwen3:1.7b", "http://localhost:11500", False),
    ("ollama_chat/gpt-oss:120b-cloud", "", False),
    ("openrouter/free", "", False),
])
def test_a_turn_on_the_local_server_starts_it_when_it_is_down(monkeypatch, model, api_base, starts):
    started, events = [], []
    monkeypatch.setattr(ollama_manager, "ollama_server_version", lambda timeout=1.0: None)
    monkeypatch.setattr(ollama_manager, "ensure_ollama_running", lambda: started.append(1) or True)
    monkeypatch.setattr(agent_stdin, "print_event", lambda event, payload: events.append(event))
    asyncio.run(agent_stdin._start_local_ollama_for(_agent(model, api_base)))
    assert bool(started) is starts
    assert events == []


def test_a_server_that_cannot_start_is_said_before_the_turn(monkeypatch):
    events = []
    monkeypatch.setattr(ollama_manager, "ollama_server_version", lambda timeout=1.0: None)
    monkeypatch.setattr(ollama_manager, "ensure_ollama_running", lambda: False)
    monkeypatch.setattr(agent_stdin, "print_event", lambda event, payload: events.append((event, payload)))
    asyncio.run(agent_stdin._start_local_ollama_for(_agent("ollama_chat/qwen3:1.7b")))
    assert events[0][0] == "warning" and "ollama serve" in events[0][1]["message"]


def test_a_running_server_is_left_alone(monkeypatch):
    monkeypatch.setattr(ollama_manager, "ollama_server_version", lambda timeout=1.0: "0.40.25")
    monkeypatch.setattr(ollama_manager, "ensure_ollama_running", lambda: pytest.fail("already running"))
    asyncio.run(agent_stdin._start_local_ollama_for(_agent("ollama_chat/qwen3:1.7b")))


def test_a_started_server_is_named_in_the_file_its_caller_asked_for(monkeypatch, tmp_path):
    pid_file = tmp_path / "ollama.pid"
    answers = iter([None, "0.40.25", "0.40.25"])
    monkeypatch.setattr(ollama_manager, "ollama_server_version", lambda timeout=1.0: next(answers))
    monkeypatch.setattr(ollama_manager, "find_ollama_executable", lambda: "/bin/ollama")
    monkeypatch.setattr(ollama_manager.subprocess, "Popen", lambda *a, **k: type("P", (), {"pid": 4242})())
    monkeypatch.setenv("OPALABOTCLI_OLLAMA_PID_FILE", str(pid_file))
    assert ollama_manager.ensure_ollama_running()
    assert pid_file.read_text() == "4242\n"
    pid_file.unlink()
    assert ollama_manager.ensure_ollama_running()  # it was already running: not this caller's
    assert not pid_file.exists()
