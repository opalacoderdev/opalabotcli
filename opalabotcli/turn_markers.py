"""The markers an unfinished assistant turn is stored with, and how to find one.

They live apart from `agent_stdin`, which defines what the turn engine writes,
so a front-end can tell whether a chat has a turn to continue without loading
the agent stack -- the terminal REPL opens its prompt before that stack is
loaded (PROJECT_DESIGN 2.20.8). `agent_stdin` re-exports every name here.
"""

from __future__ import annotations

INTERRUPTED_AGENT_HISTORY_MARKER = "[INTERRUPTED] The user interrupted the agent execution."
TURN_CUT_SHORT_MARKER = (
    "[TURN-CUT-SHORT] The runaway guardrail stopped this turn before the model "
    "gave a final answer. The text above is work in progress, not a reply."
)
"""Stable, unlocalised, appended after the progress a cut-short turn produced.

Mirrors ``INTERRUPTED_AGENT_HISTORY_MARKER``: the marker is what gets persisted
and what the model reads back, while the front-end matches it and renders the
localised notice plus the continue action. Persisting the translated prose
instead would make the match depend on which language was active when the turn
ran, so the button would vanish for anyone who later switched languages."""


TURN_NO_ANSWER_MARKER = (
    "[TURN-NO-ANSWER] The model stopped before giving a final answer, with steps "
    "still left. The text above is work in progress, not a reply."
)
"""Stable and unlocalised, like the markers above.

The turn ended without an answer while its step budget still had room, so the
notice the front-end shows for it must not point at the budget: it is the same
kind of unfinished turn as a cut-short one, with a different cause."""


TURN_FAILED_MARKER = (
    "[TURN-FAILED] This turn stopped on an error before the model gave a final "
    "answer. The text above is work in progress, not a reply."
)
"""Stable and unlocalised, for the same reason as the two markers above.

A turn can die on something that is nobody's decision -- the provider becoming
unreachable, which a system standby causes by killing the connection mid-stream.
That path used to persist *nothing*: the error reached the panel, the streamed
answer stayed only as activity fragments, and the conversation kept just the
user's question. Reopening the chat then showed an empty-looking exchange and
"Continue" had no assistant turn to resume from. What the model wrote before the
failure is real work and is now stored like any other partial turn."""


#: Every marker that says an assistant turn ended without an answer. Mirrors
#: ``gui_src/src/utils/turnMarkers.js``; both front-ends decide the same way
#: whether a turn can be continued.
TURN_MARKERS = (
    INTERRUPTED_AGENT_HISTORY_MARKER,
    TURN_CUT_SHORT_MARKER,
    TURN_FAILED_MARKER,
    TURN_NO_ANSWER_MARKER,
)


def unfinished_turn_content(history: list[dict] | None) -> str:
    """Return the last assistant message when it ended without an answer, else "".

    A marker is a *suffix*, not the whole message: `_persist_unfinished_turn`
    stores what the model had written and appends the marker, so this matches by
    containment the way the front-end does.
    """
    for message in reversed(history or []):
        role = str(message.get("role") or "")
        if role == "user":
            return ""
        if role != "assistant":
            continue
        content = str(message.get("content") or "")
        return content if any(marker in content for marker in TURN_MARKERS) else ""
    return ""
