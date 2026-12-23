"""Convert office documents with a LibreOffice installed on the user's machine.

LibreOffice is not bundled and not downloaded: it is a full office suite, and
the user either has it or installs it from libreoffice.org. This module finds
its ``soffice`` executable and runs ``soffice --headless --convert-to``.

Lookup order (first hit wins):

1. :func:`external_tools.find_tool` for ``soffice`` -- ``<opalabotcli home>/bin``,
   then ``PATH`` -- and, on Linux, the ``libreoffice`` launcher on ``PATH``.
2. The installer's standard locations: the Windows registry key LibreOffice
   writes (``SOFTWARE\\LibreOffice\\UNO\\InstallPath``) and ``Program Files``,
   ``/Applications/LibreOffice.app`` on macOS, ``/usr/lib/libreoffice``,
   ``/opt/libreoffice*``, the snap and the Flatpak export on Linux.

Every run uses OpalaBot's own LibreOffice profile
(``<opalabotcli home>/libreoffice/profile``, passed as ``-env:UserInstallation``).
With the user's default profile, a conversion started while LibreOffice is open
on the desktop is handed to that running instance, so the result would depend
on the user's session and its settings, and older releases converted nothing
in that case. (LibreOffice 26.8 on Windows does convert there; checked by hand.)
Its own profile keeps the conversion independent of the desktop instance and
never touches the user's profile. Runs inside this process are serialized,
because two LibreOffice processes cannot share one profile.

Conversions stay within a document family: a text document converts to other
text formats or PDF, a spreadsheet to spreadsheet formats or PDF, and so on.
A request outside the family is refused before LibreOffice runs, with the
formats that would work.
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from .external_tools import find_tool
from .subprocess_utils import utf8_text_kwargs

CONVERSION_TIMEOUT_SECONDS = 180

# Input extension -> family. Only formats LibreOffice imports reliably.
_FAMILY_BY_EXT = {
    **dict.fromkeys(
        ("doc", "docx", "docm", "dot", "dotx", "odt", "ott", "fodt", "rtf", "wpd", "wps"), "text"),
    **dict.fromkeys(("xls", "xlsx", "xlsm", "xltx", "ods", "ots", "fods", "csv"), "spreadsheet"),
    **dict.fromkeys(("ppt", "pptx", "pps", "ppsx", "potx", "odp", "otp", "fodp"), "presentation"),
}

# Family -> target format -> the ``--convert-to`` argument.
_TARGETS = {
    "text": {
        "pdf": "pdf",
        "docx": "docx",
        "odt": "odt",
        "doc": "doc",
        "rtf": "rtf",
        "html": "html",
        "txt": "txt:Text (encoded):UTF8",
    },
    "spreadsheet": {
        "pdf": "pdf",
        "xlsx": "xlsx",
        "ods": "ods",
        "xls": "xls",
        "html": "html",
        # Field separator ',', text delimiter '"', UTF-8 (76), first line 1.
        # Only the first sheet is written: CSV holds one table.
        "csv": "csv:Text - txt - csv (StarCalc):44,34,76,1",
    },
    "presentation": {
        "pdf": "pdf",
        "pptx": "pptx",
        "odp": "odp",
        "ppt": "ppt",
    },
}

SUPPORTED_INPUT_EXTENSIONS = frozenset(_FAMILY_BY_EXT)

_conversion_lock = threading.Lock()


def _windows_registry_install_dirs() -> list[str]:
    try:
        import winreg  # type: ignore
    except ImportError:
        return []
    found = []
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for key_path in (r"SOFTWARE\LibreOffice\UNO\InstallPath",
                         r"SOFTWARE\WOW6432Node\LibreOffice\UNO\InstallPath"):
            try:
                with winreg.OpenKey(root, key_path) as key:
                    value, _kind = winreg.QueryValueEx(key, "")
            except OSError:
                continue
            if value:
                found.append(str(value))
    return found


def _standard_candidates() -> list[str]:
    """Where the LibreOffice installers put ``soffice``, for this platform."""
    if sys.platform == "win32":
        dirs = _windows_registry_install_dirs()
        for env_name in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
            base = os.environ.get(env_name)
            if base:
                dirs.append(os.path.join(base, "LibreOffice", "program"))
        # soffice.com is the console launcher: it waits for the conversion and
        # relays its output. soffice.exe is the GUI one.
        return [os.path.join(d, name) for d in dict.fromkeys(dirs) for name in ("soffice.com", "soffice.exe")]
    if sys.platform == "darwin":
        return [
            "/Applications/LibreOffice.app/Contents/MacOS/soffice",
            os.path.expanduser("~/Applications/LibreOffice.app/Contents/MacOS/soffice"),
        ]
    return [
        "/usr/lib/libreoffice/program/soffice",
        "/usr/lib64/libreoffice/program/soffice",
        "/usr/local/lib/libreoffice/program/soffice",
        *sorted(glob.glob("/opt/libreoffice*/program/soffice"), reverse=True),
        "/snap/bin/libreoffice",
        "/var/lib/flatpak/exports/bin/org.libreoffice.LibreOffice",
        os.path.expanduser("~/.local/share/flatpak/exports/bin/org.libreoffice.LibreOffice"),
    ]


def get_soffice_path() -> str | None:
    """The LibreOffice ``soffice`` executable, or None when LibreOffice is not found."""
    found = find_tool("soffice")
    if found and sys.platform == "win32":
        console = os.path.join(os.path.dirname(found), "soffice.com")
        if os.path.isfile(console):
            return console
    if found:
        return found
    if sys.platform not in ("win32", "darwin"):
        found = shutil.which("libreoffice")
        if found:
            return found
    for candidate in _standard_candidates():
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def profile_dir() -> str:
    from .config import get_opalabot_home

    return os.path.join(get_opalabot_home(), "libreoffice", "profile")


def document_family(path: str) -> str | None:
    return _FAMILY_BY_EXT.get(Path(path).suffix.lower().lstrip("."))


def target_formats_for(path: str) -> list[str]:
    family = document_family(path)
    return sorted(_TARGETS[family]) if family else []


def _is_path_within(child: str, parent: str) -> bool:
    child_abs = os.path.normcase(os.path.abspath(child))
    parent_abs = os.path.normcase(os.path.abspath(parent))
    return child_abs == parent_abs or child_abs.startswith(parent_abs + os.sep)


def _resolve_in_project(project_abs: str, file_path: str) -> str:
    full = os.path.abspath(file_path if os.path.isabs(file_path) else os.path.join(project_abs, file_path))
    if not _is_path_within(full, project_abs):
        raise ValueError(f"Path must stay inside the project directory: {file_path}")
    return full


def _failure(log: str, *, soffice_found: bool = True, **extra) -> dict:
    return {"success": False, "output_path": "", "relative_output_path": "", "log": log,
            "soffice_found": soffice_found, **extra}


def default_output_path(source_path: str, target_format: str) -> str:
    return str(Path(source_path).with_suffix("." + target_format.lower()))


def convert_document(
    project_path: str,
    source_path: str,
    target_format: str,
    output_path: str = "",
    *,
    overwrite: bool = True,
) -> dict:
    """Convert a project document to ``target_format`` with LibreOffice.

    ``source_path`` and ``output_path`` are project-relative (or absolute inside
    the project). Without ``output_path`` the result is written next to the
    source with the new extension. With ``overwrite=False`` an existing output
    file is left alone and the result reports ``exists: True``.
    """
    if not project_path or not os.path.isdir(project_path):
        raise ValueError("project_path must be an existing directory")
    project_abs = os.path.abspath(os.path.expanduser(project_path))
    source_abs = _resolve_in_project(project_abs, source_path)
    if not os.path.isfile(source_abs):
        return _failure(f"File not found: {source_path}")

    family = document_family(source_abs)
    if family is None:
        supported = ", ".join(f".{ext}" for ext in sorted(SUPPORTED_INPUT_EXTENSIONS))
        return _failure(f"LibreOffice conversion does not accept {Path(source_abs).suffix or 'this file'}. "
                        f"Supported inputs: {supported}.")
    fmt = (target_format or "").strip().lower().lstrip(".")
    targets = _TARGETS[family]
    if fmt not in targets:
        return _failure(f"A {family} document cannot be converted to '{target_format}'. "
                        f"Choose one of: {', '.join(sorted(targets))}.")
    if Path(source_abs).suffix.lower() == "." + fmt:
        return _failure(f"{source_path} is already a .{fmt} file.")

    out_abs = _resolve_in_project(project_abs, output_path) if output_path else default_output_path(source_abs, fmt)
    if Path(out_abs).suffix.lower() != "." + fmt:
        out_abs += "." + fmt
    relative_out = os.path.relpath(out_abs, project_abs).replace("\\", "/")
    if os.path.isdir(out_abs):
        return _failure(f"Output path is a directory: {relative_out}")
    if not overwrite and os.path.exists(out_abs):
        return _failure(f"{relative_out} already exists.", exists=True, relative_output_path=relative_out)

    soffice = get_soffice_path()
    if not soffice:
        return _failure(
            "LibreOffice was not found on this computer. Install it from https://www.libreoffice.org "
            "and try again (OpalaBot looks for 'soffice' on PATH and in LibreOffice's standard "
            "install location).",
            soffice_found=False,
        )

    os.makedirs(profile_dir(), exist_ok=True)
    with _conversion_lock, tempfile.TemporaryDirectory(prefix="opalabot-soffice-") as work_dir:
        cmd = [
            soffice,
            f"-env:UserInstallation={Path(profile_dir()).resolve().as_uri()}",
            "--headless",
            "--norestore",
            "--nologo",
            "--nodefault",
            "--nolockcheck",
            "--convert-to",
            targets[fmt],
            "--outdir",
            work_dir,
            source_abs,
        ]
        kwargs = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            result = subprocess.run(cmd, capture_output=True, timeout=CONVERSION_TIMEOUT_SECONDS,
                                    stdin=subprocess.DEVNULL, **utf8_text_kwargs(), **kwargs)
        except subprocess.TimeoutExpired:
            return _failure(f"LibreOffice did not finish within {CONVERSION_TIMEOUT_SECONDS} seconds.")
        except OSError as exc:
            return _failure(f"Could not run LibreOffice ({soffice}): {exc}")

        log = "\n".join(part.strip() for part in (result.stdout, result.stderr) if part and part.strip())
        produced = os.path.join(work_dir, Path(source_abs).stem + "." + fmt)
        if result.returncode != 0 or not os.path.isfile(produced):
            detail = log or f"soffice exited with code {result.returncode} and wrote no file."
            if result.returncode == 0:
                detail += ("\nLibreOffice reported success but produced no output. The document may be "
                           "damaged or password-protected.")
            return _failure(detail, returncode=result.returncode)

        os.makedirs(os.path.dirname(out_abs), exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix=".convert-", suffix="." + fmt, dir=os.path.dirname(out_abs))
        os.close(fd)
        try:
            shutil.copyfile(produced, tmp_path)
            os.replace(tmp_path, out_abs)
        except BaseException:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            raise

    return {
        "success": True,
        "output_path": out_abs,
        "relative_output_path": relative_out,
        "log": log,
        "soffice_found": True,
        "returncode": result.returncode,
    }
