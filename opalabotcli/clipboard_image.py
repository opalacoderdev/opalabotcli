"""The image on the clipboard, for the terminal (PROJECT_DESIGN 2.20.9).

A terminal hands a program pasted text only, so an image is read from the
system's clipboard: Win32 on Windows, Windows' PowerShell from WSL (whose own
clipboard is not the one the user copied to), and Pillow elsewhere, which on
Linux runs ``wl-paste`` or ``xclip``.
"""
from __future__ import annotations

import base64
import io
import os
import platform
import shutil
import subprocess
import sys

POWERSHELL_TIMEOUT = 30
_WSL_POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"

#: Prints the bitmap in ``$image`` as base64 PNG, and nothing when there is none.
ENCODE_SCRIPT = (
    "if ($image) { $stream = New-Object IO.MemoryStream; "
    "$image.Save($stream, [Drawing.Imaging.ImageFormat]::Png); "
    "[Console]::Out.Write([Convert]::ToBase64String($stream.ToArray())) }"
)
_LOAD_SCRIPT = "$ErrorActionPreference = 'Stop'; Add-Type -AssemblyName System.Windows.Forms, System.Drawing; "
_READ_SCRIPT = "$image = [Windows.Forms.Clipboard]::GetImage(); "


class ClipboardImageError(RuntimeError):
    """The clipboard could not be read; the message says why."""


def is_wsl() -> bool:
    return sys.platform == "linux" and "microsoft" in platform.release().lower()


def powershell_png(script: str) -> bytes | None:
    """Run *script*, which sets ``$image``, in Windows' PowerShell; the image as PNG."""
    program = shutil.which("powershell.exe") or (_WSL_POWERSHELL if os.path.exists(_WSL_POWERSHELL) else "")
    if not program:
        raise ClipboardImageError("powershell.exe was not found, so the Windows clipboard cannot be read from WSL")
    try:
        done = subprocess.run(
            # The clipboard only answers a single-threaded apartment.
            [program, "-NoProfile", "-NonInteractive", "-STA", "-Command", _LOAD_SCRIPT + script + ENCODE_SCRIPT],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=POWERSHELL_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ClipboardImageError(f"PowerShell could not read the clipboard: {exc}") from exc
    if done.returncode != 0:
        detail = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ClipboardImageError(f"PowerShell could not read the clipboard: {detail[0] if detail else done.returncode}")
    return base64.b64decode(done.stdout) or None


def read_image_png() -> bytes | None:
    """The clipboard's image as PNG, or None when it holds no image."""
    if is_wsl():
        return powershell_png(_READ_SCRIPT)
    if sys.platform == "win32":
        from .win_clipboard import read_image_png_b64

        return base64.b64decode(read_image_png_b64()) or None
    from PIL import ImageGrab

    try:
        image = ImageGrab.grabclipboard()
    except NotImplementedError as exc:  # Pillow found neither program
        raise ClipboardImageError("install wl-clipboard (Wayland) or xclip (X11) to paste images") from exc
    except OSError as exc:
        raise ClipboardImageError(f"the clipboard could not be read: {exc}") from exc
    if image is None or isinstance(image, list):  # nothing, or copied files
        return None
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()
