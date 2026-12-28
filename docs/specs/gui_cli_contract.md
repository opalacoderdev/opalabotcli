# GUI ↔ CLI contract (`opalatex_gui` ↔ agent CLIs)

Status: **draft; the `opalabotcli acp` side is implemented except as §3.8 says** (2026-12-23). Experiment, no commitment:
the existing OpalaTex and OpalaBot repositories are not changed by it.

## 1. Goal and roles

Two new products replace, as an experiment, the single desktop + CLI product:

| Repository | Role |
|---|---|
| `opalabotcli` (this repository, cloned from OpalaBot 0.3.0) | The agent, as a terminal CLI in the style of Claude Code, with easy setup of connections and models (OpenRouter, OpenCode Go, other providers). An evolution of OpalaBot's CLI, not a copy: everything that exists only to drive the desktop window is removed. |
| `opalatex_gui` (later) | The productivity interface: editor, LaTeX (Tectonic, SyncTeX, WYSIWYG), PDF, previews, Git, terminal. It has **no built-in agent**: it talks to agent CLIs only through the channels below. Supported CLIs: Claude Code, Antigravity CLI and `opalabotcli`, the last one enabled by default. |

Decisions taken (user, 2026-12-23):

- The GUI talks to agents **only by CLI and MCP**. A headless mode (chat panel) and the terminal coexist.
- The headless protocol is the most robust one the CLIs support in general: **ACP** (Agent Client Protocol).
- The system prompt belongs to the CLI; the GUI contributes through standard channels (§6).
- **Translation and pronunciation are implemented in the GUI by direct access to the appropriate tools** (an LLM for translation, a speech engine for pronunciation), not through a CLI (§8).
- The GUI does not use the CLI's catalog for anything else; it may import a connection from it read-only.
- `opalabotcli` uses its own identifiers during the experiment (§9).

## 2. Channels

| Channel | Direction | Used for | Who speaks it |
|---|---|---|---|
| **ACP over stdio** | GUI → CLI (GUI is the ACP client) | The chat panel; the one-turn actions *Look up* and the inline editor | `opalabotcli` (native), Antigravity (`agy acp`, native), Claude Code (adapter) |
| **Terminal** | user ↔ CLI | The CLI's own interactive mode, in a terminal tab | every CLI |
| **Window MCP server** | CLI → GUI | The agent drives the window (open files, reveal in PDF, compile, read Problems…) | every CLI that is an MCP client |
| **Hooks** | CLI → GUI | Checkpoints around turns of a **terminal** session | Claude Code, Antigravity, `opalabotcli` (to be added, §10) |
| **Plugin / skill** | GUI → CLI | The GUI's knowledge (LaTeX, the window) offered to the agent | Claude Code, Antigravity, `opalabotcli` (Claude-format skills) |

The MCP server, discovery file, token, approval of unsafe calls and hooks are the
mechanism OpalaBot already has for external agents (PROJECT_DESIGN §2.34,
`docs/specs/external_agents.md`); this contract reuses it and adds ACP.

## 3. ACP profile

Baseline: **ACP v1** (stable). v2 is in preview (announced 2026-11-20) and is not
targeted until frozen. Transport: JSON-RPC 2.0 over the CLI's stdin/stdout, one
message per line; stderr is free for logs. Python side: the official SDK
`agent-client-protocol` (PyPI; `agentclientprotocol/python-sdk`).

### 3.1 Initialization

The GUI sends `initialize` with `protocolVersion: 1`, `clientInfo`, and
`clientCapabilities`:

| Capability | Value | Why |
|---|---|---|
| `fs.readTextFile` | `true` | The agent reads the editor's **unsaved** buffer instead of the stale file on disk. |
| `fs.writeTextFile` | `true` | Writes go through the editor, so open tabs follow them. |
| `terminal` | `false` at first | The CLI runs its own commands; showing them in the GUI's terminal is a later step. |

From `agentCapabilities` the GUI reads `loadSession`, `promptCapabilities`
(`image`, `audio`, `embeddedContext`) and `mcpCapabilities`. A capability the
GUI needs and the agent lacks is reported to the user; nothing is silently
dropped (§5).

### 3.2 Sessions

- `session/new { cwd: <project root>, mcpServers: [<window server>] }`. **The
  window MCP server is handed to the agent per session**, as a stdio entry
  (`command: <absolute path of the GUI's mcp command>`, `args: ["mcp",
  "--project", <root>]`). An ACP session therefore needs neither a plugin nor a
  configuration file to reach the window.
- The `systemPrompt` parameter of `session/new` is **not** used by the GUI, even
  when the agent offers it (`sessionCapabilities.systemPrompt`) (§6).
- Reopening a chat: `session/load` when `loadSession` is offered (history is
  replayed as `session/update`), `session/resume` when offered (no replay).
  Otherwise the chat is shown read-only from the GUI's own transcript and a new
  message starts a new session; the GUI says so.

### 3.3 A turn

- `session/prompt { sessionId, prompt: ContentBlock[] }`; the response's
  `stopReason` (`end_turn`, `max_tokens`, `max_turn_requests`, `refusal`,
  `cancelled`) is shown; anything but `end_turn` is visible to the user.
- *Stop* sends the `session/cancel` notification; pending permission requests
  are answered `cancelled`.
- Rendered `session/update` variants: `agent_message_chunk`,
  `agent_thought_chunk` (the Thinking panel), `user_message_chunk` (replay),
  `tool_call` / `tool_call_update` (title, `kind`, `status`, `diff` content,
  `locations` → clickable file:line), `plan`, `available_commands_update` (the
  composer's slash commands), `config_option_update`, `usage_update`. Unknown
  variants are ignored and logged.
- **Checkpoints of an ACP turn are taken by the GUI itself**: it knows the turn's
  boundaries (the `session/prompt` request and its response), so no hook is
  needed. Same `AsyncAgentTurnCheckpoint` labelled with the agent as for
  terminal sessions.

### 3.4 Permissions

`session/request_permission` opens the existing approval modal with the
tool call and the agent's `options` (`allow_once`, `allow_always`,
`reject_once`, `reject_always`). The answer is `{outcome: "selected",
optionId}`; closing the modal or timing out is `reject_once`, never an
implicit allow. Remembered decisions belong to the agent.

### 3.5 Model, mode and prompt profile

No `session/set_model` exists. The model and the prompt profile are **session
config options** (`session/set_config_option`, categories `model` and
`model_config`), shown in the chat toolbar when the agent publishes them.
`opalabotcli` publishes: model, worker model, prompt profile
(`detailed`/`concise`), reasoning effort, permission mode (`auto`/`edit`/`plan`).
Modes (`session/set_mode`) are read only for agents without config options.

### 3.6 Extensions

Custom data uses `_meta` keys and custom methods use `_`-prefixed names under
`com.opalacoder/…`. None is required by this contract; an agent that ignores
them works fully.

### 3.7 Per CLI

| CLI | How ACP is reached | To verify |
|---|---|---|
| `opalabotcli` | `opalabotcli acp` (native, new) | — (built here) |
| Antigravity CLI | `agy acp` (listed by the official headless docs) | version on the user's Windows machine; permission requests in-session; image prompts; `session/load` |
| Claude Code | the `claude-agent-acp` adapter (agentclientprotocol organization) | how it is installed and updated; subscription sign-in through it; image prompts |

### 3.8 What `opalabotcli acp` implements (2026-12-23)

`opalabotcli/acp_agent.py`, over the same engine as the REPL (`agent_stdin.handle_run`).

- **Offered:** `initialize` (`loadSession`, `promptCapabilities.image` and
  `embeddedContext`, `mcpCapabilities.http`, `sessionCapabilities.list`, `delete` and `title`),
  `session/new`, `session/load` (replays the chat's user and assistant
  messages), `session/list` (needs `cwd`), `session/prompt`, `session/cancel`,
  and `session/request_permission` for tool permissions and plan approvals.
- **Renaming and deleting:** `session/set_title` (a draft of ACP) and
  `session/delete` take a session of any project, open or not. The answer to a
  rename has the title as stored, on one line, and the automatic title no longer
  comes. A deletion is final and takes the messages, the working memory and the
  archive of the chat with it, never a file of the project. It is refused while
  the chat runs a turn, here or in another process. A session already gone is a
  success. A monitor that wakes a deleted chat stays, and its next wake-up
  fails saying so.
- **Session = chat.** `cwd` selects the project registered for that folder; a
  folder holding `.opalabotcli/` is imported, any other one gets a new project
  (as `opalabotcli --here`), with the catalog's default model. The session id is
  the chat id.
- **One turn at a time per process.** A `session/prompt` while another turn runs
  is refused with an error that says so; a GUI that needs a look-up turn while
  the chat's turn runs starts a second `opalabotcli acp`.
- **Session MCP servers** (stdio and http) are connected when the session opens,
  and a server that cannot be reached fails `session/new` with the reason. They
  are never written to the user's connector registry, are visible only to their
  session's turns, and their tools follow the session's permission mode.
- **Prompt content:** text; images (attached as the REPL attaches them);
  `resource_link` to a local file (attached: documents extracted, images
  compressed; another link is named in the prompt); embedded text resources
  (quoted with their URI) and blobs (attached). Another block type is an error.
- **Updates sent:** `agent_message_chunk` (answer; the final response adds only
  what the stream did not show; warnings and errors are shown in it, marked),
  `agent_thought_chunk` (reasoning and the engine's notices), `tool_call` /
  `tool_call_update` (id, tool name, kind, status, path locations, result
  preview). A plan approval is a permission request of kind `switch_mode`, with
  the plan as its text.
- **Not answered over ACP v1:** free-text questions (`ask_question`), secret
  prompts and interactive terminal commands. The tool fails at once with the
  reason, so the model goes on without an answer nobody gave.
- **The stdout channel carries only protocol.** Descriptors 0 and 1 are moved to
  private ones at start; descriptor 1 then goes to stderr and 0 to the null
  device, so neither a stray print nor a command the agent runs can reach the
  client's stream (`opalabotcli/acp_stdio.py`).
- **Config options** (`acp_options.py`), returned by `session/new` and
  `session/load`, accepted in their `configOptions`, and changed with
  `session/set_config_option`: `model` (category `model`), `worker_model` and
  `prompt_profile` (`model_config`), `effort` (`thought_level`), `mode`
  (`mode`). `default` clears a per-chat choice. `prompt_profile` is published
  only when the model is in the catalog, and `effort` only when a model of the
  chat reasons. Model, worker model and effort belong to the chat; the mode is
  the project's; the prompt profile is the model's catalog entry, so it changes
  for every chat that uses the model. A change applies from the next turn. The
  mode cannot change while a turn of the project runs (an error says so).
  Session modes (`session/set_mode`) are not published.
- **`config_option_update`, `available_commands_update` and
  `session_info_update`** are sent for every open session when a command, a turn
  or another session changed what the client was last told. After `session/new`
  they always follow its response.
- **Commands.** `available_commands_update` lists the commands, aliases and
  skills of the project. A prompt that is only `/name arguments` runs the
  command and answers with its output, without a model; its yes/no questions are
  `session/request_permission`. A skill is a turn. Commands that open, switch or
  delete chats and projects (`/clear`, `/load`, `/list`, `/delete`,
  `/clear_project_data`, `/exit` and their aliases) are not listed and are
  refused: the client does that with sessions. A command sent with other content
  is refused.
- **Usage.** `usage_update` carries the tokens in the main agent's context and
  the window's size, during the turn and after `session/load`. It is not sent
  while the window's size is unknown, and carries no cost.
- **Title.** After its first answered turn a session is titled by the chat's
  model; the title arrives as `session_info_update`, after the turn's response.
- **Client files** (`text_files.py`). With `fs.readTextFile` / `fs.writeTextFile`,
  the file tools (`read_file`, `read_content_pos`, `diff_files`, `write_file`,
  `edit_file`, `write_content_pos`, `replace_content_range`) use the client for
  the project's files, except `.opalabotcli/` and `.git/`. A client error is the
  tool's error; the disk is never read instead. `search_code`, `find_symbol`,
  `code_outline`, document extraction, commands and the files restored after a
  compaction still see the **saved** files, and a file that exists only as an
  unsaved buffer is not found.
- **Plan.** `plan` carries the agent's task list each time the model updates it
  with `update_task_list` (whole list, status per step; the priority ACP
  requires is always `medium`, since the agent sets none). The tool is the
  `tasks` feature, off by default: `/features +tasks` turns it on for a model.
  The list is not stored, so `session/load` does not replay it.
- **Not yet:** terminals.

## 4. Terminal sessions

Unchanged from OpalaBot §2.34: the agent button opens the CLI in a `main-N`
terminal tab; the window MCP server and the checkpoint hooks come from the
GUI's plugin (Claude Code, Antigravity) or, for `opalabotcli`, from its own
plugin directory (§10). An ACP session and a terminal session are separate
sessions; continuing one in the other is not promised.

## 5. Attachments

The GUI's composer accepts images and files. Rule: an attachment either reaches
the agent in a form it declared it accepts, or the user is told it was not
sent. It is never dropped or converted silently.

| Case | Delivery |
|---|---|
| ACP, image, `promptCapabilities.image` | `image` block (base64, `mimeType`) |
| ACP, image, no image capability | saved under `.opalatex/attachments/<sha256>.<ext>`, sent as `resource_link`; the user is told the agent may not see images |
| ACP, text document, `embeddedContext` | `resource` block with the text |
| ACP, any other file | saved as above, sent as `resource_link` |
| Terminal | saved as above; the GUI types the path into the CLI's input line in that CLI's syntax (Claude Code: `@path`) |
| Fallback for both | the window MCP tool `get_attachment(id)` returning MCP image or text content, announced in the message |

Each CLI gets an adapter that states which rows apply; the table is checked per
CLI before it is enabled.

## 6. System prompt and prompt profiles

The system prompt is the CLI's. The GUI never writes it.

| Layer | Owner | Where |
|---|---|---|
| Identity, base rules, tool contracts | CLI | `opalabotcli`'s system prompt |
| Prompt profile (`detailed`/`concise`) and features, per model | CLI | the catalog, as today (`prompt_profiles.py`) |
| Project and user instructions | user | `AGENTS.md` / `CLAUDE.md` / `GEMINI.md`, the user's own instructions |
| Knowledge of the window and of LaTeX | GUI | the window MCP server's `instructions` (a few lines), its tool descriptions, and a **LaTeX skill** shipped by the GUI's plugin, loaded on demand |

Consequences for `opalabotcli`:

- The chat-orchestrator `SKILL.md` sections about window tools (`open_file`,
  `close_file`, `reveal_in_pdf`, `set_layout`, `get_editor_state`, Problems, the
  main terminal; `prompt_surface.py`) are removed. Their content moves to the
  GUI's MCP `instructions` and LaTeX skill.
- MCP server `instructions` are read from the `initialize` result and placed in
  the prompt, as Claude Code does. Done: they are quoted in the connectors
  section, at most 2,000 characters per server (a cut is marked), as guidance
  for that server's own tools only. The servers of an ACP session, tools and
  instructions, reach every model; the user's registered connectors reach only
  a model with the `connectors` feature.
- Tools of MCP servers count as dynamic features (`feature_tool_names(...,
  dynamic_tool_names)`), so the `concise` profile stays cheap: the long
  guidance lives in the skill, not in the prompt.

## 7. Window MCP server

Catalog: what OpalaBot exposes today (`external_agent_tools.exposed_tools`): the
IDE control tools (`open_file`, `close_file`, `reveal_in_pdf`, `set_layout`,
`get_problems`, `read_terminal`, …), `get_window_state` and `compile_latex`,
plus `get_attachment` (§5). Safe tools run at once; the others are approved in
the window. Discovery file and per-process token as in §2.34. `instructions`
(new): a short text naming the window and pointing to the LaTeX skill.

## 8. Features the GUI runs itself

| Feature | Implementation | CLI involved |
|---|---|---|
| Translate | direct call to the translation model through agenticblocks' `LLMAgentBlock`, plain-text answer (as `translation.py` today) | no |
| Pronounce | agenticblocks' `SpeechSynthesisBlock`: local Piper voices (ONNX) or an OpenAI-speech-compatible service | no |
| Dictation | agenticblocks' transcription block (local Whisper) | no |
| Look up an excerpt, inline editor | a one-turn ACP session on the chosen CLI | yes |

The GUI therefore carries a reduced agenticblocks (LLM, speech and transcription
blocks, MCP server bridge) and every LLM call goes through it. It keeps a small
configuration of its own: one translation model and one speech engine, with
their keys. It may offer to **import** a connection from `opalabotcli`'s catalog
(read-only). With no translation model configured, *Translate* fails and says
where to configure one; it never falls back to another model.

## 9. `opalabotcli` identity and data

- Command and package `opalabotcli`; home `~/.opalabotcli`; project folder
  `.opalabotcli/`; environment prefix `OPALABOTCLI_`. Nothing collides with an
  installed OpalaBot (command, snap name, Windows AppId, Android id).
- `opalabotcli import`: copies the catalog, connections and keys from
  `~/.opalabot`, read-only on the source. Writing a shared home is refused: the
  catalog format will evolve here and must not break OpalaBot desktop.
- `opalabotcli --version --json`: version and the contract version it
  implements, `{"name": "opalabotcli", "version": "0.1.0", "contract": "0.2"}`;
  the GUI checks it at start. This document is contract version 0.2; a change
  a GUI must know about raises it (`opalabotcli.CONTRACT_VERSION`). 0.2 added
  `setup status` and `setup features` (§13).
- The identifiers of OpalaBot can be taken over later, if the experiment is
  adopted.

## 10. What `opalabotcli` must add or remove (gaps found in OpalaBot 0.3.0)

Add:

- `opalabotcli acp`: the ACP agent side (§3), on the same turn engine as the REPL
  (`agent_stdin.handle_run`), mapping its event stream to `session/update` and
  its approval requests to `session/request_permission`.
- Reading MCP server `instructions` (§6). Done.
- Turn hooks in Claude Code's format (`UserPromptSubmit`, `Stop`,
  `SessionEnd`, exec form), so terminal sessions get the GUI's checkpoints. Done.
  `session_id` is the chat's id and there is no `transcript_path`. As in Claude
  Code, an interrupted or failed turn runs no `Stop`: the next
  `UserPromptSubmit` or `SessionEnd` of the session closes it. The first two run
  in ACP turns too, with the ACP session id as `session_id`; a GUI that takes
  those checkpoints itself (§3.3) ignores hooks of its own sessions. `SessionEnd`
  runs in the terminal only, and not when its window is closed or it is killed.
- Plugin directory support (hooks + MCP servers + skills) in the same layout as
  Claude Code's, so the GUI installs one plugin for both. Done:
  `opalabotcli plugin install <folder> [--yes] [--approval mode]`, `plugin list
  --json`, `plugin remove|on|off <name>`. `--yes` is for a GUI that already showed
  the user the commands. The plugin's MCP server starts in the project's folder
  with `CLAUDE_PROJECT_DIR` set, and its tools ask at every call unless the
  approval is `mode`. In an ACP session that was given the same server (same
  command and arguments), the plugin's copy is not started.
- Images and files in the interactive mode (`@path`, pasting an image). Done; a
  path with spaces is written `@"path"`.
- Connection and model setup: a `/connect` wizard listing providers (OpenRouter
  OAuth, OpenCode Go and the others `provider_models.py` can list), building on
  `quickstart.py` and `cli_catalog.py`. Done: `/connect [provider]`.

Remove: `ide_server.py`, `gui_src/`, the window tools and their prompt text,
`ide_control.py`, `external_access.py` and the window MCP server
(`external_mcp.py`, `external_agent_tools.py`, `external_turns.py`,
`agent_clis.py`: they move to the GUI), terminal manager, WebView/Qt shells,
splash, LaTeX compiler and SyncTeX (they move to the GUI), translation and
speech (GUI, §8). Decide case by case: monitors, cloud mirror, mobile app,
Asset Store.

## 11. Distribution

The GUI does not bundle `opalabotcli`. At first run (or when the contract version
does not match) it offers to install or update it into its managed tools folder,
with a pinned compatible version and a checksum, like Tectonic and pandoc
(`external_tools.py`). `opalabotcli` stays installable on its own. **Snap**: the
strict confinement hides host-installed CLIs (§2.34 *Open items*), so a snap of
the GUI must bundle `opalabotcli` or recommend the `.deb`.

## 12. Open items

- Verify §3.7 for Antigravity (on Windows) and Claude Code's adapter.
- Whether Claude Code and `agy` pass MCP image results to the model (fallback of §5).
- Whether `agy` reads MCP server `instructions`.
- One-turn ACP sessions leave saved sessions behind in CLIs that persist them;
  use `session/close`/`session/delete` where offered, and document the rest.
- Monitors stay in `opalabotcli`. Decided 2026-12-23: the cloud mirror and the
  mobile app are removed; the Asset Store (skills and MCP plugins) stays in
  `opalabotcli`.

## 13. Local model at first run

Decided 2026-12-23. **Changed by the user on 2026-12-25, and done in the REPL:** the
benchmark has been run, and the user chooses. The quick start lists the four
measured candidates with no preselection and no recommendation, the current LFM
included with its licence restriction stated (PROJECT_DESIGN §2.20.3). This
replaces the preselection, the benchmark gate and the exclusion of LFM below.
Ollama checks the download's checksums and resumes it, so the data file holds none.
**Done 2026-12-27:** `opalabotcli setup local` (below). **Not done:** the
`llama-server` fallback.

`opalabotcli setup status --json` prints one object: `name`, `version`, `contract`,
`models` (how many the catalog has) and `default_model`, null or `{id, features,
context_window, context_needed}` (the last two null when unknown).
`opalabotcli setup features --model <id> --add read,write --json` adds groups of tools
to a model, keeping the ones it has, and prints `{model: {…}}` in the same shape, or
`{error: {code, message}}` with `unknown_model` or `unknown_feature` and exit status 1.
A GUI offers `read` and `write`, off by default, so that the agent reads unsaved text
and its edits pass through the window.

`opalabotcli setup local --list --json` prints one object and changes nothing:
`models` (`id`, `label`, `download_gb`, `memory_gb`, `licence`,
`restricted_licence`, `thinking`, `images`, `fits_memory`, and `downloaded`, null
while the server is not answering), `machine` (`memory_gb`, `free_disk_gb`, null
when unknown) and `ollama` (`installed`, `running`, `version`, `supported`,
`install_command`, null where `opalabotcli` unpacks Ollama itself). The GUI states a
restricted licence before it starts the download.

`opalabotcli setup local --model <id> --json` prints one object per line, each with
an `event`:

| `event` | Fields |
|---|---|
| `step` | `step` (`install_ollama`, `start_ollama`, `download`), `message` |
| `progress` | `step`, `status`, `completed` and `total` (bytes of the current file) and `percent`, null when unknown |
| `warning` | `code` (`ollama_outdated`), `message` |
| `done` | `model` (the catalog id), `default`, `message` |
| `error` | `code`, `message`; nothing was registered |

It never asks. What the quick start would ask about ends in an `error` whose option
the GUI adds once the user agrees: `ollama_missing` (`--install-ollama`), `low_disk`
(`--ignore-disk`). The other codes are `unknown_model`, `ollama_install_failed`,
`ollama_not_running`, `download_failed` and `cancelled`. The model becomes the
default when there is none; `--default` replaces an existing one. The exit status is
0, 1 on an error, 130 when cancelled, 2 on wrong usage. The GUI cancels by ending
the process (SIGTERM); the next run resumes the model's download.

**Ollama's life.** The CLI starts `ollama serve` detached, since other programs may use it, and
starts it again before a turn that needs it. A window that wants it to end with itself sets
`OPALABOTCLI_OLLAMA_PID_FILE` for the CLI: the process id of a server the CLI starts is written
there, and only then. A server that was already running is never named.

- **Choice, not a fixed model.** The first-run quick start keeps its options
  (local, OpenRouter, OpenCode Go, manual, skip). "Local" opens a short list of
  models, with the one that fits the machine preselected from RAM, GPU and free
  disk, and always a "do not install" entry. Each entry shows the download
  size, the licence and the inputs it takes (text, images). A model that does
  not fit is marked, not hidden. Nothing is downloaded without an explicit yes;
  free space is checked first, and downloads resume.
- **Open licences only among the recommended.** The recommended entries are
  Apache-2.0 or MIT. A model under a restricted licence (for example LFM Open
  License v1.0, with its revenue cap) is not a default, and if listed at all,
  its restriction is stated before the download. The current default,
  `lfm2.5-thinking`, is replaced.
- **The list is data, gated by the benchmark.** The candidates live in a
  versioned data file: Hugging Face repository, quantisation, checksum, minimum
  RAM, licence, and the `scripts/agent_bench` result under the `concise`
  profile. A model enters the list only after passing the benchmark. First
  candidates to measure: Granite 4.0 1B, Qwen3.5 2B, Gemma 4 E2B, against the
  current LFM.
- **Backend.** Ollama is the default (already integrated; GGUF from Hugging
  Face with `hf.co/<repo>:<quant>`). Where Ollama cannot be installed (snap
  confinement, no administrator rights) the quick start offers a
  `llama-server` that `opalabotcli` downloads and runs for the session, and
  says why. It does not switch backends silently.
- **One list for both front-ends.** The CLI owns the list and the
  recommendation. The REPL shows it in the quick start and in `/quickstart`;
  the GUI shows it in its installer through `opalabotcli setup local --list
  --json` and `opalabotcli setup local --model <id>` (JSON progress), since an
  ACP session has no wizard. The GUI's own translation and look-up may use the
  same local model through the catalog instead of downloading a second one.
- **Expectations.** A small model is the free, offline start and a cheap helper
  (chat titles, monitor checks, compaction summaries). The quick start ends by
  pointing at `/connect` for larger work.
