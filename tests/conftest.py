import os
import urllib.error

import pytest


@pytest.fixture(autouse=True)
def _no_provider_context_discovery(monkeypatch):
    """Keep "Auto" context-window discovery off the network in every test.

    Resolving an "Auto" catalog entry asks its provider for the model's window
    (opalabotcli/context_discovery.py) and records the answer in the catalog. A
    test must neither depend on a live provider nor write a real answer into
    whatever catalog it happens to read, so every request fails as if the
    provider were unreachable. Tests of discovery itself pass their own
    transport or patch `_http_json` again.
    """
    from opalabotcli import context_discovery

    def _offline(url, **_kwargs):
        raise urllib.error.URLError(f"network disabled in tests: {url}")

    monkeypatch.setattr(context_discovery, "_http_json", _offline)
    context_discovery.reset_discovery_state()
    yield
    context_discovery.reset_discovery_state()


@pytest.fixture(autouse=True)
def _english_backend_messages():
    """Start every test with the backend speaking English.

    The language is process-wide (`opalabotcli.i18n._LANG`), and code under test
    changes it as it does in production: `/api/opalabot/run` and `cli.main`
    adopt the requested language, falling back to the machine's
    (`config.DEFAULT_LANG`). A test that switched it, or ran one of those paths
    on a Portuguese machine, left every later test reading Portuguese, so
    assertions on English text failed only in a full run.
    """
    from opalabotcli.i18n import set_lang

    set_lang("en")
    yield
    set_lang("en")


@pytest.fixture(autouse=True)
def _no_recorded_orchestrator_tools():
    """Start and end every test with no main-agent toolset recorded.

    Building a chat orchestrator records the tools it holds
    (`tools.set_orchestrator_tools`), and recovery advice names only those. A
    test that built one with a few tool groups left every later test receiving
    advice for that model, so assertions on the advice passed or failed by order.
    """
    from opalabotcli import tools

    tools.set_orchestrator_tools(None, planning=False)
    yield
    tools.set_orchestrator_tools(None, planning=False)


@pytest.fixture(autouse=True)
def _isolated_sandbox_config(monkeypatch, tmp_path_factory):
    """Read the Docker sandbox settings from an empty home in every test.

    `opalabotcli.sandbox_config` reads `<opalabotcli home>/sandbox.json` on every
    command, so a machine whose real settings enable the sandbox sent every
    `run_command` test into Docker (or failed it where Docker is unreachable).
    """
    from opalabotcli import sandbox_config

    home = str(tmp_path_factory.mktemp("sandbox-home"))
    monkeypatch.setattr(sandbox_config, "get_opalabot_home", lambda: home)


@pytest.fixture(autouse=True)
def _isolated_user_instructions(monkeypatch, tmp_path_factory):
    """Read the user's instructions file from an empty home in every test.

    Every agent prompt carries `<opalabotcli home>/AGENTS.md` (PROJECT_DESIGN 2.36),
    so the developer's own file would otherwise enter every prompt a test builds
    and measures. Tests of the file write through this path.
    """
    from opalabotcli import user_memory

    path = tmp_path_factory.mktemp("user-home") / user_memory.USER_INSTRUCTIONS_FILE
    monkeypatch.setattr(user_memory, "user_instructions_path", lambda: path)


@pytest.fixture(autouse=True)
def _isolated_monitors(monkeypatch, tmp_path_factory):
    """Keep monitor state, login services and daemons out of every test.

    Every orchestrator turn takes a chat lease in `<opalabotcli home>/monitors.db`
    (`agent_stdin._take_turn_lease`), and registering a monitor starts the
    monitor daemon and installs a login service (`monitors.service`). A test
    must touch neither the real data folder nor the user's systemd/autostart
    configuration, nor leave a daemon running. Spawns are recorded instead of
    made; tests of those paths read `monitors_spawned` or patch further.
    """
    from opalabotcli.monitors import service, store

    root = tmp_path_factory.mktemp("monitors-home")
    db_path = str(root / "monitors.db")
    monkeypatch.setattr(store, "default_db_path", lambda: db_path)
    monkeypatch.setattr(service, "monitors_dir", lambda: str(root))
    monkeypatch.setattr(service, "autostart_backend", lambda: None)
    spawned: list = []

    class _FakeProcess:
        pid = 0

        def poll(self):
            return 0

    def _record_spawn(argv, **kwargs):
        spawned.append(list(argv))
        return _FakeProcess()

    monkeypatch.setattr(service, "spawn_detached", _record_spawn)
    monkeypatch.setattr(service, "daemon_running", lambda: False)
    return spawned


@pytest.fixture(scope="session")
def _archive_home(tmp_path_factory):
    return tmp_path_factory.mktemp("archive-home")


@pytest.fixture(autouse=True)
def _isolated_archive(monkeypatch, _archive_home):
    """Keep the archival memory of every test out of the real data folder.

    `ProjectStore.append_message` archives each message in `<opalabotcli
    home>/chroma`, in a collection named after the project, so the tests' own
    messages went into the developer's archive. A test that sets
    OPALABOTCLI_HOME still gets that folder.
    """
    from pathlib import Path

    from opalabotcli import archival

    monkeypatch.setattr(
        archival, "_archive_dir", lambda: Path(os.environ.get("OPALABOTCLI_HOME") or _archive_home) / "chroma")
