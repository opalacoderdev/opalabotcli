# Plan for `opalatex_gui`

Status: **approved by the user, all six stages done, now in the user's manual tests, in `~/lab/opalatex_gui`** (2026-12-27). The GUI's side of
[gui_cli_contract.md](gui_cli_contract.md), which decides what it is; this file says how to
get there. Based on reading OpalaBot 0.3.0 at `0c07e77` (2026-12-21). OpalaBot and OpalaTex
stay unchanged.

**It is a temporary project** (user, 2026-12-27). If the experiment works well enough, after
many manual tests by the user, it takes the place of OpalaTex. So the name `opalatex_gui` is
not meant to last: no site, installers or public repository are made under it unless the user
asks, and what makes manual testing easy comes first.

## 1. Approach

Copy OpalaBot, connect its window to `opalabotcli acp`, and only then remove the built-in
agent. The application works at every step, and the riskiest part comes first.

- **OpalaBot, not OpalaTex, is the base.** Same interface, but newer: it has everything
  OpalaTex's `gui_src/src` has, 12 files more, and 63 of the shared files differ.
- **What there is:** about 59,000 lines of interface (`gui_src/src`, tests included) and
  71,700 lines of Python, of which `ide_server.py` alone has 8,400 and about 220 endpoints.
- **The window MCP server, discovery file, token, approvals, plugins and turn checkpoints
  exist already** (OpalaBot PROJECT_DESIGN §2.34) and were checked by hand with Claude Code.

## 2. The key decision: an ACP bridge in the backend

The window reads an agent's turn as JSON lines from `POST /api/opalabot/run`, and one
function, `App.jsx` `handleAgentEvent`, handles about 30 event types. `opalabotcli acp`
translates the same engine's events *into* ACP (`AcpEventTranslator`).

So the new module, `acp_client.py`, is the mirror of that translator: it starts the CLI,
speaks ACP and emits the window's **existing** events. The chat panel then changes little,
and Claude Code and Antigravity come through the same bridge later.

| ACP | Event the window already handles |
|---|---|
| `agent_message_chunk` / `agent_thought_chunk` | `stream_chunk` / `thought` |
| `tool_call`, `tool_call_update` | `tool_call`, `tool_result` |
| `usage_update` | `token_usage` |
| `plan` | none today: a small new panel |
| `session/request_permission` | `input_request`, answered by the existing approval dialog |
| response to `session/prompt` | `agent_response`, `agent_finished` |
| `session/cancel` | `cancelled` |

Two consequences:

- `opalabotcli acp` runs one turn at a time per process. The chat has one process; *Look up*
  and the inline editor start a second one.
- The window sends the open file, the selection and the unsaved buffer with every message.
  Over ACP the selection and the current file go as content blocks of the prompt, unsaved
  text is read through `fs/read_text_file`, and the rest is asked for with
  `get_window_state`.

## 3. What stays, moves and goes

**Stays:** the editor (Monaco), WYSIWYG, PDF view, annotations and presentation, SyncTeX,
LaTeX compiler, explorer, Git and Review, terminal, document conversion, translation,
speech, dictation, the window shells (Qt, WebView2), the window MCP server.

**Changes:**

| Today | In the GUI |
|---|---|
| `tools.py` (4,974 lines) serves the window MCP server and `vcs.py` | Only the window tools, `compile_latex`, the approval gate and the project path, in a small module. The rest goes. |
| `snippet_query.py`, `snippet_edit.py` call a model directly | One-turn ACP sessions (contract §8) |
| `ide_control.py` has two channels, one for the built-in agent | Only the window channel |
| `project.py`: projects, chats, history and memory in one database | A small list of projects: folder, name, main file, compile options, Git root, layout. Chats belong to the CLI. |
| `models_store.py`: the whole catalog | Only the translation model and the speech engine |

**Goes, after the bridge works:** `agent_stdin.py`, `memgpt_runtime.py`, teams, subagents,
skills, connectors, monitors, sandbox, compaction, the code index, the REPL (`cli*.py`), and
their dialogs: models, providers, connectors, monitors, Asset Store, user memory, sandbox,
web search, image generation. The user reaches these in the CLI, in a terminal tab or as a
command in the chat (`available_commands_update`).

## 4. What the chat loses, or needs from the CLI

Found by comparing the window's features with contract §3.8. None blocks the first version
except the first row.

| Feature | Over ACP today | Proposal |
|---|---|---|
| Questions from the agent (`ask_question`) | The tool fails | Add ACP elicitation to `opalabotcli`; its library (1.1.0) has the messages. **Check first that the protocol version we target allows it.** |
| Editing a sent message, branching a chat | Not offered | After the first version. The library has fork messages, to be checked |
| Sending a message while a turn runs | Refused | The window keeps the queue and sends it when the turn ends |
| Renaming and deleting chats | Not offered | Add to `opalabotcli`; the library has a delete message |
| Teams panel, live helper panel | Not sent | Drop; helpers appear as tool calls |
| Search across chats | Not offered | After the first version |

## 5. Stages

Each ends with something that runs and is tested.

1. **Repository.** Copy into `~/lab/opalatex_gui`; its own name, command, data folder
   (`~/.opalatex_gui`), environment prefix, project folder and Windows and snap identifiers.
   `bin/tectonic` (57 MB) leaves the tree: the window already downloads Tectonic. Done when
   it opens beside an installed OpalaBot and OpalaTex and shares nothing with them.
2. **Bridge.** `acp_client.py`, tested against a scripted agent and against the real
   `opalabotcli acp` with a stand-in model. Built beside the old agent, behind a setting.
3. **Chat on the bridge.** Messages, thinking, tools, approvals, stop, chats, model and mode
   options, slash commands, images; the window MCP server given to each session; checkpoints
   around each turn; unsaved buffers through `fs/*`.
4. **Removal.** The built-in agent, its dialogs and dependencies, as in section 3.
5. **First run.** Find or install `opalabotcli`, check its contract version, and set up a
   model: `opalabotcli setup local`, or `/connect` in a terminal tab. The model needs the
   CLI's `read` and `write` features, off by default: without them the agent has no file
   tools, so it edits through the shell and never sees an unsaved buffer.
6. **First usable version.** Open a LaTeX project, edit, compile, see the PDF, ask the agent
   for a change, approve it in the window, review it and undo it.

After it: Claude Code and Antigravity in the chat, *Look up* and the inline editor over ACP
(off until then), the LaTeX skill in the plugin, installers, and the `llama-server` fallback.

## 6. Risks

- **`App.jsx` has 7,096 lines and 146 `useState`.** Stage 4 removes from it in small steps,
  each with the interface's tests passing; it is not rewritten.
- **Undo depends on checkpoints.** They move from the engine to the window (contract §3.3).
  A turn that writes outside `fs/*`, with a shell command, must still be covered.
- **Two copies of agenticblocks.** The GUI's is reduced. A fix in one has to be carried to
  the other by hand until it is a package of its own.
- **Platforms.** This machine is WSL. The Windows window and the installers need checking on
  Windows itself.
- **Node.js is not installed here**, and the interface cannot be built or tested without it.

## 7. Decisions (user, 2026-12-27)

1. **Git history:** OpalaBot's is kept (31 MB, and the origin of each line).
2. **Mobile app and cloud mirror:** both left out, as in `opalabotcli`.
3. **Settings of the agent** (models, connectors, monitors): only in the CLI at first; the
   window has no dialogs for them.
4. **Node.js** on the development machine: installed for the user only.
5. **GitHub:** the repository stays local until the first usable version.
