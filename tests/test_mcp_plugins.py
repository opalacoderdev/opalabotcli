"""MCP plugins in the Asset Store: catalog, platform gate, install, connector."""

import json
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from opalabotcli import mcp_plugins
from opalabotcli.assetstore import VALID_TYPES, install_asset, list_assets
from opalabotcli.connectors import store

ROOT = Path(__file__).resolve().parent.parent

SIDECAR = """mcp_plugin:
  name: "Demo Plugin"
  version: "0.3.0"
  description: "A demo MCP plugin"
  platforms: [windows]
  platform_note: "Windows 11"
  connector_id: demo
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("OPALABOTCLI_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture
def demo(tmp_path, monkeypatch, home):
    """A plugin in an isolated store; its requirements are empty so no network is needed."""
    import opalabotcli.assetstore as assetstore

    plugins = tmp_path / "store" / "mcp_plugins"
    plugins.mkdir(parents=True)
    monkeypatch.setattr(assetstore, "_STORE_ROOT", tmp_path / "store")
    monkeypatch.setattr(assetstore, "_REPO_ROOT", tmp_path / "norepo")
    (plugins / "demo-plugin.yaml").write_text(SIDECAR, encoding="utf-8")
    with zipfile.ZipFile(plugins / "demo-plugin.zip", "w") as zf:
        zf.writestr("server.py", "print('hi')\n")
        zf.writestr("requirements.txt", "# nothing to install\n")
    monkeypatch.setattr(mcp_plugins, "current_platform", lambda: "windows")
    return next(a for a in list_assets("mcp_plugin") if a["id"] == "demo-plugin")


def test_the_type_is_known():
    assert "mcp_plugin" in VALID_TYPES


def test_shipped_windows_plugin_is_in_the_catalog():
    plugin = next(a for a in list_assets("mcp_plugin") if a["id"] == "mcp_win_client")
    assert plugin["platforms"] == ["windows"]
    assert plugin["connector_id"] == "windows"
    with zipfile.ZipFile(plugin["_zip"]) as zf:
        names = set(zf.namelist())
    assert {"server.py", "requirements.txt", "README.md"} <= names
    # The package must be what the sources build, so a fix there is not shipped stale.
    source = ROOT / "assetstore_sources" / "mcp_plugins" / "mcp_win_client" / "server.py"
    with zipfile.ZipFile(plugin["_zip"]) as zf:
        assert zf.read("server.py") == source.read_bytes().replace(b"\r\n", b"\n")


def test_sidecar_fields_are_normalized(demo):
    assert demo["name"] == "Demo Plugin"
    assert demo["platforms"] == ["windows"]
    assert demo["entry"] == "server.py"
    assert demo["requirements"] == "requirements.txt"


def test_a_sidecar_without_a_package_is_not_listed(demo):
    demo["_zip"].unlink()
    assert list_assets("mcp_plugin") == []


def test_unsupported_platform_is_refused_before_anything_is_written(demo, home, monkeypatch):
    monkeypatch.setattr(mcp_plugins, "current_platform", lambda: "linux")
    assert mcp_plugins.is_supported(demo) is False
    with pytest.raises(mcp_plugins.PluginInstallError, match="windows only"):
        install_asset(demo, "")
    assert not (home / "mcp_plugins").exists()


def test_install_unpacks_builds_the_environment_and_registers_the_connector(demo, home):
    summary = install_asset(demo, "")

    folder = home / "mcp_plugins" / "demo-plugin"
    assert (folder / "server.py").is_file()
    assert mcp_plugins.venv_python(demo).is_file()
    connector = store.get_connector("demo")
    assert connector.transport == "stdio"
    assert connector.command == str(mcp_plugins.venv_python(demo))
    assert connector.args == [str(folder / "server.py")]
    assert connector.cwd == str(folder)
    # The agent must still ask before every call of a server that controls the machine.
    assert connector.approval == "always"
    assert "demo" in summary
    assert mcp_plugins.is_installed(demo)


def test_reinstall_keeps_the_users_connector(demo, home):
    install_asset(demo, "")
    store.update_connector("demo", {"name": "My name", "call_timeout": 30})

    summary = install_asset(demo, "")

    assert store.get_connector("demo").name == "My name"
    assert "kept" in summary


def test_a_package_entry_cannot_escape_the_plugin_folder(demo, home):
    with zipfile.ZipFile(demo["_zip"], "a") as zf:
        zf.writestr("../escaped.txt", "x")
    with pytest.raises(mcp_plugins.PluginInstallError, match="escapes"):
        install_asset(demo, "")
    assert not (home / "mcp_plugins" / "escaped.txt").exists()


def test_failing_requirements_are_reported_and_no_connector_is_registered(demo, home):
    with zipfile.ZipFile(demo["_zip"], "w") as zf:
        zf.writestr("server.py", "")
        zf.writestr("requirements.txt", "definitely-not-a-package-xyz==99.9\n")
    with pytest.raises(mcp_plugins.PluginInstallError, match="requirements"):
        install_asset(demo, "")
    assert store.list_connectors() == []
    assert not mcp_plugins.is_installed(demo)


def test_missing_python_is_a_clear_error(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _name: None)
    with pytest.raises(mcp_plugins.PluginInstallError, match="Python 3.10"):
        mcp_plugins.find_python()


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# The shipped Windows server itself (pure logic only: nothing here touches the desktop)
# ---------------------------------------------------------------------------


@pytest.fixture
def win_server():
    import importlib.util
    import sys

    if sys.platform != "win32":
        pytest.skip("mcp_win_client drives Windows")
    pytest.importorskip("mcp")
    path = ROOT / "assetstore_sources" / "mcp_plugins" / "mcp_win_client" / "server.py"
    spec = importlib.util.spec_from_file_location("mcp_win_client_server", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_win_server_exposes_the_automation_tools(win_server):
    import asyncio

    names = {t.name for t in asyncio.run(win_server.mcp.list_tools())}
    expected = {"ui_tree", "ui_find", "ui_click", "ui_set_text", "ui_get_text", "ui_do", "ui_wait",
                "hotkey", "type_text", "window_action", "move_window", "screenshot_image", "start_process"}
    assert expected <= names


def test_win_server_key_names(win_server):
    assert win_server._vk("ctrl") == 0x11
    assert win_server._vk("F5") == 0x74
    assert win_server._vk("a") == 0x41
    with pytest.raises(ValueError, match="Unknown key"):
        win_server._vk("nokey")


def test_win_server_matcher_ignores_the_control_suffix_and_case(win_server):
    class Fake:
        ControlTypeName = "ButtonControl"
        Name = "Save As..."
        AutomationId = "save"
        ClassName = "Btn"

    assert win_server._matcher("save", False, "", "button", "")(Fake())
    assert not win_server._matcher("save", True, "", "", "")(Fake())
    assert win_server._matcher("", False, "save", "ButtonControl", "Btn")(Fake())
    assert not win_server._matcher("", False, "other", "", "")(Fake())


def test_win_server_kill_requires_confirmation(win_server):
    assert win_server.kill_process(pid=4)["refused"] is True


def test_gmail_plugin_is_in_the_catalog_without_any_secret():
    plugin = next(a for a in list_assets("mcp_plugin") if a["id"] == "gmail_mcp")
    assert plugin["connector_id"] == "gmail"
    with zipfile.ZipFile(plugin["_zip"]) as zf:
        names = set(zf.namelist())
        server = zf.read("server.py").decode("utf-8")
    assert {"server.py", "requirements.txt", "README.md"} <= names
    assert not {n for n in names if "token" in n.lower() or "credentials" in n.lower()}
    assert "gmail.send" not in server and "gmail.modify" not in server  # cannot send


def test_gmail_server_pure_helpers():
    import importlib.util
    import sys

    pytest.importorskip("mcp")
    path = ROOT / "assetstore_sources" / "mcp_plugins" / "gmail_mcp" / "server.py"
    spec = importlib.util.spec_from_file_location("gmail_mcp_server", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["gmail_mcp_server"] = module
    spec.loader.exec_module(module)
    import base64

    def b64(text):
        return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")  # Gmail omits padding

    html_only = {"mimeType": "multipart/mixed", "parts": [
        {"mimeType": "text/html", "body": {"data": b64("<p>Hi&nbsp;<b>Ana</b></p><script>x()</script>")}},
        {"mimeType": "application/pdf", "filename": "a.pdf", "body": {"size": 5}},
    ]}
    assert module._body_text(html_only) == "Hi\xa0Ana"
    assert module._attachments(html_only) == [{"filename": "a.pdf", "mime_type": "application/pdf", "size": 5}]
    both = {"mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/html", "body": {"data": b64("<p>html</p>")}},
        {"mimeType": "text/plain", "body": {"data": b64("plain")}},
    ]}
    assert module._body_text(both) == "plain"
    with pytest.raises(ValueError, match="single-line"):
        module.create_draft("a@b.c", "x\nBcc: evil@x.y", "body")


def test_shipped_zips_match_their_sources(tmp_path, monkeypatch):
    """`python scripts/build_mcp_plugins.py` must be rerun after editing a plugin's sources."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("build_mcp_plugins", ROOT / "scripts" / "build_mcp_plugins.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    monkeypatch.setattr(builder, "OUTPUT", tmp_path)
    sources = sorted(p for p in builder.SOURCES.iterdir() if p.is_dir())
    assert sources
    for plugin_dir in sources:
        rebuilt = builder.build(plugin_dir).read_bytes()
        shipped = ROOT / "mcp_plugins" / f"{plugin_dir.name}.zip"
        assert shipped.is_file(), f"{shipped.name} is missing: run scripts/build_mcp_plugins.py"
        assert shipped.read_bytes() == rebuilt, f"{shipped.name} is stale: run scripts/build_mcp_plugins.py"
