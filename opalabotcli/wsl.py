"""Running under WSL, where the desktop, its clipboard and its power belong to Windows."""
from __future__ import annotations

import os
import platform
import shutil
import sys

_POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"


def is_wsl() -> bool:
    return sys.platform == "linux" and "microsoft" in platform.release().lower()


def powershell() -> str:
    """Windows' PowerShell as seen from WSL, or "" when it cannot be found."""
    return shutil.which("powershell.exe") or (_POWERSHELL if os.path.exists(_POWERSHELL) else "")
