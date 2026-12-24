"""A turn's final answer compared with what was already streamed of it.

Every front-end that prints the stream needs both functions: the final response
carries the turn's earlier text in a collapsed block (`agent_stdin.
_fold_turn_progress`), which the stream showed as plain text.
"""
from __future__ import annotations

import re


def text_after(text: str, start: str) -> str | None:
    """What *text* says after *start*, None when it does not begin with it.

    Compared without white space: the engine joins the parts of an answer with
    blank lines that the stream did not carry.
    """
    wanted = "".join(start.split())
    if not "".join(text.split()).startswith(wanted):
        return None
    left, position = len(wanted), 0
    while left:
        left -= not text[position].isspace()
        position += 1
    rest = text[position:]
    return rest.lstrip() if start[-1:].isspace() else rest


def unfold_progress(text: str) -> str:
    """*text* with the desktop chat's collapsed progress block as plain text."""
    from .agent_stdin import PROGRESS_FENCE_LANG

    return re.sub(rf"\A\s*```{PROGRESS_FENCE_LANG}\n(.*?)\n```", r"\1", text, count=1, flags=re.DOTALL)
