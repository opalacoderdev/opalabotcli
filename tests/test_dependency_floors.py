"""The CLI's dependencies carry no desktop stack.

The desktop window left with the move to a command-line product
(docs/specs/gui_cli_contract.md). Qt and pythonnet remain only in the optional
``tray`` extra, for the monitors' tray icon, and never in the base install or in
requirements.txt.
"""

import re
import tomllib
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parent.parent

DESKTOP_PACKAGES = {
    "pyqt6", "pyqt6-qt6", "pyqt6-webengine", "pyqt6-webengine-qt6", "qtpy", "pywebview", "pywinpty",
    "pythonnet",
}


def _names(lines):
    names = {}
    for line in lines:
        line = line.split("#", 1)[0].strip()
        if line:
            req = Requirement(line)
            names[re.sub(r"[-_.]+", "-", req.name).lower()] = req
    return names


def _pyproject():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_the_base_install_carries_no_desktop_stack():
    assert not set(_names(_pyproject()["project"]["dependencies"])) & DESKTOP_PACKAGES


def test_requirements_txt_carries_no_desktop_stack():
    lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    assert not set(_names(lines)) & DESKTOP_PACKAGES


def test_there_is_no_gui_extra():
    assert "gui" not in _pyproject()["project"]["optional-dependencies"]


def test_the_tray_extra_brings_qt_off_windows_and_pythonnet_on_windows():
    tray = _names(_pyproject()["project"]["optional-dependencies"]["tray"])
    windows, linux = {"sys_platform": "win32"}, {"sys_platform": "linux"}
    assert tray["pythonnet"].marker.evaluate(windows) and not tray["pythonnet"].marker.evaluate(linux)
    assert tray["pyqt6"].marker.evaluate(linux) and not tray["pyqt6"].marker.evaluate(windows)
    assert "pyqt6-webengine" not in tray
