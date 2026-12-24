"""`/guide`: the usage guide in the terminal (PROJECT_DESIGN §2.11).

The text is ``guides/tutorial.<lang>.md``, read through `tutorial.py`. It is
printed, never sent to a model, so it works before any model is set up.
"""
from __future__ import annotations

from rich.markdown import Markdown
from rich.markup import escape as _escape

from . import terminal as T
from .cli_commands import REPLState, _registry
from .i18n import _, get_lang


@_registry.register(
    "/guide", usage="[topic]", cli_only=True,
    description="Read the usage guide (no model needed)",
    details="Examples:\n"
            "  /guide                pick a topic from a menu\n"
            "  /guide connectors     open one topic\n\n"
            "The guide is written in English and Portuguese, following the CLI's language\n"
            "(opalabotcli --lang en|pt).",
)
async def cmd_guide(state: REPLState, args: list[str]) -> str:
    from .tutorial import get_topic, topic_menu

    lang = get_lang()
    wanted = " ".join(args).strip().lower()
    menu = topic_menu(lang)
    if not wanted:
        wanted = await T.achoose(_("cli_guide_title"), [(t["id"], t["question"], t["id"]) for t in menu])
        if wanted is None:
            return "continue"
    topic = get_topic(wanted, lang)
    if topic is None:
        T.error(_escape(_("cli_guide_unknown", topic=wanted, topics=", ".join(t["id"] for t in menu))))
        return "continue"
    T.console.print()
    T.console.print(Markdown(f"## {topic['question']}\n\n{topic['answer']}"))
    T.console.print()
    return "continue"
