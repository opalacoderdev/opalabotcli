"""The local models the quick start offers, and whether this machine can hold them.

The list is data (``local_models.json``): what each model downloads, the memory
it takes with the quick start's window, its licence and what it accepts. The
user picks one; nothing here recommends or preselects (PROJECT_DESIGN 2.20.3).
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

_DATA_FILE = Path(__file__).with_name("local_models.json")

#: Memory left for the system and OpalaBot itself when judging whether a model fits.
SYSTEM_RESERVE_GB = 2.0


@dataclass(frozen=True)
class LocalModel:
    name: str  # what Ollama pulls
    label: str
    download_gb: float
    memory_gb: float
    licence: str
    restricted_licence: bool
    thinking: bool
    images: bool


def load_local_models() -> list[LocalModel]:
    """The offered models, in the file's order (smallest download first)."""
    data = json.loads(_DATA_FILE.read_text(encoding="utf-8"))
    return [LocalModel(**entry) for entry in data["models"]]


def total_memory_gb() -> float | None:
    """This machine's RAM in GB (10**9 bytes), or None when the system does not say."""
    try:
        if sys.platform == "win32":
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (field, ctypes.c_ulonglong)
                    for field in ("total", "available", "total_page", "available_page",
                                  "total_virtual", "available_virtual", "available_extended")
                ]

            status = MemoryStatus()
            status.length = ctypes.sizeof(status)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return None
            return status.total / 1e9
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    except (AttributeError, OSError, ValueError):
        return None


def fits_in_memory(model: LocalModel, total_gb: float | None) -> bool:
    """False only when the machine is known to be too small."""
    return total_gb is None or total_gb >= model.memory_gb + SYSTEM_RESERVE_GB


def free_disk_gb() -> float | None:
    """Free space where this user's Ollama keeps its models, or None when unknown."""
    folder = Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    try:
        return shutil.disk_usage(folder).free / 1e9
    except OSError:
        return None
