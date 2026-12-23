"""``opalabotcli acp``: the agent served over the Agent Client Protocol (v1).

The client (the OpalaTex GUI, or any ACP client) drives the same engine the
REPL drives, `agent_stdin.handle_run`; this module only translates. The
contract with the GUI is docs/specs/gui_cli_contract.md §3.

* **Session = chat.** ``session/new`` opens the project registered for ``cwd``
  (importing a folder that holds ``.opalabotcli/``, or creating a project there,
  as ``opalabotcli --here`` does) and starts a new chat; the session id is the
  chat id. ``session/load`` reopens a chat and replays its messages;
  ``session/list`` lists the project's chats.
* **One turn at a time per process.** The engine keeps its turn state in
  module globals, so a second ``session/prompt`` while a turn runs is refused
  with an error naming the running session; a client that needs two turns at
  once starts a second ``opalabotcli acp``.
* **Session MCP servers** (``mcpServers``) become in-memory connectors for the
  turns of their session (`connectors.store.use_session_connectors`), connected
  when the session opens; one that cannot connect fails ``session/new`` with
  the reason. Their tools follow the session's permission mode.
* **Questions.** A tool's permission request and a plan approval become
  ``session/request_permission``; closing it or cancelling the turn is a
  refusal. ACP v1 has no free-text question, secret or terminal request, so
  ``ask_question``, an API-key prompt and ``run_interactive_command`` fail at
  once with the reason (`agent_stdin.InputUnavailable`) instead of waiting.
* **Event stream.** The engine's events become ``session/update``
  notifications (`AcpEventTranslator`).
"""

from __future__ import annotations

import asyncio
import base64
import logging
import mimetypes
import os
import re
import sys
import urllib.parse
import uuid
from dataclasses import dataclass, field
from typing import Any

import acp
from acp import schema

from . import __version__
from .i18n import _

_log = logging.getLogger(__name__)

#: How much of a tool's result is shown in the tool call's content.
TOOL_RESULT_PREVIEW_CHARS = 2000

_TOOL_KINDS = (
    (re.compile(r"^(read_file|read_files|list_files|list_dir|get_file|view_file|read_)"), "read"),
    (re.compile(r"^(search|grep|find_|glob)"), "search"),
    (re.compile(r"^(write_|edit_|create_|replace_|append_|insert_|patch_|apply_|rename_|move_|convert_|export_)"), "edit"),
    (re.compile(r"^(delete_|remove_)"), "delete"),
    (re.compile(r"^(run_|execute_)"), "execute"),
    (re.compile(r"^(web_search|fetch_|web_fetch|browse_)"), "fetch"),
    (re.compile(r"^(think|reflect)"), "think"),
)

_PATH_ARGUMENTS = ("path", "file_path", "filename", "target", "destination", "source")


def tool_kind(name: str) -> str:
    for pattern, kind in _TOOL_KINDS:
        if pattern.match(name or ""):
            return kind
    return "other"


_ERROR_CODES = {"invalid_request": -32600, "invalid_params": -32602, "internal_error": -32603}


def _error(kind: str, message: str) -> acp.RequestError:
    """A JSON-RPC error whose message is the reason itself, which the client shows."""
    return acp.RequestError(_ERROR_CODES[kind], message)


def _text(text: str) -> schema.TextContentBlock:
    return schema.TextContentBlock(type="text", text=text)


@dataclass
class AcpSession:
    session_id: str
    project_name: str
    project_path: str
    connectors: list = field(default_factory=list)


class AcpEventTranslator:
    """Turns the engine's event stream for one turn into ``session/update`` calls.

    Installed as ``agent_stdin.event_hook`` (and ``litellm.event_hook``) for the
    turn. The engine calls it synchronously from inside the turn, so each update
    is scheduled on the loop and awaited by `drain` before the turn's response.
    """

    def __init__(self, send, loop: asyncio.AbstractEventLoop) -> None:
        self._send = send
        self._loop = loop
        self._pending: list[asyncio.Future] = []
        self.streamed_text = ""
        self.errors: list[str] = []

    def _emit(self, update) -> None:
        self._pending.append(asyncio.ensure_future(self._send(update), loop=self._loop))

    async def drain(self) -> None:
        while self._pending:
            pending, self._pending = self._pending, []
            for result in await asyncio.gather(*pending, return_exceptions=True):
                if isinstance(result, Exception):
                    _log.warning("A session update could not be sent: %s", result)

    def __call__(self, payload: dict) -> None:
        try:
            self.handle(payload)
        except Exception:
            # Translation must never take the turn down with it.
            _log.exception("Could not translate event %r", payload.get("event"))

    def _message(self, text: str) -> None:
        if text:
            self._emit(schema.AgentMessageChunk(session_update="agent_message_chunk", content=_text(text)))

    def _thought(self, text: str) -> None:
        if text:
            self._emit(schema.AgentThoughtChunk(session_update="agent_thought_chunk", content=_text(text)))

    def handle(self, payload: dict) -> None:
        event = str(payload.get("event") or "")
        if event == "stream_chunk":
            text = str(payload.get("content") or "")
            if not self.streamed_text:
                text = text.lstrip("\n")
            self.streamed_text += text
            self._message(text)
        elif event == "stream_retract":
            # ACP cannot take back text already sent; say what it was instead.
            if str(payload.get("content") or ""):
                self._message(f"\n\n_{_('cli_retracted_reasoning')}_\n\n")
        elif event in ("thought", "reflection"):
            if not payload.get("auxiliary"):
                self._thought(str(payload.get("content") or ""))
        elif event == "tool_call":
            self._tool_call(payload)
        elif event == "tool_result":
            self._tool_result(payload)
        elif event == "agent_response":
            self._agent_response(payload)
        elif event == "warning":
            message = str(payload.get("message") or "").strip()
            if message:
                self._message(f"\n\n> ⚠ {message}\n\n")
        elif event == "error":
            message = str(payload.get("message") or "").strip()
            if message:
                self.errors.append(message)
                self._message(f"\n\n> **Error:** {message}\n\n")
        elif event == "info":
            self._thought(str(payload.get("message") or ""))

    def _tool_call(self, payload: dict) -> None:
        name = str(payload.get("tool") or "?")
        call_id = str(payload.get("call_id") or uuid.uuid4().hex)
        arguments = payload.get("arguments") if isinstance(payload.get("arguments"), dict) else {}
        summary = str(payload.get("summary") or "")
        locations = []
        for key in _PATH_ARGUMENTS:
            value = arguments.get(key)
            if isinstance(value, str) and value:
                locations.append(schema.ToolCallLocation(path=value))
        self._emit(schema.ToolCallStart(
            session_update="tool_call",
            tool_call_id=call_id,
            title=f"{name}({summary})" if summary else name,
            kind=tool_kind(name),
            status="in_progress",
            raw_input=arguments,
            locations=locations or None,
        ))

    def _tool_result(self, payload: dict) -> None:
        call_id = str(payload.get("call_id") or "")
        if not call_id:
            return
        result = str(payload.get("result") or "")
        if len(result) > TOOL_RESULT_PREVIEW_CHARS:
            result = result[:TOOL_RESULT_PREVIEW_CHARS] + "…"
        self._emit(schema.ToolCallProgress(
            session_update="tool_call_update",
            tool_call_id=call_id,
            status="failed" if payload.get("is_error") else "completed",
            content=[schema.ContentToolCallContent(type="content", content=_text(result))] if result else None,
        ))

    def _agent_response(self, payload: dict) -> None:
        """The final answer: only what the stream did not already show (one text channel)."""
        response = str(payload.get("response") or "").strip()
        if not response:
            return
        streamed = self.streamed_text.strip()
        # Compared with the stream as sent (only leading space dropped), so the
        # remainder does not repeat a space the stream already ended with.
        sent = self.streamed_text.lstrip()
        base = sent if response.startswith(sent) else streamed
        if streamed and response.startswith(base):
            remainder = response[len(base):]
            if remainder.strip():
                self.streamed_text += remainder
                self._message(remainder)
            return
        if streamed == response:
            return
        prefix = "\n\n" if streamed else ""
        self.streamed_text += prefix + response
        self._message(prefix + response)


# ─── Prompt content ──────────────────────────────────────────────────────────

def _path_from_uri(uri: str) -> str:
    parsed = urllib.parse.urlparse(uri)
    if parsed.scheme != "file":
        return ""
    path = urllib.parse.unquote(parsed.path)
    if os.name == "nt" and re.match(r"^/[A-Za-z]:", path):
        path = path[1:]
    return path


def prompt_to_turn(blocks: list) -> tuple[str, list[dict]]:
    """``(prompt text, attachments)`` from a ``session/prompt``'s content blocks.

    Text is joined in order. An image becomes an image attachment. A resource
    link to a local file is attached like a file the user attached (documents
    are extracted, images compressed); a link the agent cannot open is named in
    the prompt. An embedded text resource is quoted in the prompt with its URI;
    an embedded binary one is attached. Nothing is dropped silently: a block
    this agent cannot use raises ``acp.RequestError``.
    """
    from .attachments import build_attachment_descriptor

    parts: list[str] = []
    attachments: list[dict] = []
    for block in blocks:
        kind = getattr(block, "type", "")
        if kind == "text":
            parts.append(block.text)
        elif kind == "image":
            mime = block.mime_type or "image/png"
            name = os.path.basename(_path_from_uri(block.uri or "")) or f"image{mimetypes.guess_extension(mime) or ''}"
            attachments.append(build_attachment_descriptor(name, block.data, mime))
        elif kind == "resource_link":
            path = _path_from_uri(block.uri)
            if path and os.path.isfile(path):
                with open(path, "rb") as handle:
                    data = base64.b64encode(handle.read()).decode("ascii")
                mime = block.mime_type or mimetypes.guess_type(path)[0] or ""
                descriptor = build_attachment_descriptor(block.name or os.path.basename(path), data, mime)
                if descriptor.get("type") == "unknown":
                    parts.append(f"[File: {path}]")
                else:
                    attachments.append(descriptor)
            else:
                parts.append(f"[Resource: {block.name or block.uri} <{block.uri}>]")
        elif kind == "resource":
            resource = block.resource
            uri = getattr(resource, "uri", "") or ""
            if getattr(resource, "text", None) is not None:
                parts.append(f"[Content of {uri}]\n{resource.text}\n[End of {uri}]")
            else:
                name = os.path.basename(_path_from_uri(uri)) or "resource"
                attachments.append(build_attachment_descriptor(name, resource.blob, resource.mime_type or ""))
        else:
            raise _error("invalid_params", f"This agent cannot take a '{kind}' content block.")
    return "\n\n".join(part for part in parts if part), attachments


def history_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(part.get("text") or "") for part in content
                       if isinstance(part, dict) and part.get("type") == "text")
    return ""


# ─── Session MCP servers ─────────────────────────────────────────────────────

def _connector_id(name: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9_-]+", "-", (name or "server").lower()).strip("-_") or "server"
    base = ("s-" + base)[:22]
    candidate, counter = base, 1
    while candidate in taken:
        counter += 1
        candidate = f"{base[:20]}-{counter}"
    taken.add(candidate)
    return candidate


def session_connectors(servers: list | None, taken: set[str]) -> list:
    """Connectors for the ``mcpServers`` of ``session/new`` (never stored)."""
    from .connectors import store

    connectors = []
    for server in servers or []:
        connector_id = _connector_id(getattr(server, "name", ""), taken)
        if isinstance(server, schema.McpServerStdio) or getattr(server, "command", None):
            connector = store.Connector(
                id=connector_id, name=server.name or connector_id, transport="stdio",
                command=server.command, args=list(server.args or []),
                env={item.name: item.value for item in (server.env or [])},
                approval="mode",
            )
        elif getattr(server, "type", "") == "http":
            connector = store.Connector(
                id=connector_id, name=server.name or connector_id, transport="http",
                url=server.url, headers={item.name: item.value for item in (server.headers or [])},
                approval="mode",
            )
        else:
            raise _error("invalid_params", f"MCP server '{getattr(server, 'name', '?')}': this agent supports stdio and http servers.")
        try:
            store.validate(connector)
        except store.ConnectorError as exc:
            raise _error("invalid_params", f"MCP server '{connector.name}': {exc}") from exc
        connectors.append(connector)
    return connectors


# ─── The agent ───────────────────────────────────────────────────────────────

class OpalabotAcpAgent:
    """The ACP ``Agent`` over `agent_stdin.handle_run`."""

    def __init__(self, db_path: str | None = None) -> None:
        from .config import DEFAULT_DB_PATH

        self._db_path = db_path or DEFAULT_DB_PATH
        self._conn = None
        self._sessions: dict[str, AcpSession] = {}
        self._running: tuple[str, asyncio.Task] | None = None
        self._client_capabilities = None

    def on_connect(self, conn) -> None:
        self._conn = conn

    def _store(self):
        from .project import ProjectStore

        return ProjectStore(db_path=self._db_path)

    # ── initialize ──────────────────────────────────────────────────────────

    async def initialize(self, protocol_version: int, client_capabilities=None, client_info=None, **_kwargs):
        self._client_capabilities = client_capabilities
        return schema.InitializeResponse(
            protocol_version=acp.PROTOCOL_VERSION,
            agent_capabilities=schema.AgentCapabilities(
                load_session=True,
                prompt_capabilities=schema.PromptCapabilities(image=True, audio=False, embedded_context=True),
                mcp_capabilities=schema.McpCapabilities(http=True, sse=False),
                session_capabilities=schema.SessionCapabilities(list=schema.SessionListCapabilities()),
            ),
            agent_info=schema.Implementation(name="opalabotcli", title="OpalaBot CLI", version=__version__),
            auth_methods=[],
        )

    async def authenticate(self, method_id: str, **_kwargs):
        raise _error("invalid_params", "opalabotcli has no authentication methods.")

    # ── sessions ────────────────────────────────────────────────────────────

    def _project_for(self, cwd: str):
        """The project of *cwd*: registered, imported from its folder, or created there."""
        from .config import project_dir_error
        from .models_store import get_default_model_id, load_models
        from .project import import_project
        from .skills import MANDATORY_SKILLS

        cwd = os.path.abspath(cwd)
        store = self._store()
        registered = store.find_by_path(cwd)
        if registered:
            project = store.load(registered)
            if project is not None:
                return store, project
        if os.path.isdir(os.path.join(cwd, ".opalabotcli")):
            return store, import_project(store, cwd)
        problem = project_dir_error(cwd)
        if problem:
            raise _error("invalid_params", problem)
        name = os.path.basename(cwd.rstrip(os.sep)) or "project"
        base_key = key = name.replace(" ", "_").lower()
        counter = 1
        while store.exists(key):
            key = f"{base_key}_{counter}"
            counter += 1
        model = get_default_model_id()
        if not model:
            ids = [m["id"] for m in load_models() if m.get("id")]
            model = ids[0] if len(ids) == 1 else ""
        from .config import DEFAULT_MODE

        project = store.create(
            name=key, mode=DEFAULT_MODE, model=model, project_name=name,
            project_path=cwd, skills=list(MANDATORY_SKILLS), description="",
        )
        return store, project

    async def _open_connectors(self, connectors: list) -> None:
        from .connectors import store as connector_store
        from .connectors.manager import ConnectorUnavailable, get_manager

        if not connectors:
            return
        with connector_store.use_session_connectors(connectors):
            for connector in connectors:
                try:
                    await get_manager().connect(connector.id, interactive=False)
                except ConnectorUnavailable as exc:
                    raise _error("invalid_params", f"MCP server '{connector.name}' could not be reached: {exc}") from exc

    def _taken_connector_ids(self) -> set[str]:
        from .connectors import store as connector_store

        taken = {connector.id for connector in connector_store.list_connectors()}
        for session in self._sessions.values():
            taken.update(connector.id for connector in session.connectors)
        return taken

    async def new_session(self, cwd: str, mcp_servers=None, **_kwargs):
        store, project = self._project_for(cwd)
        connectors = session_connectors(mcp_servers, self._taken_connector_ids())
        await self._open_connectors(connectors)
        chat_id = str(uuid.uuid4())
        store.create_chat(project.name, chat_id, _("default_chat_name"), auto_title_pending=True)
        self._sessions[chat_id] = AcpSession(chat_id, project.name, project.project_path, connectors)
        return schema.NewSessionResponse(session_id=chat_id)

    async def load_session(self, cwd: str, session_id: str, mcp_servers=None, **_kwargs):
        store, project = self._project_for(cwd)
        if not store.has_chat(project.name, session_id):
            raise _error("invalid_params", f"No session '{session_id}' in the project at {project.project_path}.")
        connectors = session_connectors(mcp_servers, self._taken_connector_ids())
        await self._open_connectors(connectors)
        self._sessions[session_id] = AcpSession(session_id, project.name, project.project_path, connectors)
        loaded = store.load(project.name, chat_id=session_id)
        for message in getattr(loaded, "history", None) or []:
            role = message.get("role")
            text = history_text(message.get("content"))
            if not text:
                continue
            if role == "user":
                update = schema.UserMessageChunk(session_update="user_message_chunk", content=_text(text))
            elif role == "assistant":
                update = schema.AgentMessageChunk(session_update="agent_message_chunk", content=_text(text))
            else:
                continue
            await self._conn.session_update(session_id=session_id, update=update)
        return schema.LoadSessionResponse()

    async def list_sessions(self, cwd: str | None = None, cursor: str | None = None, **_kwargs):
        if not cwd:
            raise _error("invalid_params", "session/list needs the project's cwd here.")
        store, project = self._project_for(cwd)
        sessions = []
        for chat in getattr(project, "chats", None) or []:
            chat_id = str(chat.get("id") or "")
            if chat_id:
                sessions.append(schema.SessionInfo(
                    session_id=chat_id, cwd=project.project_path,
                    title=str(chat.get("name") or "") or None,
                    updated_at=str(chat.get("updated_at") or "") or None,
                ))
        return schema.ListSessionsResponse(sessions=sessions)

    # ── a turn ──────────────────────────────────────────────────────────────

    async def prompt(self, session_id: str, prompt: list, **_kwargs):
        from . import agent_stdin
        from .connectors import store as connector_store
        from .tools import set_project_context

        session = self._sessions.get(session_id)
        if session is None:
            raise _error("invalid_params", f"Unknown session '{session_id}'. Open it with session/new or session/load.")
        if self._running is not None:
            raise _error("invalid_request", (f"This opalabotcli process is already running a turn (session "
                            f"{self._running[0]}). It runs one turn at a time; start another "
                            "`opalabotcli acp` for a second concurrent turn."))
        text, attachments = prompt_to_turn(prompt)
        store = self._store()
        project = store.load(session.project_name, chat_id=session_id)
        if project is None:
            raise _error("invalid_params", f"The project of session '{session_id}' is gone.")
        if not (getattr(project, "active_model", "") or project.model):
            raise _error("invalid_request", "No model is set for this project. Register one with `opalabotcli quickstart` "
                           "or `/models add`, or import OpalaBot's with `opalabotcli import`.")

        loop = asyncio.get_running_loop()

        async def send(update) -> None:
            await self._conn.session_update(session_id=session_id, update=update)

        translator = AcpEventTranslator(send, loop)
        data = {
            "agent": "chat_orchestrator",
            "prompt": text,
            "project_name": project.name,
            "project_path": project.project_path,
            "chat_id": session_id,
            "db": self._db_path,
        }
        if attachments:
            data["attachments"] = attachments

        set_project_context(project, store)
        with connector_store.use_session_connectors(session.connectors), _turn_hooks(
            translator, self._input_transport(session_id)
        ):
            task = asyncio.ensure_future(agent_stdin.handle_run(data))
            self._running = (session_id, task)
            try:
                await asyncio.wait({task})
            finally:
                self._running = None
        await translator.drain()
        if task.cancelled():
            return schema.PromptResponse(stop_reason="cancelled")
        error = task.exception()
        if error is not None:
            raise _error("internal_error", f"The turn failed: {error}")
        return schema.PromptResponse(stop_reason="end_turn")

    async def cancel(self, session_id: str, **_kwargs) -> None:
        running = self._running
        if running is not None and running[0] == session_id and not running[1].done():
            running[1].cancel()

    # ── questions from the turn ─────────────────────────────────────────────

    def _input_transport(self, session_id: str):
        from .agent_stdin import InputUnavailable

        labels = {
            "yes": ("allow_once", "Allow"),
            "always": ("allow_always", "Always allow"),
            "no": ("reject_once", "Reject"),
        }

        async def transport(request: dict) -> str:
            kind = str(request.get("type") or "confirm")
            if kind == "ask":
                raise InputUnavailable(
                    "This session's client cannot answer questions (ACP has no free-text question). "
                    "Decide with a stated assumption, or end the turn and ask in your reply."
                )
            if kind == "secret":
                raise InputUnavailable(
                    "This session's client cannot take a secret. Ask the user to register it with "
                    "`opalabotcli` in a terminal."
                )
            if kind == "interactive_terminal":
                raise InputUnavailable(
                    "This session has no terminal for an interactive command. Run a non-interactive "
                    "form of it, or ask the user to run it."
                )
            options = [str(option) for option in (request.get("options") or ["yes", "no"])]
            unknown = [option for option in options if option not in labels]
            if unknown:
                raise InputUnavailable(f"Cannot show the choices {unknown} as an ACP permission request.")
            call_id = str(request.get("tool_call_id") or uuid.uuid4().hex)
            content = None
            if request.get("markdown_content"):
                content = [schema.ContentToolCallContent(type="content", content=_text(str(request["markdown_content"])))]
            response = await self._conn.request_permission(
                session_id=session_id,
                tool_call=schema.ToolCallUpdate(
                    tool_call_id=call_id, title=str(request.get("prompt") or "").strip() or None,
                    status="pending", content=content,
                ),
                options=[schema.PermissionOption(option_id=option, name=labels[option][1], kind=labels[option][0])
                         for option in options],
            )
            outcome = response.outcome
            if getattr(outcome, "outcome", "") == "selected" and outcome.option_id in options:
                return outcome.option_id
            # Dismissed or cancelled: a refusal, never an implicit yes.
            return "no" if "no" in options else ""

        return transport


class _turn_hooks:
    """Route the engine's events and questions to the ACP client for one turn."""

    def __init__(self, translator: AcpEventTranslator, transport) -> None:
        self._translator = translator
        self._transport = transport

    def __enter__(self):
        import litellm

        from . import agent_stdin, cli_render

        self._saved = (agent_stdin.event_hook, getattr(litellm, "event_hook", None))
        agent_stdin.event_hook = self._translator
        litellm.event_hook = self._translator
        agent_stdin.set_input_transport(self._transport)
        # Background commands run as they do in the terminal: a process of this
        # session, with its output in a log file under the project.
        agent_stdin.set_background_command_runner(cli_render.terminal_background_command)
        # The client renders Markdown, like the desktop chat: not the terminal surface.
        agent_stdin.set_reply_surface(None)
        return self

    def __exit__(self, *_exc) -> None:
        import litellm

        from . import agent_stdin

        agent_stdin.event_hook, litellm.event_hook = self._saved
        agent_stdin.set_input_transport(None)
        agent_stdin.set_background_command_runner(None)


async def serve(db_path: str | None = None) -> None:
    """Serve one client on this process's stdin/stdout until it disconnects."""
    from .acp_stdio import isolate_protocol_channel, open_protocol_streams
    from acp.core import DEFAULT_STDIO_BUFFER_LIMIT_BYTES

    protocol_in, protocol_out = isolate_protocol_channel()
    writer, reader = await open_protocol_streams(protocol_in, protocol_out, limit=DEFAULT_STDIO_BUFFER_LIMIT_BYTES)
    await acp.run_agent(OpalabotAcpAgent(db_path), writer, reader)


def main(argv: list[str]) -> int:
    """``opalabotcli acp [--db PATH]``."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="opalabotcli acp",
        description="Serve the agent over the Agent Client Protocol on stdin/stdout (for a GUI or editor).",
    )
    parser.add_argument("--db", default=None, help="The project database (default: the data folder's sessions.db)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    try:
        asyncio.run(serve(args.db))
    except KeyboardInterrupt:
        return 130
    return 0
