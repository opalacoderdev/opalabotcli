"""Install an MCP plugin from the Asset Store and register it as a connector.

A plugin is an MCP server shipped as source: a zip with an entry script and a
``requirements.txt``. Unlike skills and templates it belongs to the machine, not
to a project, so it is unpacked under ``<opalabotcli home>/mcp_plugins/<id>/``.
Installing does three things, each of which fails with a clear message:

1. unpacks the zip (refusing entries that escape the folder);
2. builds a private virtual environment from a Python found on the machine and
   installs the plugin's requirements into it (OpalaBot's own interpreter cannot
   do this: in a packaged build it is not a Python);
3. registers a stdio connector that runs the entry script with that
   environment's Python. The connector starts at approval policy ``always``, so
   every call the agent makes still asks the user (PROJECT_DESIGN 2.25).

Reinstalling refreshes the files and requirements; it keeps a connector that
already exists, since the user may have tuned it.
"""

from __future__ import annotations

import os
import subprocess
import sys
import zipfile
from pathlib import Path
from .config import get_opalabot_home
from .connectors import store

#: Oldest Python the plugin's MCP SDK supports.
MIN_PYTHON = (3, 10)

_PLATFORM_NAMES = {"win32": "windows", "darwin": "macos", "linux": "linux"}


class PluginInstallError(RuntimeError):
    """The plugin cannot be installed; the message says what to do about it."""


def current_platform() -> str:
    return _PLATFORM_NAMES.get(sys.platform, sys.platform)


def plugins_root() -> Path:
    return Path(get_opalabot_home()) / "mcp_plugins"


def plugin_dir(meta: dict) -> Path:
    return plugins_root() / str(meta["id"])


def is_supported(meta: dict) -> bool:
    platforms = meta.get("platforms") or []
    return not platforms or current_platform() in platforms


def venv_python(meta: dict) -> Path:
    base = plugin_dir(meta) / ".venv"
    return base / "Scripts" / "python.exe" if os.name == "nt" else base / "bin" / "python"


def is_installed(meta: dict) -> bool:
    """Files and environment are in place and the connector is registered."""
    if not (plugin_dir(meta) / str(meta.get("entry", "server.py"))).is_file():
        return False
    if not venv_python(meta).is_file():
        return False
    try:
        return any(c.id == meta.get("connector_id") for c in store.list_connectors())
    except store.ConnectorStoreError:
        return False


def _run(command: list[str], timeout: int) -> subprocess.CompletedProcess:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                          encoding="utf-8", errors="replace", creationflags=flags)


def find_python() -> list[str]:
    """The command of a Python at least ``MIN_PYTHON`` that is on this machine.

    Each candidate is run, not just looked up: the Windows Store's ``python.exe``
    alias exists on PATH and opens the Store instead of running anything.
    """
    import shutil

    candidates = [["py", "-3"], ["python"], ["python3"]] if os.name == "nt" else [["python3"], ["python"]]
    probe = "import sys; print('%d.%d' % sys.version_info[:2])"
    for candidate in candidates:
        if not shutil.which(candidate[0]):
            continue
        try:
            result = _run(candidate + ["-c", probe], timeout=30)
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode != 0:
            continue
        try:
            major, minor = (int(part) for part in result.stdout.strip().split("."))
        except ValueError:
            continue
        if (major, minor) >= MIN_PYTHON:
            return candidate
    raise PluginInstallError(
        f"This plugin needs Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer on PATH to build its "
        "environment, and none was found. Install Python from python.org and try again."
    )


def _unpack(zip_path: Path, dest: Path) -> int:
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    written = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            target = (root / info.filename).resolve()
            if not target.is_relative_to(root):
                raise PluginInstallError(f"plugin entry '{info.filename}' escapes the plugin folder")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(info))
            written += 1
    return written


def _tail(text: str, lines: int = 8) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


def _build_environment(meta: dict) -> None:
    python = venv_python(meta)
    folder = plugin_dir(meta)
    if not python.is_file():
        result = _run(find_python() + ["-m", "venv", str(folder / ".venv")], timeout=300)
        if result.returncode != 0:
            raise PluginInstallError(f"Could not create the plugin's environment:\n{_tail(result.stderr or result.stdout)}")
    requirements = folder / str(meta.get("requirements", "requirements.txt"))
    if not requirements.is_file():
        raise PluginInstallError(f"The plugin has no '{requirements.name}'.")
    try:
        result = _run([str(python), "-m", "pip", "install", "--disable-pip-version-check",
                       "-r", str(requirements)], timeout=900)
    except subprocess.TimeoutExpired as exc:
        raise PluginInstallError("Installing the plugin's requirements took more than 15 minutes.") from exc
    if result.returncode != 0:
        raise PluginInstallError(
            "Could not install the plugin's requirements (is there a network connection?):\n"
            + _tail(result.stderr or result.stdout)
        )


def _register_connector(meta: dict) -> bool:
    """Create the connector unless one with its id exists; True when created."""
    connector_id = str(meta["connector_id"])
    if any(c.id == connector_id for c in store.list_connectors()):
        return False
    folder = plugin_dir(meta)
    store.create_connector({
        "id": connector_id,
        "name": str(meta.get("name") or connector_id),
        "transport": "stdio",
        "command": str(venv_python(meta)),
        "args": [str(folder / str(meta.get("entry", "server.py")))],
        "cwd": str(folder),
        "approval": "always",
    })
    return True


def install_plugin(meta: dict) -> str:
    """Unpack, build the environment, register the connector; return a summary."""
    name = str(meta.get("name") or meta.get("id"))
    if not is_supported(meta):
        wanted = ", ".join(meta.get("platforms") or [])
        raise PluginInstallError(f"'{name}' supports {wanted} only; this machine runs {current_platform()}.")
    folder = plugin_dir(meta)
    files = _unpack(meta["_zip"], folder)
    if not (folder / str(meta.get("entry", "server.py"))).is_file():
        raise PluginInstallError(f"The plugin package has no '{meta.get('entry', 'server.py')}'.")
    _build_environment(meta)
    created = _register_connector(meta)
    registered = (
        f"registered as connector '{meta['connector_id']}' (every call asks for approval)"
        if created else f"connector '{meta['connector_id']}' kept as it was"
    )
    return f"plugin '{name}' installed in {folder} ({files} files); {registered}"
