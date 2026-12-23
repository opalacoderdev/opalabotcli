"""Reasoning-effort levels, and the subset a given model accepts.

Providers do not agree on which effort levels exist. OpenAI-style endpoints take
``low``/``medium``/``high`` (some add ``xhigh``); GLM-5.4 behind OpenCode Go
takes only ``low``/``high``/``max`` and answers ``medium`` with
``[400005] Model does not support disabling thinking. Please use low, high, or
max.`` -- measured against ``https://opencode.ai/zen/go/v1``: ``low``, ``high``
and ``max`` answered, ``none``, ``medium`` and ``xhigh`` failed with that error.

Nothing on the wire says which set a model takes, so the model catalog records
it (``supported_reasoning_efforts``). An empty list means "not declared": every
level is allowed through, as before. A declared list is a contract: the selectors
offer only those levels, and a request for any other one fails before it leaves
with a message naming the levels the model accepts. A level is never swapped for
a neighbouring one -- that would run the chat at an effort the user did not pick.
"""

from __future__ import annotations

from typing import Iterable

#: Every level a catalog entry may declare, in increasing depth.
REASONING_EFFORT_LEVELS: tuple[str, ...] = ("low", "medium", "high", "xhigh", "max")

#: The levels a chat selector offers for a model that declares no list. ``max``
#: is left out because few providers publish it; a model that takes it says so
#: in its ``supported_reasoning_efforts``, and then it is offered.
DEFAULT_OFFERED_REASONING_EFFORTS: tuple[str, ...] = ("low", "medium", "high", "xhigh")

#: Efforts that send no level at all, so no model can refuse them.
_NO_EFFORT = frozenset({"", "none"})


class UnsupportedReasoningEffortError(ValueError):
    """A request asked a model for an effort level its catalog entry excludes."""


def normalize_supported_reasoning_efforts(value, *, strict: bool = False) -> list[str]:
    """Return *value* as a list of known levels, ordered by depth.

    Accepts a list or a comma/space separated string. With ``strict`` an
    unknown level raises ``ValueError`` (a form or a command must not turn a
    typo into a silently shorter list); without it, unknown levels are dropped
    so an entry written by another version still loads.
    """
    if value is None:
        return []
    if isinstance(value, str):
        parts: Iterable = value.replace(",", " ").split()
    elif isinstance(value, (list, tuple, set, frozenset)):
        parts = value
    else:
        if strict:
            raise ValueError("Supported reasoning efforts must be a list of levels")
        return []
    wanted = {str(part or "").strip().lower() for part in parts}
    wanted.discard("")
    unknown = sorted(wanted - set(REASONING_EFFORT_LEVELS))
    if unknown and strict:
        raise ValueError(
            "Unknown reasoning effort level(s): " + ", ".join(unknown)
            + ". Known levels: " + ", ".join(REASONING_EFFORT_LEVELS)
        )
    return [level for level in REASONING_EFFORT_LEVELS if level in wanted]


def effort_is_supported(supported: Iterable[str] | None, effort) -> bool:
    """Whether *effort* may be sent to a model declaring *supported*."""
    level = str(effort or "").strip().lower()
    if level in _NO_EFFORT:
        return True
    levels = list(supported or ())
    return not levels or level in levels


def offered_reasoning_efforts(declared_lists: Iterable[Iterable[str] | None]) -> list[str]:
    """The levels a chat may pick when its effort reaches every model in *declared_lists*.

    A chat's effort applies to its orchestrator and its workers at once, so a
    level is offered only when every model that declares a list accepts it.
    Models that declare nothing do not narrow the choice; when none declares
    anything, the default levels are offered.
    """
    declared = [list(levels) for levels in declared_lists if levels]
    if not declared:
        return list(DEFAULT_OFFERED_REASONING_EFFORTS)
    return [
        level for level in REASONING_EFFORT_LEVELS
        if all(level in levels for levels in declared)
    ]


def unsupported_effort_message(model: str, supported: Iterable[str], effort) -> str:
    levels = ", ".join(supported)
    return (
        f"The model '{model}' accepts reasoning effort {levels}, but this request "
        f"asked for '{str(effort).strip().lower()}'. Pick one of those levels in the "
        f"chat's Reasoning selector (/effort in the command line), or change the "
        f"model's supported reasoning efforts in Edit Models."
    )


def require_supported_effort(model: str, supported: Iterable[str] | None, effort) -> None:
    """Raise :class:`UnsupportedReasoningEffortError` when *model* does not take *effort*."""
    if not effort_is_supported(supported, effort):
        raise UnsupportedReasoningEffortError(
            unsupported_effort_message(model, list(supported or ()), effort)
        )
