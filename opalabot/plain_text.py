"""Clean-up of a model's plain-text answer.

Used where a one-off model call must return text only -- a chat title, a
monitor's check -- and the model may wrap it in reasoning markup or a code
fence. Both helpers remove presentation only; they never rewrite what the model
said.
"""

from __future__ import annotations


def strip_model_reasoning(text: str) -> str:
    """Return only what the model addressed to the user.

    A reasoning model writes its deliberation into the content channel whenever
    the provider is not parsing a separate reasoning channel for it. The shared
    splitter handles both shapes this arrives in -- ``<think>`` blocks, the
    orphan closing tag, and ``<|channel|>`` markup.

    Reasoning that carries **no** marker at all cannot be separated here, and is
    not guessed at: that is a provider-level problem, fixed by registering the
    model as thinking-capable so its reasoning channel is isolated (see
    ``config.resolve_think_request``).
    """
    from agenticblocks.utils.parsers import split_channel_markup

    _reasoning, visible = split_channel_markup(text)
    return visible.strip()


def strip_plain_text_wrapper(text: str) -> str:
    """Drop a code fence the model wrapped the whole answer in.

    Some models fence a plain-text answer out of habit. Removing a fence that
    encloses the *entire* response is presentation cleanup, not a substitution:
    an answer that legitimately contains a fenced block keeps it, because then
    the fence does not start at the first character and end at the last one.
    """
    stripped = str(text or "").strip()
    if not stripped.startswith("```") or not stripped.endswith("```"):
        return stripped
    body = stripped[3:-3]
    if "```" in body:
        return stripped
    first_newline = body.find("\n")
    if first_newline == -1:
        return body.strip()
    # A language tag such as ```text only counts when it is a bare single word.
    info_string = body[:first_newline].strip()
    if info_string and " " not in info_string:
        body = body[first_newline + 1:]
    return body.strip()
