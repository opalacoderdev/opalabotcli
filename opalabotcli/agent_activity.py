"""The live state of every agent working in the current turn (PROJECT_DESIGN 2.35).

One registry per turn: the main agent, the helpers it calls (`run_skill`), its
subagents (`run_agent`) and the coordinator and members of a team
(`start_team`). Each entry says what kind of agent it is, what it is doing now
and how much it has done. Every change is published as an ``agent_activity``
event; ``snapshot()`` answers a window that reconnects in the middle of a turn
(``GET /api/agents/activity``).

What an agent is doing is described from the tool it runs and the target of
that tool (a path, a query, a URL), never from content it writes and never by
asking a model to summarise: the step shown is the step that happened. The
backend sends codes (``step.code`` is the tool name, ``status`` a fixed value)
and the front-ends word them in the user's language.

Attribution follows the agent, not a global: each agent's callbacks carry its
own id (`attach`), so agents running at the same time never overwrite each
other's state.
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Optional

KIND_MAIN = "main"
KIND_HELPER = "helper"
KIND_SUBAGENT = "subagent"
KIND_TEAM_COORDINATOR = "team_coordinator"
KIND_TEAM_MEMBER = "team_member"
KINDS = (KIND_MAIN, KIND_HELPER, KIND_SUBAGENT, KIND_TEAM_COORDINATOR, KIND_TEAM_MEMBER)

STATUS_STARTING = "starting"
STATUS_THINKING = "thinking"
STATUS_WAITING_PROVIDER = "waiting_provider"
STATUS_RUNNING_TOOL = "running_tool"
STATUS_WAITING = "waiting"  # waiting for agents it started (a coordinator during a dispatch)
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"
TERMINAL_STATUSES = (STATUS_DONE, STATUS_FAILED, STATUS_CANCELLED)

ACTIVITY_EVENT = "agent_activity"

_TARGET_MAX = 80
_NOTE_MAX = 160

#: Argument names that say what a tool acts on, by preference. Content
#: arguments (`content`, `new_text`, `plan_content`, `brief`...) are never read.
_TARGET_KEYS = (
    "path", "file_path", "filepath", "target_file", "paths", "files", "file",
    "query", "pattern", "symbol", "url", "skill_name", "name", "description",
    "label", "command", "title", "view", "board_view",
)


def _clip(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def describe_step(tool: str, arguments: Any) -> dict:
    """``{"code": tool, "target": ...}`` for a tool call, from its target only."""
    args: Any = arguments
    if isinstance(arguments, str):
        try:
            args = json.loads(arguments) if arguments.strip() else {}
        except ValueError:
            args = {}
    step = {"code": str(tool or "")}
    if not isinstance(args, dict):
        return step
    if tool == "dispatch":
        members = [a.get("member") for a in args.get("assignments") or [] if isinstance(a, dict)]
        members = [str(m) for m in members if m]
        if members:
            step["target"] = _clip(", ".join(members), _TARGET_MAX)
        return step
    for key in _TARGET_KEYS:
        value = args.get(key)
        if value in (None, "", [], {}):
            continue
        if isinstance(value, (list, tuple)):
            value = ", ".join(str(v) for v in value[:5]) + (" …" if len(value) > 5 else "")
        elif isinstance(value, dict):
            continue
        step["target"] = _clip(value, _TARGET_MAX)
        break
    for start_key, end_key in (("start_line", "end_line"), ("start", "end"), ("offset", "limit")):
        if args.get(start_key) is not None:
            end = args.get(end_key)
            step["range"] = f"{args[start_key]}" + (f"–{end}" if end is not None else "")
            break
    return step


@dataclass
class AgentActivity:
    id: str
    kind: str
    label: str = ""
    model: str = ""
    parent_id: str = ""
    team_id: str = ""
    status: str = STATUS_STARTING
    step: dict = field(default_factory=dict)
    note: str = ""
    steps: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    started_at: float = field(default_factory=time.time)
    ended_at: Optional[float] = None


class AgentActivityRegistry:
    """Thread-safe store of the turn's agents; *emit* publishes each change."""

    def __init__(self, emit: Optional[Callable[[str, dict], Any]] = None):
        self._agents: dict[str, AgentActivity] = {}
        self._order: list[str] = []
        self._lock = threading.Lock()
        self._emit = emit

    def set_emitter(self, emit: Optional[Callable[[str, dict], Any]]) -> None:
        self._emit = emit

    # -- lifecycle ----------------------------------------------------------

    def reset(self) -> None:
        with self._lock:
            self._agents.clear()
            self._order.clear()
        self._publish({"op": "reset"})

    def register(self, agent_id: str, kind: str, *, label: str = "", model: str = "",
                 parent_id: str = "", team_id: str = "") -> AgentActivity:
        if kind not in KINDS:
            raise ValueError(f"Unknown agent kind {kind!r}; expected one of {KINDS}.")
        entry = AgentActivity(id=agent_id, kind=kind, label=label, model=model,
                              parent_id=parent_id, team_id=team_id)
        with self._lock:
            if agent_id not in self._agents:
                self._order.append(agent_id)
            self._agents[agent_id] = entry
        self._upsert(entry)
        return entry

    def finish(self, agent_id: str, status: str = STATUS_DONE) -> None:
        if status not in TERMINAL_STATUSES:
            raise ValueError(f"{status!r} is not a terminal status.")
        self._change(agent_id, status=status, step={}, ended_at=time.time(), only_if_running=True)

    def end_turn(self, status_for_running: str = STATUS_CANCELLED) -> dict:
        """Close every agent still running and return the turn's summary."""
        with self._lock:
            running = [a.id for a in self._agents.values() if a.status not in TERMINAL_STATUSES]
        for agent_id in running:
            self.finish(agent_id, status_for_running)
        summary = self.summary()
        self._publish({"op": "turn_ended", "summary": summary})
        return summary

    # -- what an agent is doing ---------------------------------------------

    def iteration(self, agent_id: str) -> None:
        with self._lock:
            entry = self._agents.get(agent_id)
            if entry is None or entry.status in TERMINAL_STATUSES:
                return
            entry.steps += 1
            if entry.status != STATUS_RUNNING_TOOL:
                entry.status = STATUS_THINKING
                entry.step = {}
            snapshot = AgentActivity(**asdict(entry))
        self._upsert(snapshot)

    def tool_start(self, agent_id: str, tool: str, arguments: Any) -> None:
        with self._lock:
            entry = self._agents.get(agent_id)
            if entry is None or entry.status in TERMINAL_STATUSES:
                return
            entry.tool_calls += 1
            entry.status = STATUS_RUNNING_TOOL
            entry.step = describe_step(tool, arguments)
            snapshot = AgentActivity(**asdict(entry))
        self._upsert(snapshot)

    def tool_end(self, agent_id: str, ok: bool) -> None:
        with self._lock:
            entry = self._agents.get(agent_id)
            if entry is None or entry.status in TERMINAL_STATUSES:
                return
            if not ok:
                entry.tool_errors += 1
            entry.status = STATUS_THINKING
            entry.step = {}
            snapshot = AgentActivity(**asdict(entry))
        self._upsert(snapshot)

    def provider_wait(self, agent_id: str, waiting: bool) -> None:
        with self._lock:
            entry = self._agents.get(agent_id)
            if entry is None or entry.status in TERMINAL_STATUSES:
                return
            if waiting:
                entry.status = STATUS_WAITING_PROVIDER
            elif entry.status == STATUS_WAITING_PROVIDER:
                entry.status = STATUS_THINKING
            snapshot = AgentActivity(**asdict(entry))
        self._upsert(snapshot)

    def set_status(self, agent_id: str, status: str, step: Optional[dict] = None) -> None:
        self._change(agent_id, status=status, step=step if step is not None else {}, only_if_running=True)

    def set_note(self, agent_id: str, text: str) -> None:
        """The last line of what the agent said while working, clipped."""
        lines = [line for line in str(text or "").strip().splitlines() if line.strip()]
        if not lines:
            return
        self._change(agent_id, note=_clip(lines[-1], _NOTE_MAX), only_if_running=True)

    # -- reading ------------------------------------------------------------

    def get(self, agent_id: str) -> Optional[dict]:
        with self._lock:
            entry = self._agents.get(agent_id)
            return asdict(entry) if entry else None

    def snapshot(self) -> list[dict]:
        with self._lock:
            return [asdict(self._agents[i]) for i in self._order]

    def summary(self) -> dict:
        """Counts by kind and by final status."""
        by_kind: dict[str, int] = {}
        by_status: dict[str, int] = {}
        for entry in self.snapshot():
            by_kind[entry["kind"]] = by_kind.get(entry["kind"], 0) + 1
            by_status[entry["status"]] = by_status.get(entry["status"], 0) + 1
        return {"by_kind": by_kind, "by_status": by_status, "total": sum(by_kind.values())}

    # -- internals ----------------------------------------------------------

    def _change(self, agent_id: str, *, only_if_running: bool = False, **fields) -> None:
        with self._lock:
            entry = self._agents.get(agent_id)
            if entry is None:
                return
            if only_if_running and entry.status in TERMINAL_STATUSES:
                return
            for name, value in fields.items():
                setattr(entry, name, value)
            snapshot = AgentActivity(**asdict(entry))
        self._upsert(snapshot)

    def _upsert(self, entry: AgentActivity) -> None:
        self._publish({"op": "upsert", "agent_state": asdict(entry)})

    def _publish(self, payload: dict) -> None:
        if self._emit is not None:
            self._emit(ACTIVITY_EVENT, payload)


def _default_emit(event: str, payload: dict) -> None:
    from .agent_stdin import print_event

    print_event(event, payload)


#: The registry of the turn running in this process.
REGISTRY = AgentActivityRegistry(emit=_default_emit)

_ids_lock = threading.Lock()
_id_counters: dict[str, int] = {}


def next_id(prefix: str) -> str:
    """A process-unique id such as ``helper:3``."""
    with _ids_lock:
        _id_counters[prefix] = _id_counters.get(prefix, 0) + 1
        return f"{prefix}:{_id_counters[prefix]}"


def _chain(previous: Optional[Callable], extra: Callable) -> Callable:
    """A callback that runs *previous* (sync or async) and then *extra*.

    The result remembers *previous*, so attaching again (the main agent is the
    same object turn after turn) replaces the earlier attachment instead of
    stacking a second one on top of it.
    """
    import inspect

    if previous is None:
        def only(*args):
            extra(*args)

        chained_fn: Callable = only
    elif inspect.iscoroutinefunction(previous):
        async def chained_async(*args):
            await previous(*args)
            extra(*args)

        chained_fn = chained_async
    else:
        def chained(*args):
            result = previous(*args)
            extra(*args)
            return result

        chained_fn = chained
    chained_fn._activity_previous = previous  # type: ignore[attr-defined]
    return chained_fn


def _unattached(callback: Optional[Callable]) -> Optional[Callable]:
    """*callback* without any activity attachment wrapped around it."""
    while callback is not None and hasattr(callback, "_activity_previous"):
        callback = callback._activity_previous
    return callback


def attach(agent: Any, agent_id: str, registry: Optional[AgentActivityRegistry] = None) -> None:
    """Report *agent*'s steps, tool calls and provider waits under *agent_id*.

    Chains onto callbacks already set, so it can be called after a host bound
    its own; callbacks set after it replace it.
    """
    reg = registry or REGISTRY

    def on_iteration(_step, messages):
        reg.iteration(agent_id)
        last = messages[-1] if messages else {}
        if isinstance(last, dict) and last.get("role") == "assistant" and last.get("content"):
            reg.set_note(agent_id, str(last.get("content")))

    def on_tool_start(event):
        reg.tool_start(agent_id, event.tool, event.arguments)

    def on_tool_end(event):
        reg.tool_end(agent_id, bool(event.ok))

    def on_response_wait(wait):
        reg.provider_wait(agent_id, bool(getattr(wait, "waiting", False)))

    for name, extra in (
        ("on_iteration", on_iteration),
        ("on_tool_start", on_tool_start),
        ("on_tool_end", on_tool_end),
        ("on_response_wait", on_response_wait),
    ):
        if hasattr(agent, name):
            object.__setattr__(agent, name, _chain(_unattached(getattr(agent, name)), extra))
