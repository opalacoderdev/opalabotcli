"""Agent teams the main agent assembles on the user's explicit request (PROJECT_DESIGN 2.35).

`start_team` turns a topology the main agent writes -- a goal, a consensus rule,
a coordinator and members with personas -- into an
`agenticblocks.blocks.patterns.team.CoordinatedTeamBlock`, after the user
approves it, in every mode. The team then works until its coordinator finishes,
its limits are spent or the user ends it (`request_end`: the window's "End team"
button, the terminal's Ctrl+C), and its result goes back to the main agent.

The rule that only the main agent changes the project (PROJECT_DESIGN 2.23)
holds: members read the project, and a `draft` member writes only inside the
team's workspace (`.opalabotcli/teams/<id>/work/`), which starts with copies of
the files the topology names. The main agent applies what it takes from the
team's result, through its own write tools and the mode gate.

Every team agent runs on one model, the project's `team_model` option (a
catalog entry), or the worker model when that option is empty.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import threading
import time
from dataclasses import dataclass
from typing import List, Optional

from pydantic import BaseModel, ValidationError

from agenticblocks.blocks.llm.agent import AgentInput, LLMAgentBlock
from agenticblocks.blocks.patterns.team import (
    OUTCOME_ENDED_EARLY,
    Board,
    BoardPost,
    CoordinatedTeamBlock,
    TeamCharter,
    TeamInput,
    TeamMember,
    TeamResult,
)
from agenticblocks.core.function_block import as_tool

PROFILE_READ = "read"
PROFILE_DRAFT = "draft"
MEMBER_PROFILES = (PROFILE_READ, PROFILE_DRAFT)

TEAMS_DIR = os.path.join(".opalabotcli", "teams")
MAX_WORKSPACE_FILES = 20
MAX_WORKSPACE_FILE_BYTES = 5 * 1024 * 1024
MAX_MEMBERS = 8
#: Characters of members' posts the main agent receives when the coordinator
#: did not write a result: the board is then the partial result.
PARTIAL_DIGEST_CHARS = 12000


#: The main agent's standing instruction about teams, in every mode. Without it a
#: model asked for a team in plan mode -- where `start_team` cannot run -- wrote
#: the whole debate itself, and asked again, played every member with
#: `run_agent` subagents on the worker model: a team the user did not get.
TEAMS_PROMPT_BLOCK = (
    "## Teams of agents (start_team)\n"
    "When the user asks for a team: a group of agents with roles, a debate or brainstorm among "
    "personas, a writer/reviewer loop or any similar topology, create it with `start_team`. Never "
    "simulate a team: do not write the members' contributions yourself, and do not play its members "
    "with `run_agent` subagents. A team runs on the project's team model, and the user approves it "
    "before it starts. In plan mode `start_team` does not run: describe the team in your plan (roles, "
    "personas, consensus rule, limits, workspace files) and call `start_team` once the user approves "
    "the plan.\n"
)


class TeamAgentSpec(BaseModel):
    id: str
    """Short lowercase id shown on the board (letters, digits, '-', '_')."""
    role: str
    """The agent's role, e.g. 'Philosopher' or 'Reviewer'."""
    persona: str = ""
    """How this agent thinks and works: expertise, stance, standards."""


class TeamMemberSpec(TeamAgentSpec):
    tools: str = PROFILE_READ
    """'read' (reads the project and the web) or 'draft' (also writes in the team workspace)."""


@dataclass
class ActiveTeam:
    team_id: str
    title: str
    block: CoordinatedTeamBlock
    started_at: float


_ACTIVE: dict[str, ActiveTeam] = {}
_ACTIVE_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Control from the front-ends
# ---------------------------------------------------------------------------

def active_teams() -> list[dict]:
    with _ACTIVE_LOCK:
        teams = list(_ACTIVE.values())
    return [{
        "team_id": t.team_id,
        "title": t.title,
        "end_requested": t.block.end_requested,
        "started_at": t.started_at,
        "posts": [p.model_dump() for p in (t.block.board.posts() if t.block.board else [])],
    } for t in teams]


def request_end(team_id: str, reason: str = "The user ended the team to use its partial result.") -> bool:
    """End one running team; False when no team has that id or it was already ending."""
    with _ACTIVE_LOCK:
        team = _ACTIVE.get(team_id)
    return bool(team and team.block.request_end(reason))


def request_end_all(reason: str = "The user ended the team to use its partial result.") -> list[str]:
    """End every running team that is not already ending; return their ids."""
    with _ACTIVE_LOCK:
        teams = list(_ACTIVE.values())
    return [t.team_id for t in teams if t.block.request_end(reason)]


def has_team_to_end() -> bool:
    with _ACTIVE_LOCK:
        return any(not t.block.end_requested for t in _ACTIVE.values())


# ---------------------------------------------------------------------------
# Building blocks
# ---------------------------------------------------------------------------

def team_model_for(project) -> str:
    """The catalog model every team agent runs on: the project's team model, else the worker's."""
    from .config import (
        NO_MODEL_CONFIGURED_HINT,
        NoModelConfigured,
        get_agent_model,
        session_main_model,
        session_worker_model,
    )

    chosen = str(getattr(project, "team_model", "") or "").strip()
    model = get_agent_model(
        "worker",
        chosen or session_worker_model(project) or session_main_model(project),
        purpose="the agent team",
    )
    if not model:
        raise NoModelConfigured("The agent team needs a model, and none is set. " + NO_MODEL_CONFIGURED_HINT)
    return model


def _model_route(project, model: str) -> tuple[str, dict]:
    from .config import get_agent_llm_kwargs
    from .subagents import _route

    effort = getattr(project, "chat_reasoning_effort", "") or None
    kwargs = get_agent_llm_kwargs("worker", model_override=model, reasoning_effort_override=effort)
    return _route(model, kwargs), kwargs


def build_charter(goal: str, consensus: str, coordinator: dict, members: list,
                  max_rounds: int, max_member_runs: int) -> TeamCharter:
    """Validate the main agent's topology; raise ``ValueError`` naming what is wrong."""
    try:
        coord = TeamAgentSpec(**(coordinator if isinstance(coordinator, dict) else dict(coordinator)))
        specs = [TeamMemberSpec(**(m if isinstance(m, dict) else dict(m))) for m in members or []]
    except (ValidationError, TypeError) as exc:
        raise ValueError(f"Invalid team topology: {exc}") from None
    if len(specs) > MAX_MEMBERS:
        raise ValueError(f"A team has at most {MAX_MEMBERS} members besides the coordinator; got {len(specs)}.")
    bad = [s.id for s in specs if s.tools not in MEMBER_PROFILES]
    if bad:
        raise ValueError(f"Unknown tools profile for member(s) {bad}; use one of {list(MEMBER_PROFILES)}.")
    try:
        return TeamCharter(
            goal=goal,
            consensus=consensus,
            coordinator=TeamMember(id=coord.id, role=coord.role, persona=coord.persona),
            members=[
                TeamMember(
                    id=s.id, role=s.role, persona=s.persona,
                    # Drafting members share one workspace: they take turns.
                    concurrent=s.tools != PROFILE_DRAFT,
                    metadata={"tools": s.tools},
                )
                for s in specs
            ],
            max_rounds=max_rounds,
            max_member_runs=max_member_runs,
        )
    except ValidationError as exc:
        raise ValueError(f"Invalid team topology: {exc}") from None


def resolve_workspace_files(project_path: str, files: list) -> list[str]:
    """The project-relative files to copy into the workspace; raise ``ValueError``."""
    root = os.path.realpath(project_path)
    seen: list[str] = []
    for raw in files or []:
        rel = str(raw or "").strip()
        if not rel:
            continue
        target = os.path.realpath(os.path.join(root, rel))
        try:
            inside = os.path.commonpath([root, target]) == root
        except ValueError:
            inside = False
        if not inside:
            raise ValueError(f"Workspace file '{rel}' is outside the project.")
        if not os.path.isfile(target):
            raise ValueError(f"Workspace file '{rel}' does not exist or is not a file.")
        if os.path.getsize(target) > MAX_WORKSPACE_FILE_BYTES:
            raise ValueError(f"Workspace file '{rel}' is larger than {MAX_WORKSPACE_FILE_BYTES // (1024 * 1024)} MB.")
        relative = os.path.relpath(target, root)
        if relative.split(os.sep)[0] == ".opalabotcli":
            raise ValueError(f"Workspace file '{rel}' is inside .opalabotcli/; name a project file.")
        if relative not in seen:
            seen.append(relative)
    if len(seen) > MAX_WORKSPACE_FILES:
        raise ValueError(f"At most {MAX_WORKSPACE_FILES} workspace files; got {len(seen)}.")
    return seen


def _new_team_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid() % 1000:03d}{int(time.time() * 1000) % 1000:03d}"


def _approval_text(title: str, charter: TeamCharter, model: str, workspace_rel: str) -> str:
    from .i18n import _

    lines = [f"• {_('team_approval_coordinator')}: {charter.coordinator.role} ({charter.coordinator.id})"]
    for m in charter.members:
        profile = _("team_approval_profile_draft") if m.metadata.get("tools") == PROFILE_DRAFT else _("team_approval_profile_read")
        lines.append(f"• {m.role} ({m.id}) — {profile}")
    return _(
        "team_approval_question",
        title=title,
        goal=charter.goal,
        consensus=charter.consensus,
        agents="\n".join(lines),
        model=model,
        rounds=charter.max_rounds,
        runs=charter.max_member_runs,
        workspace=workspace_rel,
    )


def _host_member_intro(member: TeamMember, project_path: str, workspace: str, copies: list[str]) -> str:
    drafting = member.metadata.get("tools") == PROFILE_DRAFT
    copied = "\n".join(f"  - {os.path.join(workspace, c)} (copy of {c})" for c in copies) or "  (no copies)"
    text = (
        f"\nThe project directory is: {project_path}\n"
        f"The team's workspace is: {workspace}\nCopies of project files in it:\n{copied}\n"
    )
    if drafting:
        text += (
            "You may write files only inside the team's workspace: draft there, starting from the copies. "
            "You cannot change the project itself; the main agent applies the team's result.\n"
        )
    else:
        text += (
            "Your tools only read: the project, the team's workspace and the web. Where something should "
            "change, describe the change (path, passage, new text) in your contribution.\n"
        )
    text += "Use provider-native tool calls for actions; never write a tool call as text.\n"
    return text


def _member_tools(profile: str) -> list:
    from .tools import get_subagent_tools, get_workspace_action_tools

    tools = list(get_subagent_tools(vision=False))
    if profile == PROFILE_DRAFT:
        by_name = {getattr(t, "name", ""): t for t in get_workspace_action_tools()}
        tools += [by_name[n] for n in ("write_file", "edit_file", "write_content_pos", "replace_content_range")]
    return tools


class _MemberRun:
    """One member assignment: its agent, run inside the member's caller context."""

    def __init__(self, agent, model: str, workspace: str, activity_id: str):
        self.agent, self.model, self.workspace, self.activity_id = agent, model, workspace, activity_id

    async def run(self, input: AgentInput):
        from . import agent_activity
        from .tools import team_member_context

        status = agent_activity.STATUS_FAILED
        try:
            with team_member_context(self.model, self.workspace):
                out = await self.agent.run(input)
            status = agent_activity.STATUS_DONE
            return out
        except asyncio.CancelledError:
            status = agent_activity.STATUS_CANCELLED
            raise
        finally:
            agent_activity.REGISTRY.finish(self.activity_id, status)


def _partial_digest(posts: List[BoardPost], roles: dict) -> str:
    latest = {}
    for p in posts:
        if p.kind == "contribution":
            latest[p.author] = p
    chosen = sorted(latest.values(), key=lambda p: p.id)
    if not chosen:
        return "(No member posted a contribution.)"
    per_post = max(500, PARTIAL_DIGEST_CHARS // len(chosen))
    return Board.render(chosen, roles=roles, max_chars=per_post)


def _report(title: str, team_id: str, charter: TeamCharter, result: TeamResult, team_rel: str,
            copies: list[str], model: str) -> str:
    roles = charter.roles()
    lines = [
        f"[team '{title}' ended: {result.outcome}]",
        f"Consensus reached: {'yes' if result.consensus_reached else 'no'}. "
        f"Result written by the coordinator: {'yes' if result.synthesized else 'no'}.",
        f"Why it ended: {result.stop_reason}",
        f"Rounds: {result.rounds}/{charter.max_rounds}. Member runs: {result.member_runs}/{charter.max_member_runs}. "
        f"Model: {model}.",
        f"Board: {team_rel}/board.md ({len(result.posts)} posts).",
    ]
    if copies:
        lines.append(
            f"Workspace: {team_rel}/work/ holds the team's versions of {', '.join(copies)}. The project "
            "is unchanged: apply what the user wants from them with your own tools, showing the change."
        )
    if result.member_failures:
        shown = result.member_failures[:10]
        more = len(result.member_failures) - len(shown)
        lines.append("Failures inside the team: " + "; ".join(shown) + (f"; and {more} more" if more else ""))
    if result.outcome == OUTCOME_ENDED_EARLY:
        lines.append("The user ended the team early: present its result as partial, and say what is incomplete.")
    lines.append("")
    if result.synthesized:
        lines.append("RESULT (written by the coordinator):")
        lines.append(result.result or "(empty)")
    else:
        if result.result:
            lines.append("The coordinator's last text (not a finished result):")
            lines.append(result.result)
            lines.append("")
        lines.append("PARTIAL RESULT (the latest post of each member, from the board):")
        lines.append(_partial_digest(result.posts, roles))
    return "\n".join(lines)


def _write_json(path: str, data) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# The tool
# ---------------------------------------------------------------------------

def build_team_tools(project) -> list:
    """`start_team`, bound to *project*."""

    @as_tool(
        name="start_team",
        description=(
            "Start a team of agents. ONLY when the user explicitly asks for a team, a group of agents "
            "with roles, a brainstorm among personas, a writer/reviewer loop or a similar topology; "
            "never on your own initiative. The user approves the topology before it runs. A coordinator "
            "(full conversation) dispatches members (fresh context each time, persona + brief + board "
            "excerpt) over a shared board until the consensus rule is met, the limits are spent, or the "
            "user ends the team -- then its result, or its partial result, comes back to you. "
            "coordinator: {id, role, persona}. members: [{id, role, persona, tools}], tools 'read' "
            "(reads the project and the web) or 'draft' (also writes in the team workspace). "
            "workspace_files: project files copied into the workspace for the team to read or draft "
            "on; the project itself never changes -- you apply the result. instructions: extra "
            "guidance for the coordinator (for example, how the rounds should go)."
        ),
    )
    async def start_team(
        title: str,
        goal: str,
        consensus: str,
        coordinator: TeamAgentSpec,
        members: List[TeamMemberSpec],
        max_rounds: int = 6,
        max_member_runs: int = 24,
        workspace_files: Optional[List[str]] = None,
        instructions: str = "",
    ) -> str:
        return await run_team(
            project, title=title, goal=goal, consensus=consensus, coordinator=coordinator,
            members=members, max_rounds=max_rounds, max_member_runs=max_member_runs,
            workspace_files=workspace_files or [], instructions=instructions,
        )

    return [start_team]


async def run_team(project, *, title: str, goal: str, consensus: str, coordinator, members,
                   max_rounds: int = 6, max_member_runs: int = 24, workspace_files=(),
                   instructions: str = "") -> str:
    from . import agent_activity
    from .agent_stdin import print_event, request_user_input, unattended_refusal, unattended_turn, wrap_tool
    from .config import get_project_agent_params
    from .litellm_compat import wrap_agent_litellm_compat
    from .memgpt_runtime import (
        _NATIVE_TOOL_CALL_REMINDER,
        _current_date_instruction,
        _needs_native_tool_call_reminder,
        agent_instructions_blocks,
    )
    from .prompt_profiles import get_profile
    from .token_usage import attach_usage_tracking
    from .config import model_prompt_profile

    mode = str(getattr(project, "mode", "auto") or "auto").strip().lower()
    if mode == "plan":
        return ("[BLOCKED] start_team does not run in plan mode. Describe the team in your plan (roles, "
                "personas, consensus rule, limits, workspace files) and submit it with create_plan; call "
                "start_team after the user approves it. Do not simulate the team meanwhile.")
    if unattended_turn() is not None:
        return unattended_refusal("the team was not started, because nobody can approve it now")

    title = " ".join(str(title or "").split())[:120] or "Team"
    to_dict = lambda x: x.model_dump() if hasattr(x, "model_dump") else x  # noqa: E731
    charter = build_charter(goal, consensus, to_dict(coordinator), [to_dict(m) for m in members or []],
                            max_rounds, max_member_runs)
    project_path = os.path.abspath(getattr(project, "project_path", "") or os.getcwd())
    copies = resolve_workspace_files(project_path, list(workspace_files or []))
    model = team_model_for(project)

    team_id = _new_team_id()
    team_rel = os.path.join(TEAMS_DIR, team_id)
    team_dir = os.path.join(project_path, team_rel)
    workspace = os.path.join(team_dir, "work")

    raw = await request_user_input(
        _approval_text(title, charter, model, os.path.join(team_rel, "work")),
        options=["yes", "no"],
        default="no",
        input_type="confirm",
        agent="chat_orchestrator",
    )
    if str(raw or "").strip().lower() not in ("yes", "y", "s", "sim", "true", "1"):
        return ("[TEAM DECLINED] The user did not approve this team. Do not start it again unless the "
                "user asks; ask what they would change if that is unclear.")

    os.makedirs(workspace, exist_ok=True)
    for rel in copies:
        destination = os.path.join(workspace, rel)
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        shutil.copy2(os.path.join(project_path, rel), destination)
    _write_json(os.path.join(team_dir, "spec.json"), {
        "team_id": team_id, "title": title, "model": model, "workspace_files": copies,
        "instructions": instructions, "charter": charter.model_dump(),
    })

    route, kwargs = _model_route(project, model)
    profile = get_profile(model_prompt_profile(model))
    params = get_project_agent_params("worker")
    reminder = _NATIVE_TOOL_CALL_REMINDER if _needs_native_tool_call_reminder(route) else ""
    coord_activity = f"team:{team_id}/{charter.coordinator.id}"
    board_path = os.path.join(team_dir, "board.jsonl")
    member_runs = {"n": 0}

    def _llm_agent(name: str, system: str, tools: list, **extra) -> LLMAgentBlock:
        agent = LLMAgentBlock(
            name=name,
            user_prompt_prefix=getattr(project, "user_prompt_prefix", ""),
            system_prompt=system,
            model=route,
            tools=tools,
            model_kwargs=dict(kwargs),
            use_shared_router=False,
            loop_detection=params.get("loop_detection", True),
            loop_detection_limit=params.get("loop_detection_limit", 3),
            **extra,
        )
        wrap_agent_litellm_compat(agent)
        attach_usage_tracking(agent)
        object.__setattr__(agent, "model", route)
        object.__setattr__(agent, "model_kargs", dict(kwargs))
        object.__setattr__(agent, "model_kwargs", dict(kwargs))
        return agent

    def coordinator_factory(system_prompt: str, tools: list):
        system = (
            f"{_current_date_instruction()}\n\n{system_prompt}"
            f"\nThe project directory is: {project_path}\nThe team's workspace is: {workspace}\n"
            + (f"Copies of project files in it: {', '.join(copies)}\n" if copies else "")
            + "Use provider-native tool calls for actions; never write a tool call as text.\n"
            + reminder
        )
        agent = _llm_agent(
            f"team_{charter.coordinator.id}", system, [wrap_tool(t) for t in tools],
            max_tool_calls=4 * charter.max_rounds + 20,
            max_iterations=None,
        )
        agent_activity.REGISTRY.register(
            coord_activity, agent_activity.KIND_TEAM_COORDINATOR, label=charter.coordinator.role,
            model=model, parent_id="main", team_id=team_id,
        )
        agent_activity.attach(agent, coord_activity)
        return agent

    def member_factory(member: TeamMember, system_prompt: str, tools: list):
        member_runs["n"] += 1
        profile_name = member.metadata.get("tools", PROFILE_READ)
        member_tools = (
            [wrap_tool(t) for t in _member_tools(profile_name)] + [wrap_tool(t) for t in tools]
        )
        system = (
            f"{_current_date_instruction()}\n\n{system_prompt}"
            + _host_member_intro(member, project_path, workspace, copies)
            + profile["worker_tools_block"](member_tools)
            + agent_instructions_blocks(project_path)
            + reminder
        )
        agent = _llm_agent(
            f"team_{member.id}", system, member_tools,
            max_iterations=params.get("max_iterations", None),
            max_tool_calls=params.get("max_tool_calls", 40),
        )
        activity_id = f"team:{team_id}/{member.id}#{member_runs['n']}"
        agent_activity.REGISTRY.register(
            activity_id, agent_activity.KIND_TEAM_MEMBER, label=member.role, model=model,
            parent_id=coord_activity, team_id=team_id,
        )
        agent_activity.attach(agent, activity_id)
        return _MemberRun(agent, model, workspace, activity_id)

    def on_post(post: BoardPost) -> None:
        with open(board_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(post.model_dump(), ensure_ascii=False) + "\n")
        print_event("team_post", {"team_id": team_id, "post": post.model_dump()})

    def on_round(round_no: int, member_ids: list) -> None:
        print_event("team_round", {"team_id": team_id, "round": round_no,
                                   "max_rounds": charter.max_rounds, "members": member_ids})

    block = CoordinatedTeamBlock(
        name=f"team_{team_id}",
        charter=charter,
        coordinator_factory=coordinator_factory,
        member_factory=member_factory,
        on_post=on_post,
        on_round=on_round,
    )
    with _ACTIVE_LOCK:
        _ACTIVE[team_id] = ActiveTeam(team_id=team_id, title=title, block=block, started_at=time.time())

    agents = [{"id": charter.coordinator.id, "role": charter.coordinator.role, "coordinator": True}]
    agents += [{"id": m.id, "role": m.role, "tools": m.metadata.get("tools", PROFILE_READ)} for m in charter.members]
    print_event("team_started", {
        "team_id": team_id, "title": title, "goal": charter.goal, "consensus": charter.consensus,
        "model": model, "agents": agents, "max_rounds": charter.max_rounds,
        "max_member_runs": charter.max_member_runs, "path": team_rel,
    })

    coordinator_status = agent_activity.STATUS_FAILED
    result: Optional[TeamResult] = None
    try:
        result = await block.run(TeamInput(task=instructions))
        coordinator_status = agent_activity.STATUS_DONE
    except asyncio.CancelledError:
        coordinator_status = agent_activity.STATUS_CANCELLED
        raise
    finally:
        with _ACTIVE_LOCK:
            _ACTIVE.pop(team_id, None)
        agent_activity.REGISTRY.finish(coord_activity, coordinator_status)
        board = block.board
        if board is not None:
            try:
                with open(os.path.join(team_dir, "board.md"), "w", encoding="utf-8") as f:
                    f.write(f"# {title}\n\n" + Board.render(board.posts(), roles=charter.roles()) + "\n")
            except OSError:
                pass
        print_event("team_finished", {
            "team_id": team_id,
            "title": title,
            "outcome": result.outcome if result else ("cancelled" if coordinator_status == agent_activity.STATUS_CANCELLED else "failed"),
            "consensus_reached": bool(result and result.consensus_reached),
            "synthesized": bool(result and result.synthesized),
            "rounds": result.rounds if result else 0,
            "member_runs": result.member_runs if result else 0,
        })

    _write_json(os.path.join(team_dir, "result.json"), result.model_dump(exclude={"posts"}))
    return _report(title, team_id, charter, result, team_rel, copies, model)
