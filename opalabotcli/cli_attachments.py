"""Files attached to a terminal message with `@path` (PROJECT_DESIGN 2.20.9).

An image or a document (PDF, Word, PowerPoint) mentioned as ``@path`` or
``@"path with spaces"`` is attached to the message, as a file attached in a
window is. Any other ``@path`` stays a mention: the agent reads the file with its
own tools. An image pasted from the clipboard is saved in the project and
mentioned the same way, so the message shows it and can be sent again.
"""
from __future__ import annotations

import base64
import hashlib
import mimetypes
import os
import re

from .i18n import _

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")
DOCUMENT_EXTENSIONS = (".pdf", ".docx", ".pptx")
PASTED_DIR = os.path.join(".opalabotcli", "attachments")

_MENTION = re.compile(r'(?:(?<=\s)|^)@(?:"([^"\n]+)"|(\S+))')
_TRAILING = ".,;:!?)]}'\""


def mention(path: str) -> str:
    """How *path* is written in a message."""
    return f'@"{path}"' if re.search(r"\s", path) else f"@{path}"


def mentioned_files(text: str) -> list[str]:
    """The paths of the images and documents *text* mentions, each once, as written."""
    found = []
    for match in _MENTION.finditer(text):
        path = match.group(1) or match.group(2).rstrip(_TRAILING)
        if path.lower().endswith(IMAGE_EXTENSIONS + DOCUMENT_EXTENSIONS):
            found.append(path)
    return list(dict.fromkeys(found))


def read_attachments(text: str, project_path: str) -> tuple[list[dict], list[str]]:
    """The files *text* attaches, and a message for each one that cannot be.

    Paths are relative to the project's folder. Reading a document takes a while,
    so callers run this off the event loop.
    """
    from .attachments import build_attachment_descriptor

    attachments: list[dict] = []
    problems: list[str] = []
    for path in mentioned_files(text):
        full = os.path.join(project_path or os.getcwd(), os.path.expanduser(path))
        if not os.path.isfile(full):
            problems.append(_("cli_attachment_failed", path=path, reason=_("cli_attachment_missing")))
            continue
        try:
            with open(full, "rb") as handle:
                data = base64.b64encode(handle.read()).decode("ascii")
            attachments.append(build_attachment_descriptor(
                os.path.basename(full), data, mimetypes.guess_type(full)[0] or ""))
        except Exception as exc:  # a damaged file fails in its format's own library
            problems.append(_("cli_attachment_failed", path=path, reason=exc))
    return attachments, problems


def save_pasted_image(project_path: str) -> str | None:
    """Save the clipboard's image in the project; its path from there, None without an image."""
    from .clipboard_image import read_image_png

    data = read_image_png()
    if not data:
        return None
    # Named by content: pasting the same image again reuses the file.
    relative = os.path.join(PASTED_DIR, f"pasted-{hashlib.sha256(data).hexdigest()[:12]}.png")
    full = os.path.join(project_path, relative)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as handle:
        handle.write(data)
    return relative.replace(os.sep, "/")
