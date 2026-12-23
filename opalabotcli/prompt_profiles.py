"""Prompt profiles and prompt features of the OpalaBot main agent.

What the main agent can do and how much it is told about it are two separate
choices, both made per model in the catalog:

* **Features** (``PROMPT_FEATURES``; the catalog's ``prompt_features`` field)
  say what it can do. With none selected the main agent holds no tools and its
  request is a plain chat, as in ``ollama run``. Each selected group grants its
  tools and the prompt text that describes them, and nothing else. A new model
  starts with ``DEFAULT_FEATURES``: talk, search the web, run commands and ask
  the user.
* **The profile** (``PROFILE_NAMES``; the catalog's ``prompt_profile`` field)
  says how much it is told. ``detailed`` renders, for each selected group, the
  full guidance of the chat-orchestrator's ``SKILL.md`` (its sections are
  marked with the groups they need, ``render_detailed_body``); with every group
  selected it is the prompt OpalaBot has always sent to large models.
  ``concise`` renders one line of guidance per group (``concise_body``), for
  models that do not need the prose or cannot afford it.

The two profiles differ in length, never in what they instruct: a rule changed
in one is changed in the other.

Each role resolves its own profile from the model assigned to it
(``opalabotcli/config.py: model_prompt_profile``), so the main agent and a helper
can run under different profiles in the same turn. A helper's skill body comes
from ``SKILL.light.md`` under ``concise`` when the skill ships one
(``skill_body_variant``, ``opalabotcli/skills.py: parse_skill_md``).

Catalogs written before this design carried one of four profiles (``full``,
``light``, ``tiny``, ``alacarte``); ``migrate_profile`` maps each to a profile
and a set of features that keeps the tools the model held.

A profile says how much the agent is told, never what it does. How much
auxiliary work the main agent hands to helpers is a separate, orthogonal
per-model field (``orchestrator_policy``, see
``opalabotcli/config.py: model_orchestrator_policy``). Do not fold that choice
into this registry.
"""
from __future__ import annotations

import re

DETAILED_PROFILE = "detailed"
CONCISE_PROFILE = "concise"
DEFAULT_PROFILE = DETAILED_PROFILE



#: What every helper prompt states, in both profiles (PROJECT_DESIGN 2.23).
HELPER_CONTRACT = (
    "- Return data, not changes: you do not change project files. Keep notes, plans and "
    "intermediate files under .opalabotcli/ inside the project. If the job shows a project file "
    "must change, give the exact change in your report (path, passage, new text); the main "
    "agent applies it.\n"
    "- Say where each finding comes from: file:line for project text, the URL for web results.\n"
    "- If a tool error kept you from getting part of what was asked, say which part and why. "
    "An error you worked around needs no mention.\n"
)



# ---------------------------------------------------------------------------
# detailed profile -- the unabridged instructions (originally extracted from
# the inline strings in memgpt_runtime.py). A sentence about a tool is sent
# only with the feature that grants it.
# ---------------------------------------------------------------------------

def _gated_examples(selected: set[str]) -> str:
    """What the mode line names as the tools it gates: only what the model holds,
    so a model without file or command tools is not told it has them."""
    held = [what for fid, what in (("write", "file edits"), ("commands", "commands")) if fid in selected]
    return f" ({', '.join(held)})" if held else ""


def _detailed_mode_instructions(mode: str, features=()) -> str:
    selected = set(normalize_features(features))
    if mode == "plan":
        return (
            "\n🚨 **SYSTEM ALERT: You are currently in 'plan' mode.**\n"
            "INSTRUCTIONS: Your goal is to gather context and propose a plan. "
            "Shell commands, Python scripts and all workspace writes are unavailable, even for diagnostics. "
            + ("Memory writes remain allowed. " if "memory" in selected else "")
            + ("Use inspect_git, inspect_project, read_document, search_code and read_content_pos to investigate. "
               if "read" in selected else "")
            + "Tests and project code execution require explicit plan approval. "
            + ("You MUST NOT call run_skill in plan mode: helpers run scripts and write scratch files. "
               if "skills" in selected else "")
            + "Once you have enough context, you MUST use the `create_plan` tool to present your plan for user approval.\n"
        )
    if mode == "edit":
        return (
            "\n🚨 **SYSTEM ALERT: You are currently in 'edit' mode.**\n"
            "INSTRUCTIONS: "
            + ("You should focus on editing files and answering questions. " if "write" in selected else "")
            + f"Tools that change something{_gated_examples(selected)} show the user a confirmation dialog before they execute, "
            "so call them directly: do not ask for permission separately first, and if the user denies a tool, do not retry it.\n"
        )
    if mode == "auto":
        return (
            "\n🚨 **SYSTEM ALERT: You are currently in 'auto' mode.**\n"
            f"INSTRUCTIONS: Tools that change something{_gated_examples(selected)} are pre-authorized without safety confirmation dialogs."
            + (" However, this DOES NOT mean you should guess user preferences or avoid interaction. "
               "Use `ask_question` whenever collecting user choices, column selections, target formats, or ambiguous preferences will produce a better result."
               if "ask" in selected else "")
            + "\n"
        )
    return ""


#: Marks a block of the chat-orchestrator's SKILL.md that is sent only with some
#: features: ``<!-- if web|read -->`` opens it (any of the ids listed), ``<!-- endif -->``
#: closes it. ``!write`` holds when ``write`` is not selected, so a passage can
#: offer the route a model without that group really has. Blocks nest (a nested
#: block needs both). ``tools`` stands for "the agent holds any tool".
_IF_MARKER = re.compile(r"^\s*<!--\s*if\s+([\w|!\s]+?)\s*-->\s*$")
_ENDIF_MARKER = re.compile(r"^\s*<!--\s*endif\s*-->\s*$")


def render_detailed_body(text: str, features, *, holds_tools: bool) -> str:
    """The detailed body: *text* without the blocks whose features are not selected.

    Fails on an unknown feature id or an unbalanced marker, so a typo in the
    skill file cannot silently drop or keep guidance.
    """
    selected = set(normalize_features(features))
    if holds_tools:
        selected.add("tools")
    known = set(FEATURE_IDS) | {"tools"}
    stack: list[bool] = []
    lines: list[str] = []
    for number, line in enumerate(str(text or "").splitlines(), start=1):
        opened = _IF_MARKER.match(line)
        if opened:
            terms = [part.strip() for part in opened.group(1).split("|") if part.strip()]
            ids = {term[1:].strip() if term.startswith("!") else term for term in terms}
            unknown = ids - known
            if unknown or any("!" in term.lstrip("!") or term == "!" for term in terms):
                raise ValueError(f"line {number}: unknown feature in prompt marker: {sorted(unknown or terms)}")
            stack.append(any(
                (term[1:].strip() not in selected) if term.startswith("!") else (term in selected)
                for term in terms
            ))
            continue
        if _ENDIF_MARKER.match(line):
            if not stack:
                raise ValueError(f"line {number}: <!-- endif --> without a matching <!-- if -->")
            stack.pop()
            continue
        if all(stack):
            lines.append(line)
    if stack:
        raise ValueError("prompt marker <!-- if --> without a matching <!-- endif -->")
    # A removed block leaves the blank lines around it: keep at most one in a row.
    rendered = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
    return rendered.strip("\n")


def _full_worker_intro() -> str:
    return (
        "You are a helper agent. The main agent does the user's task and answers for it; it sent you "
        "an auxiliary job -- read, search, extract, condense or research what its request asks for -- "
        "and it acts on what you return.\n"
        "\n--- HELPER CONTRACT ---\n"
        f"{HELPER_CONTRACT}"
        "Use native provider tool calls only when an action is required. If the job requires reading, searching, or running a script, make the appropriate native tool call before reporting.\n"
        "Never serialize a tool call as JSON or Markdown text. When the job is done, return a concise normal-text report.\n"
        "--------------------------------------------\n\n"
    )


# Usage guidance for the tools a worker is most often wrong about, in the order
# they are listed. Every other tool the worker actually receives is listed after
# these with its own description, so the block can never claim a smaller toolset
# than the one the model was given: it used to say "Your specific tools are:"
# over 14 names while the worker held 24.
_FULL_WORKER_TOOL_GUIDANCE = {
    "get_project_overview": "Returns the project's folder and file structure. Use it only when the target file is unknown.",
    "search_code": "Searches project files using Python and returns matching paths with line numbers. Use it to locate sections, labels, definitions, or markers before line-based reads/edits.",
    "find_symbol": "Finds where a function, class, LaTeX section/label/macro or citation key is defined, by name, with file:line (and Python callers). Use it before search_code when you know the name of a definition.",
    "code_outline": "Lists the definitions of a file (or the files of a folder) with line numbers. Use it to find where to read in a large file instead of reading it whole.",
    "read_file": "Reads the complete contents of a file, including the text of PDF/DOCX/PPTX/XLSX documents. Use it only for small files or when full-file context is truly needed.",
    "read_content_pos": "Reads a specific snippet of a file by providing start and end line numbers. Use it for targeted reading of large files.",
    "diff_files": "Compares two files, or two line ranges, and returns the changes with the original line numbers of both sides. Use it to verify an edit or compare two versions instead of reading both in full.",
    "write_file": "Creates or overwrites a file in your scratch area (.opalabotcli/ inside the project). NEVER use run_command with echo/cat to write files.",
    "edit_file": "Replaces an exact, unique passage of an existing file, found by its text rather than by line numbers. Use it for most changes to existing files: copy the passage exactly as read, with enough surrounding lines to be unique.",
    "write_content_pos": "Inserts content before a specific 1-indexed line in an existing file.",
    "replace_content_range": "Replaces an inclusive 1-indexed line range in an existing file. Use it only to replace or delete whole blocks whose lines you have just read; for other changes use edit_file.",
    "create_docx_file": "Creates a Word .docx file from Markdown-like text. Use it instead of writing raw binary DOCX content.",
    "create_pptx_file": "Creates a PowerPoint .pptx file from a JSON slide outline. Use it instead of writing raw binary PPTX content.",
    "convert_office_document": "Converts an office document to another office format or to PDF with the user's LibreOffice.",
    "run_command": "Executes terminal commands (e.g., running tests, build scripts, or exploring the OS). Use it to interact with the environment and validate code.",
    "run_python_script": "Runs a Python script with the interpreter this environment actually uses, instead of guessing between python and python3. Use it for a skill's own processor script.",
    "search_conversation_history": "Searches past interactions. Use it to recall previous decisions, context, or code snippets from the chat history.",
    "ask_question": "Asks the user a clarifying question or requests preferences/inputs during execution and waits for their response. Use it whenever you need user clarification or choices before proceeding.",
}


def _ordered_tool_names(tools) -> list[str]:
    """Names of *tools*, the guided ones first in their usual order."""
    names = [getattr(t, "name", "") for t in tools or []]
    names = [n for n in dict.fromkeys(names) if n]
    guided = [n for n in _FULL_WORKER_TOOL_GUIDANCE if n in names]
    return guided + [n for n in names if n not in _FULL_WORKER_TOOL_GUIDANCE]


def _first_sentence(text: str) -> str:
    """The first sentence of a tool description.

    A sentence ends at terminal punctuation followed by a capital letter, so an
    abbreviation such as "(e.g. `npm create`" does not cut the description short.
    """
    text = " ".join(str(text or "").split())
    return re.split(r"(?<=[.!?])\s+(?=[A-Z])", text, maxsplit=1)[0]


def _full_worker_tools_block(tools) -> str:
    by_name = {getattr(t, "name", ""): t for t in tools or []}
    lines = []
    for name in _ordered_tool_names(tools):
        guidance = _FULL_WORKER_TOOL_GUIDANCE.get(name) or _first_sentence(
            getattr(by_name[name], "description", "")
        )
        lines.append(f"  - {name}: {guidance}\n")
    return "Your tools:\n" + "".join(lines)


def _full_worker_recommendations() -> str:
    return (
        "RECOMMENDATION FOR EXECUTION AND TERMINATION:\n"
        "- Information Gathering Rule: Using ask_question to request preferred columns, formats, seed filters, or specific focus metrics from the user is an EXPECTED and RECOMMENDED behavior. It does not reduce your autonomy; it ensures execution matches user intent.\n"
        "- If requirements, parameters, target columns, formats, or file choices are underspecified or ambiguous, use the ask_question tool to ask the user instead of guessing.\n"
        "- If the MAIN AGENT'S REQUEST contains an explicit command or script to execute, use run_command as the first native tool call.\n"
        "- If the MAIN AGENT'S REQUEST already identifies the target file or line range, do not call get_project_overview first.\n"
        "- For large .tex, .log, or source files, never call read_file just to find a section or marker; use search_code to locate the marker, then read_content_pos for the returned line range.\n"
        "- Complete required actions through native tool calls, then return a concise normal-text report.\n"
        "- Never report a finding a tool did not return to you.\n"
        "CRITICAL THINKING RULE: Keep your internal reasoning extremely brief and concise. DO NOT enter infinite brainstorming loops (e.g. repeatedly asking yourself 'Should I do X? Yes/No. Wait!'). Formulate a quick plan and IMMEDIATELY execute a tool or return.\n"
    )


ACHIEVEMENTS_POLICY = (
    "Record a milestone with 'update_achievements_memory' only in the same response as the "
    "action it records, never as a step of its own, and skip it when your step budget is low: "
    "finishing the work and reporting it matters more than logging it."
)
"""Shared by both profiles and mirrored in the orchestrator's SKILL.md variants.

The old wording ("Use it FREQUENTLY", "MUST record", "concluded a heartbeat/
iteration") made bookkeeping a step of its own. Traced in real turns cut short
by the step budget: the last heartbeat went to recording progress, and the
model never got to report the work it had finished."""


def _full_achievements_instructions() -> str:
    return (
        "ACHIEVEMENTS MEMORY INSTRUCTION:\n"
        f"{ACHIEVEMENTS_POLICY}\n"
        "Milestones worth recording: the location of an important file or snippet, a file "
        "successfully written, the root cause of an error or bug.\n"
    )



# ---------------------------------------------------------------------------
# concise profile -- the same invariants (tool-call contract, mode gating), one
# line per feature. The structural safety nets (loop detection, failed-delegation
# breakers, serialized-tool-call sanitization) live in code, not in prompt
# length, so the shorter text does not remove them.
# ---------------------------------------------------------------------------

def _light_worker_intro() -> str:
    # The skill is named once, by the shared tail of the helper prompt
    # (`build_run_skill_tool`), for both profiles.
    return (
        "You are a helper: the main agent does the task and acts on what you return.\n"
        f"{HELPER_CONTRACT}"
        "Use native tool calls for actions, "
        "never as JSON/Markdown text. Finish with a concise normal-text report.\n\n"
    )


def _light_worker_tools_block(tools) -> str:
    names = [
        f"{name} (also extracts text from PDF/DOCX/PPTX/XLSX)" if name == "read_file" else name
        for name in _ordered_tool_names(tools)
    ]
    return "Tools: " + ", ".join(names) + ".\n"


def _light_worker_recommendations() -> str:
    return (
        "Ask via ask_question when requirements are ambiguous. Use search_code before read_content_pos "
        "on large files; never call read_file just to locate a marker. Never report a finding a tool "
        "did not return. Keep reasoning brief and act.\n"
    )


def _light_achievements_instructions() -> str:
    return f"{ACHIEVEMENTS_POLICY}\n"




def _concise_mode_instructions(mode: str, features=()) -> str:
    selected = set(normalize_features(features))
    if mode == "plan":
        return "\nMode: plan. No file writes or commands. Investigate with the tools you have, then call create_plan.\n"
    if mode == "edit":
        return (f"\nMode: edit. Tools that change something{_gated_examples(selected)} ask the user to "
                "confirm on their own: call them directly, and do not retry a denied tool.\n")
    if mode == "auto":
        return f"\nMode: auto. Tools that change something{_gated_examples(selected)} run without confirmation.\n"
    return ""


# ---------------------------------------------------------------------------
# Features -- the groups of main-agent tools the user picks for a model in the
# Edit Models UI. With no group selected the main agent holds no tools at all
# and runs as a plain chat (`MemGPTAgentBlock.plain_chat_without_tools`): no
# tool declarations, no framework rules, only the date and one line. Each
# selected group adds its tools and its guidance: one line under `concise`
# (`PromptFeature.guidance`; PROJECT_DESIGN 2.8: the line a tool's own
# description does not carry), the SKILL.md sections marked with it under
# `detailed`.
# ---------------------------------------------------------------------------

#: The tools that change the user memory shared across projects
#: (opalabotcli/user_memory.py). The main agent holds them only where the project's
#: `user_memory_mode` is "write"; the memory feature grants them there.
USER_MEMORY_TOOL_NAMES = ("append_user_memory", "forget_user_memory")


class PromptFeature:
    """A group of main-agent tools offered as one feature of a model's prompt."""

    __slots__ = ("id", "tools", "guidance", "dynamic_tools", "tokens", "detailed_tokens")

    def __init__(self, id: str, tools: tuple[str, ...], guidance: str = "",
                 *, dynamic_tools: bool = False, tokens: int, detailed_tokens: int):
        self.id = id
        self.tools = tools
        self.guidance = guidance
        #: The group's tools are not known by name in advance (connectors: one
        #: tool per tool of each enabled MCP server).
        self.dynamic_tools = dynamic_tools
        #: Estimated tokens the group adds to every request under each profile
        #: (declarations and prompt text), measured on a project with no skills,
        #: monitors or connectors of its own; `tests/test_prompt_features.py`
        #: keeps them honest.
        self.tokens = tokens
        self.detailed_tokens = detailed_tokens

    def estimated_tokens(self, profile: str) -> int:
        return self.detailed_tokens if normalize_profile(profile) == DETAILED_PROFILE else self.tokens

    def as_dict(self) -> dict:
        return {"id": self.id, "tools": list(self.tools), "tokens": self.tokens,
                "detailed_tokens": self.detailed_tokens, "dynamic_tools": self.dynamic_tools}


#: The feature groups, in the order the features dialog lists them. A tool
#: belongs to at most one group. `create_plan` belongs to none: it is the plan
#: mode's own affordance and is held there whatever is selected.
PROMPT_FEATURES: tuple[PromptFeature, ...] = (
    PromptFeature(
        "web", ("web_search",),
        "- Use `web_search` before answering when the question is about recent events or a term "
        "you do not confidently know; never for this project's files. Cite the sources you use.",
        tokens=300, detailed_tokens=1000,
    ),
    PromptFeature(
        "memory",
        ("read_core_memory", "append_core_memory", "search_conversation_history", *USER_MEMORY_TOOL_NAMES),
        "- What you kept from earlier conversations appears under *Core Memory* below, when there "
        "is any. Keep a lasting preference of the user or a decision about the project with "
        "`append_core_memory`; when the user refers to an earlier conversation, look it up with "
        "`search_conversation_history` instead of guessing.",
        # The worst case, a project that writes to the user memory (its
        # entries come on top, like core memory's).
        tokens=900, detailed_tokens=1000,
    ),
    PromptFeature(
        "read",
        ("get_project_overview", "search_code", "find_symbol", "code_outline", "read_file",
         "read_content_pos", "read_document", "inspect_project", "inspect_git"),
        "- Never invent a path: find it with `get_project_overview` or `search_code` first. In a "
        "large file, find the passage with `search_code` and read only those lines with "
        "`read_content_pos`.",
        tokens=2350, detailed_tokens=2900,
    ),
    PromptFeature(
        "write", ("write_file", "edit_file", "replace_content_range", "write_content_pos"),
        "- `write_file` is the only tool that creates a file. To change existing text prefer "
        "`edit_file`, copying the passage exactly as read; line ranges only for whole blocks "
        "you have just read; never rewrite a large file whole.",
        tokens=850, detailed_tokens=950,
    ),
    PromptFeature(
        "commands",
        ("run_command", "run_python_script", "run_background_command", "run_interactive_command"),
        "- `run_command` already runs in a shell (PowerShell on Windows, /bin/sh elsewhere): send "
        "the command itself, never wrapped in `powershell -Command`, `cmd /c` or `sh -c`.",
        # run_command's description names the shell it runs and how to write a
        # file through it (most models hold no file tools by default).
        tokens=1100, detailed_tokens=1300,
    ),
    PromptFeature(
        "documents", ("create_docx_file", "create_pptx_file", "convert_office_document", "export_tex_to_docx"),
        "- Word and PowerPoint files come from `create_docx_file` and `create_pptx_file`, never "
        "from raw binary writes.",
        tokens=600, detailed_tokens=550,
    ),
    PromptFeature("images", ("analyze_image", "generate_image"), tokens=350, detailed_tokens=350),
    PromptFeature(
        "skills", ("load_skill", "run_skill", "update_achievements_memory"),
        tokens=900, detailed_tokens=2850,
    ),
    PromptFeature("agents", ("run_agent", "wait_agents", "start_team"), tokens=1600, detailed_tokens=1600),
    PromptFeature(
        "monitors", ("register_monitor", "list_monitors", "cancel_monitor", "pause_monitor"),
        tokens=2200, detailed_tokens=2200,
    ),
    PromptFeature("connectors", (), dynamic_tools=True, tokens=300, detailed_tokens=300),
    PromptFeature(
        "connector_setup",
        ("list_connectors", "add_connector_preset", "add_connector", "connect_connector",
         "disconnect_connector", "update_connector", "remove_connector"),
        "- Register and connect MCP servers yourself with the connector tools (`list_connectors` "
        "first); never ask for a token in the chat: the tool asks for it in a password field.",
        tokens=1850, detailed_tokens=2000,
    ),
    PromptFeature(
        "catalog",
        ("list_model_catalog", "add_provider_connection", "set_provider_api_key",
         "update_provider_connection", "remove_provider_connection", "add_catalog_model",
         "update_catalog_model", "remove_catalog_model", "set_active_model"),
        "- Add providers and models yourself with the catalog tools (`list_model_catalog` first); "
        "to make a model run in this chat call `set_active_model`. Never ask for an API key in the "
        "chat: the tool asks for it in a password field.",
        tokens=2300, detailed_tokens=2400,
    ),
    PromptFeature("ask", ("ask_question",), tokens=500, detailed_tokens=1050),
    PromptFeature(
        "tasks", ("update_task_list",),
        "- For work of three or more steps, list them with `update_task_list` and update it as "
        "each one starts and ends, in the same response as the work itself.",
        tokens=350, detailed_tokens=400,
    ),
)

FEATURE_IDS: tuple[str, ...] = tuple(feature.id for feature in PROMPT_FEATURES)
_FEATURES_BY_ID = {feature.id: feature for feature in PROMPT_FEATURES}

#: The features a model starts with: talk, search the web, run commands,
#: ask the user. The user adds the rest per model.
DEFAULT_FEATURES: tuple[str, ...] = ("web", "commands", "ask")

#: Estimated tokens of the request with no feature selected: the date, the body
#: and the project block, sent without tools or framework rules. The detailed
#: base carries the sections no feature gates (response contract, user
#: communication, the native commands).
BASE_TOKENS = {DETAILED_PROFILE: 1950, CONCISE_PROFILE: 150}
#: The same request once any tool is held: the framework rules and the heartbeat
#: tool come back with the first tool, and so does the text on tool calls. The
#: concise figure includes its list of the groups that are off, which a plain
#: chat gets in one line instead (`concise_disabled_features_note`).
TOOL_CONTRACT_TOKENS = {DETAILED_PROFILE: 1600, CONCISE_PROFILE: 1400}


def normalize_features(features) -> list[str]:
    """The known feature ids in *features*, deduplicated, in the dialog's order.

    Unknown ids are dropped: a catalog entry written by a newer version, or a
    group that was removed, must not keep the model from loading.
    """
    if isinstance(features, str):
        features = [part for part in features.replace(",", " ").split()]
    wanted = {str(f or "").strip().lower() for f in (features or [])}
    return [fid for fid in FEATURE_IDS if fid in wanted]


def get_feature(feature_id: str) -> PromptFeature:
    return _FEATURES_BY_ID[feature_id]


def feature_tool_names(features, dynamic_tool_names: dict[str, set[str]] | None = None) -> set[str]:
    """Every tool name the selected *features* grant.

    *dynamic_tool_names* maps a dynamic group (connectors) to the names its tools
    have in this build.
    """
    names: set[str] = set()
    for fid in normalize_features(features):
        feature = _FEATURES_BY_ID[fid]
        names.update(feature.tools)
        if feature.dynamic_tools:
            names.update((dynamic_tool_names or {}).get(fid, set()))
    return names


#: What each group lets the agent do, in the words it uses to tell the user which
#: feature to switch on (`disabled_features_block`). Every group has one
#: (tests/test_prompt_features.py).
FEATURE_OFFERS: dict[str, str] = {
    "web": "search the web",
    "memory": "keep notes across conversations and look up earlier ones",
    "read": "read and search the project's files and git history",
    "write": "create and edit files",
    "commands": "run shell commands and scripts",
    "documents": "create Word and PowerPoint files and export LaTeX to Word",
    "images": "look at images and generate new ones",
    "skills": "load skills and hand work to helpers through them",
    "agents": "run helper agents and agent teams",
    "monitors": "watch something in the background and notify the user",
    "connectors": "use the tools of the MCP connectors the user connected",
    "connector_setup": "register, connect, edit and remove MCP connectors",
    "catalog": "add providers and models and choose which model runs",
    "ask": "ask the user a question and wait for the answer",
    "tasks": "show the steps of a task and their progress",
}


#: What the shell still does for a group that is off, when the commands group is
#: on. A model told only that "write" was off refused to create a file it could
#: create with run_command (gpt-oss, read and commands on, write off).
SHELL_COVERS: dict[str, str] = {
    "read": "read files",
    "write": "create and change files",
}


def _still_with_shell(feature_id: str, selected: set[str]) -> str:
    """What `run_command` still does for an off group, or "" (commands off too)."""
    if "commands" not in selected or feature_id not in SHELL_COVERS:
        return ""
    return f"you can still {SHELL_COVERS[feature_id]} with `run_command`"


def disabled_features_block(features) -> str:
    """The detailed profile's note on the groups this model does not hold.

    A model that lacks a tool tends to improvise (describe the action, hand the
    user a command, pretend) instead of saying that the capability is switched
    off. This lists what is off and tells the agent to name the feature, so the
    user can enable it. Empty when every group is selected.
    """
    selected = set(normalize_features(features))
    off = [f for f in PROMPT_FEATURES if f.id not in selected]
    if not off:
        return ""
    def line(f):
        still = _still_with_shell(f.id, selected)
        return f"- **{f.id}**: {FEATURE_OFFERS[f.id]}" + (f" ({still})" if still else "")

    lines = "\n".join(line(f) for f in off)
    shell_route = any(_still_with_shell(f.id, selected) for f in off)
    return (
        "\n\n## Features switched off for this model\n"
        "The user chooses, per model, which groups of tools you hold. These are off, so you have "
        "no tool of their own for them:\n"
        f"{lines}\n"
        + ("Where a line says `run_command` can still do it, do it that way when asked, then check "
           "the exit code and read the result back; that is the tool for it, not a workaround. "
           if shell_route else "")
        + "Otherwise, when the user asks for something that needs one of them, do not improvise, pretend, or "
        "describe the action as if done. Say that you cannot do it with the features enabled for "
        "this model, name the feature that would allow it, and tell the user how to enable it: "
        "in the desktop app, Edit Models, then the model's **Features…** button; in the terminal, "
        "`/models set <model id> prompt_features=<groups, comma-separated>` (list every group you "
        "want, the old ones too). Suggest it once, briefly, and only when the request needs it; "
        "do not list the features unprompted. Offer the manual way when there is one."
    )


_ENABLE_FEATURES_HINT = (
    "the user can turn it on in Edit Models, the model's Features… button (terminal: "
    "`/models set <model id> prompt_features=<every group wanted>`)."
)


def concise_disabled_features_note(features, *, holds_tools: bool) -> str:
    """The concise profile's form of `disabled_features_block`: the same rule, in
    one line. Empty when every group is selected.

    A plain chat (no tool held) gets it without the list of groups, which would
    double that request: everything is off there.
    """
    selected = set(normalize_features(features))
    off = [f for f in PROMPT_FEATURES if f.id not in selected]
    if not off:
        return ""
    if not holds_tools:
        return (
            "- Every feature is switched off for this model: you hold no tool, so you cannot "
            "read or write files, run commands or search the web. When a request needs one, do "
            "not pretend it was done: say so, and that " + _ENABLE_FEATURES_HINT
        )
    def entry(f):
        still = _still_with_shell(f.id, selected)
        return f"{f.id} ({FEATURE_OFFERS[f.id]}" + (f"; {still}" if still else "") + ")"

    listed = "; ".join(entry(f) for f in off)
    shell_route = any(_still_with_shell(f.id, selected) for f in off)
    return (
        f"- Switched off for this model, so you have no tool of their own for them: {listed}. "
        + ("Where `run_command` can still do it, do it that way and check the result. "
           if shell_route else "")
        + "Otherwise, when a request needs one, do not improvise or pretend it was done: say which "
        "feature is off and that " + _ENABLE_FEATURES_HINT
    )


#: Both profiles state it (the detailed one in SKILL.md's Response Contract): a
#: model that lacks a tool, or whose tool failed silently, tends to report the
#: action as done.
NO_CLAIM_WITHOUT_RESULT = (
    "Never say a file was written, a command ran or anything else was done unless a tool "
    "result shows it."
)


def concise_body(features, *, holds_tools: bool) -> str:
    """The main agent's body under the concise profile.

    A bare chat prompt when nothing is selected; with tools, the tool-call
    contract and the guidance line of each selected group. Either way, the
    groups that are off (`concise_disabled_features_note`).
    """
    lines = ["You are a helpful assistant. Answer the user directly."]
    if holds_tools:
        lines.append(
            "- Act only through native tool calls; never write a tool call as JSON or Markdown "
            "text. Text with no tool call ends the turn and is your answer."
        )
        for fid in normalize_features(features):
            guidance = _FEATURES_BY_ID[fid].guidance
            if guidance:
                lines.append(guidance)
        lines.append(f"- Say plainly what you did, and what failed and why. {NO_CLAIM_WITHOUT_RESULT}")
    note = concise_disabled_features_note(features, holds_tools=holds_tools)
    if note:
        lines.append(note)
    return "\n".join(lines)


def estimated_tokens(profile: str | None, features) -> int:
    """Estimated tokens of the request's fixed part for *profile* and *features*."""
    profile = normalize_profile(profile)
    selected = normalize_features(features)
    total = BASE_TOKENS[profile] + sum(_FEATURES_BY_ID[f].estimated_tokens(profile) for f in selected)
    if selected:
        total += TOOL_CONTRACT_TOKENS[profile]
    return total


PROMPT_PROFILES: dict[str, dict] = {
    DETAILED_PROFILE: {
        "mode_instructions": _detailed_mode_instructions,
        "worker_intro": _full_worker_intro,
        "worker_tools_block": _full_worker_tools_block,
        "worker_recommendations": _full_worker_recommendations,
        "achievements_instructions": _full_achievements_instructions,
        # The canonical SKILL.md body.
        "skill_body_variant": None,
    },
    CONCISE_PROFILE: {
        "mode_instructions": _concise_mode_instructions,
        "worker_intro": _light_worker_intro,
        "worker_tools_block": _light_worker_tools_block,
        "worker_recommendations": _light_worker_recommendations,
        "achievements_instructions": _light_achievements_instructions,
        # A skill's condensed body, `SKILL.light.md`, where it ships one.
        "skill_body_variant": "light",
    },
}

#: Every profile name, in the order the interfaces offer them.
PROFILE_NAMES: tuple[str, ...] = tuple(PROMPT_PROFILES)

#: The smallest context window (num_ctx) the main agent is recommended: the
#: smallest window of CONTEXT_LADDER whose BASELINE_SHARE holds the estimated
#: fixed request, and never below this floor. Below it, Ollama truncates the
#: request from the front -- the instructions and tools are what is lost -- and
#: other providers refuse it.
MIN_CONTEXT_FLOOR = 4096

#: The windows a minimum is rounded up to.
CONTEXT_LADDER = (4096, 8192, 16384, 32768, 65536, 131072)

#: The share of the minimum window the fixed request may take; the rest is the
#: conversation, tool results and the answer.
BASELINE_SHARE = 0.75


def normalize_profile(name: str | None) -> str:
    """Return *name* if it is a known profile, else the default (``detailed``)."""
    value = str(name or "").strip().lower()
    return value if value in PROMPT_PROFILES else DEFAULT_PROFILE


#: The profiles of catalogs written before features applied to every profile.
LEGACY_PROFILES = ("full", "light", "tiny", "alacarte")

#: The features that hold the tools the legacy `tiny` profile gave the main
#: agent (read, search the project and the web, remember, change files, run a
#: command, ask).
_TINY_FEATURES = ("web", "memory", "read", "write", "commands", "ask")


def migrate_profile(profile, features) -> tuple[str, list[str]]:
    """The profile and features of a catalog entry, migrating a legacy profile.

    ``full`` and ``light`` held every tool: they become ``detailed`` and
    ``concise`` with every feature. ``tiny`` becomes ``concise`` with the
    features holding its tools. ``alacarte`` becomes ``concise`` with the same
    selection.

    Otherwise *features* is kept as selected, and ``None`` (an entry that never
    chose any) is the default selection.
    """
    value = str(profile or "").strip().lower()
    if value == "full":
        return DETAILED_PROFILE, list(FEATURE_IDS)
    if value == "light":
        return CONCISE_PROFILE, list(FEATURE_IDS)
    if value == "tiny":
        return CONCISE_PROFILE, normalize_features(_TINY_FEATURES)
    if value == "alacarte":
        return CONCISE_PROFILE, normalize_features(features)
    if features is None:
        return normalize_profile(value), list(DEFAULT_FEATURES)
    return normalize_profile(value), normalize_features(features)


def min_context_tokens(name: str | None, features=None) -> int:
    """The minimum context window recommended for profile *name* and *features*."""
    needed = estimated_tokens(name, features) / BASELINE_SHARE
    for window in CONTEXT_LADDER:
        if window >= needed and window >= MIN_CONTEXT_FLOOR:
            return window
    return CONTEXT_LADDER[-1]


def get_profile(name: str | None) -> dict:
    """Return the profile spec dict for *name*, falling back to the default."""
    return PROMPT_PROFILES[normalize_profile(name)]


def skill_body_variant(profile: str | None) -> str | None:
    """The `SKILL.<variant>.md` a skill's body is read from under *profile*, or None."""
    return get_profile(profile)["skill_body_variant"]
