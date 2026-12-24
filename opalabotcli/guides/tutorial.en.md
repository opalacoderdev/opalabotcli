# OpalaBot — Quick usage guide

Welcome to **OpalaBot**, a free AI agent that works inside your projects: it reads
and edits files, runs commands, searches the web, writes code and documents, and keeps
watch with background monitors. Everything runs on your machine, and the AI runs either
on a local Ollama model or on a provider you configure with your own API key. There is
no account, no billing, and no cloud service owned by OpalaBot.

This chat is your tutorial. Pick a question from the menu below and I will answer it
right away — no model needs to be configured for that. Once you have registered a
model, you can also just type your own questions here: I keep this whole guide in
memory for this conversation.

## overview :: How does OpalaBot work?

OpalaBot has three parts working together:

1. **The AI agent** — a chat orchestrator that reads and edits your files, runs
   commands, searches the web, generates office documents (.docx, .pptx), asks
   interactive clarifying questions, follows skills from the **Asset Store** for
   specialised tasks, and hands auxiliary jobs (long reads, log condensing, web
   research) to helper agents.
2. **The workspace** — a source editor with a file explorer, terminal and Git, plus
   previews for Markdown, HTML and PDF, and a rich-text mode. The window's layout (IDE,
   Studio, Study, CLI, Chat…) is chosen in the selector at the right end of the status bar,
   next to the buttons that show and hide the workspace files, the terminal and the
   chat. In the **CLI layout** the terminal fills the window.
3. **Document tools** — LaTeX projects get a PDF preview side by side, SyncTeX to jump
   between the PDF and the `.tex` line that produced it, a model-based WYSIWYG mode,
   and local compilation with Tectonic, which needs no system-wide LaTeX installation.

OpalaBot also has a kind of **"self-awareness"**: the assistant sees its own configuration
(which providers and models are registered, which model this chat runs on) and can
reconfigure it when you ask, in plain language. Ask "register model X on my provider Y"
or "use model Z in this chat" and it does it itself, with your approval. See the topic
*Can OpalaBot configure itself?*

The usual workflow is:

- create or import a project (a project is one folder);
- register a provider connection and a model in Settings (or ask the assistant to
  register them), then select the model in the chat toolbar;
- ask the assistant for what you need in the chat, or install skills/templates from the
  **Asset Store**;
- compile and inspect the PDF;
- review the assistant's changes in **Review** mode before keeping them.

The assistant runs in one of three **modes**, selectable in the chat toolbar. A new
project starts in **auto**:

- **auto** — full autonomy; it executes tools without asking at each step;
- **plan** — it may not modify anything; it gathers context and proposes a structured plan
  for you to approve first;
- **edit** — it edits files directly, but asks for confirmation before running terminal
  commands.

## self-config :: Can OpalaBot configure itself?

Yes. OpalaBot has a kind of **"self-awareness"**: the assistant knows how it is configured
and can change that configuration when you ask. There is no need to find the right form in
Settings or to memorise commands: just say what you want, for example:

- "Register DeepSeek V4.1 Flash on my OpenCode Go connection."
- "Create an OpenAI connection and register gpt-4o-mini."
- "Use glm-5.3 as the main model of this chat."
- "Make qwen3:32b the helpers' model for the whole project."
- "Raise gemma4's context window to 65000 tokens."
- "Remove model X from the catalog."
- "Connect the GitHub MCP server." / "Add the Notion connector." / "Turn off the Fetch connector."

### What the assistant can do

- **Read** the catalog: the provider connections (it only sees *whether* an API key is
  set, never the key), the registered models with their settings, the global default
  model, and the models this chat uses (main, worker and team), saying where each choice
  comes from.
- **Register, edit and remove provider connections**: label, provider (the LiteLLM slug,
  such as `openai`, `anthropic`, `openrouter`, `ollama`) and base URL. A service compatible
  with the OpenAI API uses `provider=openai` with its own base URL.
- **Ask for your API key** for a connection, or replace it (see below how).
- **Register, edit and remove catalog models**: name, context window (`num_ctx`),
  reasoning support, prompt profile, helper policy, temperature and the other fields of
  the topic *Orchestrator, worker, and model capabilities*.
- **Switch the model in use**: the main one (the assistant itself), the worker (the
  helpers) or the team's, for **this chat** only or as the **project default**.

- **Set up MCP connectors** (when the **Connector setup (MCP)** feature is on for the model):
  list the connectors and the ready-made ones, add a ready-made or a custom server (a URL,
  or a local command), connect it, choose which of its tools the assistant may use, turn it
  off or remove it. Tokens and other secrets are asked in the same password field as API
  keys. The assistant cannot change a connector's **approval policy** (always ask / follow
  the mode) or point an existing connector at another server: those stay with you, in the
  Connectors panel. A connector it adds always asks before each call. A new connector's tools
  reach the assistant from your next message. See *How do I connect external services (MCP
  connectors)?*

A connection that still has models is not removed: the assistant removes the models first,
if you ask.

### When the assistant says a feature is off

What the assistant can do is chosen **per model**, in **Edit Models → Features…** (see *What
are the prompt profiles…*). If you ask for something its model has no tool for — say
connecting a server while **Connector setup (MCP)** is off — a model on the **Detailed**
profile does not improvise: it tells you which feature that needs and how to turn it on. In
the terminal that is
`/models set <model id> prompt_features=<groups, comma-separated>` (list every group you want,
the ones already on too). Turn it on, send the request again, and it works. The **Concise**
profile does not send this hint, so with it you may have to check **Features…** yourself.

### Your API key never passes through the assistant

When a connection needs a key, OpalaBot opens a **password field** for you alone (in the
terminal, what you type is not shown). The key goes straight to the catalog on your
machine: it does not appear in the chat or its history, it is not logged, and it is **not
sent to the AI model's provider**. The assistant only learns whether you gave a key.

So **never paste an API key in the chat**: what you type in the chat goes to the AI
model. If the assistant asks for the key in the conversation, refuse and ask it to use the
password field.

### You approve every change

The catalog is shared by every project and holds credentials, so **every change asks for
your confirmation, even in auto mode**. The question describes the exact change (for
example the model name, the connection and the fields), and you answer *yes*, *no* or
*always* (with *always*, the assistant stops asking for that same kind of change). Reading
the catalog asks nothing.

An unknown or mistyped field is refused before any question, instead of becoming a setting
that does nothing.

### What about plan mode?

In **plan** mode nothing changes. The assistant puts the changes in the plan it proposes;
once you approve the plan, it carries them out, still asking you to confirm each one. For
it to act directly, use **auto** mode (a new project's default) or **edit**.

### When the change applies

- A model switch applies **from your next message**: the answer in progress finishes on
  the current model.
- A model chosen **for this chat** applies only there. A model chosen as the **project
  default** applies to the chats that did not pick their own: if this chat has one, the
  assistant tells you that it still wins here.
- The model pickers in the window refresh by themselves after each change.

### Good to know

- The assistant needs the **model name exactly as the provider spells it**. If it does not
  know it, it can search the web; check the name on the provider's page when in doubt.
- It does not create accounts or obtain API keys: that is up to you, on the provider's
  site.
- Only the main assistant has this power. Helpers, team members and external agents
  (Claude Code, Antigravity) do not change the catalog.
- Everything the assistant does here you can also do by hand, in Settings (see *How do I
  register a provider and a model?*) or with the `/providers` and `/models` commands.

## installation :: Which systems are supported, and how do I install OpalaBot?

OpalaBot supports **Ubuntu 24.04**, **Ubuntu 26.04** and **Windows 11**. The installer
needs no administrator privileges and installs into your user profile.

**Ubuntu** (x86_64/amd64, with `curl`): open a terminal and run

```bash
curl -fsSL https://raw.githubusercontent.com/opalacoderdev/opalabot/main/install.sh -o opalabot-install.sh
bash opalabot-install.sh
```

It downloads the Linux release into `~/.local/share/OpalaBot` and creates a desktop
launcher and the command `~/.local/bin/opalabot`. If `curl` is missing, install it
first with `sudo apt update && sudo apt install curl`.

**Debian, Ubuntu 22.04+ or Linux Mint 21+ (`.deb` package)**: download
`opalabot_<version>_amd64.deb` from the
[GitHub Releases](https://github.com/opalacoderdev/opalabot/releases/latest) page and
install it with

```bash
sudo apt install ./opalabot_*_amd64.deb
```

The package installs system-wide (it asks for your password through `sudo`) and adds
OpalaBot to the applications menu and the command `opalabot`.

**Snap package**: OpalaBot also exists as a snap, but the snap's confinement limits what
the integrated terminal can reach. In particular **external agents** (Claude Code,
Antigravity CLI connected to OpalaBot, see *How do I use Claude Code or Antigravity CLI
with OpalaBot?*) may not work there. If you want them, use the `.deb` package or the
installer above.

**Windows 11**: open PowerShell and run

```powershell
irm https://raw.githubusercontent.com/opalacoderdev/opalabot/main/install.ps1 | iex
```

The application goes under `%LOCALAPPDATA%\OpalaBot`, with shortcuts on the Desktop and
in the Start menu.

OpalaBot runs with your normal user permissions, so its integrated terminal and the
assistant's commands see the same programs as your system terminal. Administrative
commands still require your authorization through `sudo`.

## uninstall :: How do I uninstall OpalaBot?

Close OpalaBot first. On Ubuntu, the installation provides:

```bash
opalabot-uninstall
```

This removes the application and preserves global settings, chats, caches,
credentials, and all project directories. Use `opalabot-uninstall --purge` only
when you also want to delete the global application data; the command shows the
exact directory and asks for confirmation. Project directories are never removed.

If you installed the `.deb` package, remove it with `sudo apt remove opalabot`; your
data and projects are kept as well.

On Windows, use **Settings > Apps > Installed apps > OpalaBot** or the
**Uninstall OpalaBot** shortcut in the Start menu.

## projects :: How do I create and configure a project?

A project is a folder on your disk plus the metadata OpalaBot stores for it (selected
models, mode, chats, memory, shadow Git checkpoints).

- **New project** — the "New Project" dialog asks for a name, a parent folder, and
  optionally an initial model. Only one project per folder is allowed.
- **Import project** — point OpalaBot at an existing folder that already contains your
  `.tex` sources.

Two things surprise new users, and both are deliberate:

- **A project starts with no model configured.** OpalaBot never picks a model for you.
  Until you select one, the assistant refuses to run and tells you to choose a model —
  it does not quietly fall back to some default.
- **Selecting no model is a valid state.** You can clear the selection in Project
  Settings and return to an unconfigured project.

Projects store references to models by catalog ID (`<provider>/<name>`). Global
credentials (API keys and base URLs) belong to the global model catalog, so rotating an
API key in Settings updates every project automatically without re-entering credentials.

## project-settings :: What are all the project settings and parameters?

Project settings are edited through the Project Settings dialog (gear icon in the
sidebar) and are organised into four tabs:

### 1. General Tab (`geral`)

- **Internal ID & Display Name** — `Internal ID` is the permanent database key; `Display
  Name` is the title shown in the interface.
- **Project Path & Main File** — the absolute folder on disk and the entrypoint `.tex`
  file used as the root for compilation (e.g. `main.tex`).
- **LaTeX Compile on Save** — choose between `Disabled`, `Partial` (fast chapter/file
  compilation), or `Full` (recompiles the entire document on every save).
- **User Git Root** — optional custom path to an external Git repository if your source
  control root is located outside the project folder.
- **Mode** — `auto`, `plan`, or `edit`.
- **Description** — optional project summary provided to the assistant as high-level
  context.
- **Share Core Memory** — when checked, all chats in this project share a single
  persistent core memory. When unchecked, each chat maintains its own independent memory.
- **Force Vision** — forces multimodal/image payloads to be sent to both orchestrator and
  worker models, even when provider capability autodetection is conservative.
- **Load Contextual Skills** — button that scans the project directory for custom
  `.opalabotcli/skills` and registers them into the project.

### 2. Orchestrator & Worker Tabs

A project configures separate models and runtime settings for the **Orchestrator** (the
conversational agent) and the **Worker** (the model of the helpers that `run_skill` spawns).
The Worker tab also holds the **Team Model**, the model every agent of a team runs on
(experimental; empty means the worker model — see *How do I create a team of agents?*).
Both tabs offer:

- **Model Selection & Hardware Monitor** — select from registered models. Real-time GPU
  VRAM and system RAM indicators show model suitability (green = fits comfortably, yellow
  = may be slow, red = risks VRAM overflow).
- **Sampling & LiteLLM Parameters**:
  - `temperature` (0.0 to 2.0) — controls creativity vs determinism.
  - `max_tokens` — maximum output tokens per completion.
  - `num_ctx` — context window size in tokens. **Crucial for local models!**
  - `seed` — integer for deterministic sampling.
  - `top_p`, `top_k`, `min_p`, `frequency_penalty`, `presence_penalty`, `repetition_penalty`.
  - `reasoning_effort` — (`none`, `low`, `medium`, `high`, `xhigh`) for reasoning models
    supporting effort scaling (e.g. o1, o3, Gemini, Claude).
  - `thinking` — enables chain-of-thought reasoning tokens (for Ollama, automatically
    remaps to `ollama_chat/` for streaming reasoning).
  - `stream` — enables real-time token streaming.
- **Agent Runtime Parameters**:
  - `max_heartbeats` — maximum consecutive tool iterations per turn. Used only when the
    chat composer's **Effort / Budget** selector is on **Custom**; Low, Medium and High
    send their own budget (20, 50, 100) with each turn. When the budget runs out, the
    agent is asked once more for its answer, with no further tool calls allowed.
  - `max_context_tokens` — context budget ceiling before summarization.
  - `eviction_threshold` — fraction of context (default `0.85`) at which older turns are
    condensed into a running summary.
  - `memory_pressure_threshold` — threshold for aggressive memory compaction.
  - `loop_detection` & `loop_detection_limit` (default `3`) — tracks identical tool calls
    with identical arguments and blocks repeats before execution, breaking infinite loops.
  - **`empty_response_reasoning_fallback`** (*Use Thinking When the Response Is Empty*) —
    when enabled, if a reasoning model puts its entire answer into the reasoning/thinking
    channel and leaves the visible response channel empty, OpalaBot publishes the
    reasoning content as the final answer instead of failing or spending extra turns
    asking the model to repeat itself.
  - `max_idle_heartbeats` — how many times in a row the model may call `new_heartbeat`
    (keep the turn open without acting) before OpalaBot asks it for the answer outright.
  - `debug` — enables verbose agent execution logs.
  - Worker-specific limits: `max_iterations` and `max_tool_calls`.

### 3. Prompt Prefix Tab (`prefixo`)

- **User Prompt Prefix (`user_prompt_prefix`)** — optional custom instructions
  prepended to the first user message of every chat completion (for example, preferred
  language, formatting guidelines, project personas). It shapes the assistant's behavior
  without altering persisted conversation history or consuming core memory space.

## providers :: How do I register a provider and a model?

Registration is a **two-step catalog**, so you type your credentials once and reuse
them for every model that shares them.

**Step 1 — register a provider connection** (Settings → Edit Models → Manage
Connections → Add):

- **Label** — a name for you, e.g. "OpenRouter (personal)".
- **Provider** — the LiteLLM provider slug: `ollama`, `openai`, `gemini`,
  `anthropic`, `mistral`, `groq`, `together_ai`, `openrouter`, …
- **API key** — your own key. It stays on your machine.
- **API base URL** — only when the provider needs one. Examples: local Ollama uses
  `http://localhost:11434/v1`; Ollama Cloud uses `https://ollama.com`; OpenRouter uses
  `https://openrouter.ai/api/v1`.

**Step 2 — register a model against that connection** (Settings → Edit Models → Add):

- **Name** — the model name exactly as the provider spells it, e.g.
  `qwen2.5-coder:7b`, `gpt-5.5`, `gemini-2.5-pro`.
- **Connection** — pick the connection you created; the credentials come from it.
- **Capabilities** — see the "models" topic below.

The model then appears in the catalog with the id `<provider>/<name>`. That id is what
projects store, and it never changes when you edit the connection's credentials — so
rotating an API key does not break any project.

Three useful shortcuts:

- **Ask the assistant** — "register model X on connection Y" works too; see *Can
  OpalaBot configure itself?*
- **Import local Ollama models** — one button in Edit Models queries your running
  Ollama at `http://127.0.0.1:11434/api/tags` and registers everything it finds.
- **Deleting a connection that still has models is refused.** That is intentional: a
  project must never point at a model whose credentials cannot be resolved.

## models :: Orchestrator, worker, and model capabilities

A project uses **two model roles**:

- **Orchestrator** — the main agent, the model you talk to in the chat. It does your
  task: it plans, reads, makes **every** change to your files, runs commands, and writes
  the final answers. Give it your best model.
- **Worker** — the model of the **helpers**: ephemeral agents (`run_skill`) that do an
  auxiliary job for the main agent — reading or summarising a long document, extracting
  parts of a file, condensing a log, researching the web — and return what they found.
  Helpers never change your files. Their jobs are narrow, so a smaller/faster model is
  fine and saves tokens. A helper skill can also name its own model; the chat shows each
  helper's model, and whether it can see images, to the main agent.

Skills come in the same two kinds. Most skills are instructions the main agent loads
(`load_skill`) and carries out itself; a skill marked `role: helper` runs as a helper.

**Which model runs, and where it comes from.** The chat's model is resolved in this
order: the model chosen for the **chat** (toolbar), else the **project's** default model
(Project Settings), else the **global default** marked in the model catalog (Edit
Models). Everything that works for the chat uses that same model: the web search, image
analysis, translating or looking up a selection, editing an excerpt, refining a prompt,
chat titles, subagents and teams. Helpers use the worker model, which falls back to the
chat's.

Only when none of those three names a model does OpalaBot read an `agents.yaml` file
(the project's, then the one in the OpalaBot data folder) or the `OPALABOTCLI_MODEL`
environment variable. That is a last resort meant mostly for the terminal, and it is
never silent: the chat and the terminal show a warning naming the model and the file it
came from. There is **no built-in model**: if nothing is configured anywhere, the
feature stops with a message telling you where to choose one.

When you register a model in the catalog you can declare capabilities:

- **`supports_thinking`** — the model accepts a thinking/reasoning parameter. OpalaBot
  only sends `think` when this is enabled. Thinking is on by default for the
  orchestrator and off by default for workers, because a worker stuck in a reasoning
  loop blocks a tool call; the orchestrator's reasoning is visible and useful to you.
  For an `ollama/` model with thinking enabled, OpalaBot switches to `ollama_chat/`
  internally so reasoning can stream natively.
- **Tool support** — not a setting: it belongs to the model as installed. The agent acts
  through tools, and Ollama refuses its requests with `does not support tools` when it finds
  no tool support in the model. OpalaBot asks Ollama when you register a model and warns you.
  To check one yourself, run `ollama show <model>`: `tools` must appear under *Capabilities*.
  A model without it can still be used to talk, with every item in **Features…** cleared and
  outside plan mode. If `ollama show` fails with an error, that Ollama cannot read the model
  file (some heavily quantized models need a modified llama.cpp) and the model will not run
  there at all: serve it with the program its page asks for and register that server as an
  OpenAI-compatible connection.
- **`requires_single_system_message`** — some chat templates reject a request with more
  than one `system` message, with the error `system message must be at the beginning`.
  It depends on the model, not on the server: it shows up both on Ollama-served models
  (seen with qwen3.8) and on the same families served over an OpenAI-compatible endpoint
  (vLLM/NIM). Enable this flag for such a model and OpalaBot merges all system messages
  into one leading message for it — and only for it, whatever the provider.
- **Features** (`prompt_features`, the **Features…** button) — what the main agent can do
  with this model. The dialog lists the groups — web search, memory, read and search files,
  write and edit files, run commands, LaTeX, Office documents, images, skills and helpers,
  subagents and teams, IDE control, monitors, connectors, model catalog, ask you — the tools
  of each and roughly how many tokens it adds to every request. Each group brings its tools
  and the prompt text that describes them, and nothing else. **A new model starts with web
  search, commands, LaTeX and asking you**; add the rest as you need it. With no feature the
  model only chats, like `ollama run` (plan mode still offers `create_plan`).
- **Prompt profile** (`prompt_profile`: `detailed` or `concise`) — how much the model is
  told about each selected feature. **Detailed** sends each one's full guidance: when to
  use each tool, the pitfalls to avoid, examples; with every feature selected it is the
  prompt large models have always received. **Concise** sends one line per feature and lets
  the tools describe themselves, for small or local models. See the minimum window just
  below, and the pros and cons of each in *What are the prompt profiles, and which one
  should I use?*

  Models registered before this version were converted without losing any tool: those on
  the Full profile became Detailed with every feature; Light, Concise with every feature;
  Tiny, Concise with web, memory, read, write, commands and ask; À la carte, Concise with
  the same selection (one that had "Documents and LaTeX" got both LaTeX and Office
  documents).
- **Auxiliary work** (`direct` or `delegate`) — how much auxiliary work this model, **when
  it is the orchestrator**, hands to helpers. On `direct` it reads and searches itself and
  calls a helper only for a job too big for its own context. On `delegate` it sends
  reading, summarising, extracting, log condensing and web research to helpers by default,
  and keeps its own context for your task. Under both, the orchestrator makes every change
  itself.
- **`force_vision`** (a model parameter) — declares that a model accepts images when
  LiteLLM does not know it (a local llava or Qwen-VL, for instance). It decides whether a
  helper running on that model is offered image work.
- **`num_ctx`** — optional catalog-level context window override for this model.

Prompt profile and auxiliary work are **two independent settings**: the first says how
much text the model reads, the second where the reading and research happen. Any
combination is valid (auxiliary work only applies with the skills and helpers feature).

### Minimum context window

Every agent request carries the prompt and the tool declarations before any message of
yours. That part has a fixed size, which grows with the features and the profile, and the
model's `num_ctx` has to hold it with room to spare for the conversation:

| Selection | Fixed request size (approx.) | Minimum `num_ctx` |
| --- | --- | --- |
| No feature (chat only) | a few dozen tokens (Concise), ~1.5k (Detailed) | **4096** |
| Default (web, commands, LaTeX, ask), Concise | ~3k tokens | **8192** |
| Default, Detailed | ~6k tokens | **16384** |
| All, Concise | ~16k tokens | **32768** |
| All, Detailed | ~23k tokens | **32768** |

The features dialog and the model form show the exact minimum of the selection.

⚠️ **Below the minimum, the agent does not work properly.** Ollama cuts the request from
the **front** — exactly the instructions and the tools — and the model answers without
knowing what it can do; other providers refuse the request. The model form in **Edit
Models** shows the minimum and warns when the window is below it, and the models list
marks such models with a ⚠. Note that "Auto" for a local Ollama is 8192: with many
features, set `num_ctx` explicitly or choose fewer. Active skills, monitors and connectors
add to the fixed size.

On a machine without a GPU the model reads the prompt at a few hundred tokens per second:
~20k tokens take **minutes** before the first word, on every agent step, while a ~3k
request starts answering in seconds. That is why the same model feels fast in `ollama run`
(which sends only your message) and slow in OpalaBot with every feature.

### Which combination to use

A new model defaults to Detailed + the default features + `direct`. Tune it according to
the project's two models:

| Your setup | Profile and features | Auxiliary work |
| --- | --- | --- |
| Small local model running on the CPU | Concise, few features | — |
| A model only for conversation | Either profile, no feature | — |
| Small local model everywhere (orchestrator and worker), with a GPU | Concise, the ones you use | `direct` |
| Large model as orchestrator, small one as worker | Detailed, with skills and helpers | `delegate` |
| Large model in both roles (cloud) | Detailed, the ones you use | `direct` |

Why each row:

- **Local on the CPU → Concise, few features.** Reading a prompt of tens of thousands of
  tokens on every step dominates everything; with a few tools and one line per feature,
  the model starts answering in seconds and still does what you chose.
- **Small everywhere → short prompt, direct.** A small model follows a short prompt
  better, and delegating here only swaps one small model for another: you pay an extra
  round-trip plus a helper that starts with no memory at all, and gain no capability.
- **Large + small → Detailed, delegate.** This is where helpers pay off. The large
  model keeps its context — the expensive one, and the one you want to last across the
  conversation — for your task, while the bulk reading and research run on the small
  model's tokens. The large model still makes every change.
- **Large everywhere → Detailed, direct.** Context is plentiful and quality is not the
  bottleneck; fewer round-trips means faster answers.

Since the orchestrator makes every change, a small orchestrator with a large worker no
longer moves editing to the stronger model: put the stronger model in the orchestrator.
`delegate` costs one extra model call per auxiliary job; if answers feel slow, this is the
first setting to reconsider.

You'll find auxiliary work in **Edit Models**, in the model form right below the prompt profile, and
as a column in the models list.

## prompt-profiles :: What are the prompt profiles, and which one should I use?

Every model in the catalog has a **prompt profile**: **Detailed** or **Concise**. It
decides **how much the agent is told** about the features you selected for that model,
never **what it can do**. The tools are the same under both: a feature you selected is
available whichever profile you choose, and one you did not select is absent from both.
The rules the agent follows are also the same; only how long the explanation is changes.

You choose it in **Edit Models**: in the model form, the **Prompt profile** row has the two
buttons, next to **Features…**. The assistant can change it for you too, and so can the
terminal (`prompt_profile`, see *How do I register a model and a provider from the
terminal?*). A new model starts on **Detailed**.

### What each profile sends

**Detailed** sends, for each selected feature, its full guidance: when to reach for each
tool and when not to, the pitfalls to avoid (prefer editing to rewriting a file, compile
before reporting LaTeX work, never guess line numbers…) and examples. It also sends the
full instructions of the current mode (plan, edit, auto) and the full rule for web search.
With every feature selected it is the prompt large models have always received.

**Concise** sends **one line per selected feature** and lets each tool describe itself
through its own declaration, which the model receives under both profiles. The mode
instructions are short as well.

The choice is **per model**, so each role follows its own model's profile: a large
orchestrator on Detailed can call helpers that run on a small model on Concise, in the same
turn. A helper on Concise also gets the short version of a helper skill when the skill
ships one.

### Detailed: pros and cons

✅ **Pros**

- The agent picks the right tool more often and follows the rules more reliably, because
  it has been told when and why to use each one, not only how.
- Fewer wasted steps: fewer calls with wrong arguments, fewer retries, fewer edits that
  overwrite a whole file.
- Gets the most out of large models, which take full advantage of the extra guidance.

❌ **Cons**

- A larger prompt on **every** request (with the default features about 6k tokens against
  about 3k on Concise; with all features about 23k against about 16k).
- Needs a larger context window: **16384** with the default features, where Concise works
  with **8192**.
- Slower and costlier: each agent step reads the whole prompt again. On a hosted model it
  costs more input tokens; on a local model it delays every answer.

### Concise: pros and cons

✅ **Pros**

- A much smaller prompt, which fits in smaller context windows and leaves more room for the
  conversation and your files.
- Much faster on local models: on a machine without a GPU, reading ~20k tokens takes
  **minutes** before the first word, on every step, while ~3k starts answering in seconds.
- Cheaper per request on paid providers.
- Small models often follow a short prompt better than a long one they cannot hold in
  attention.

❌ **Cons**

- Less guidance: a smaller model may misuse a tool, call one with the wrong arguments,
  forget a step (compiling after a LaTeX change, for instance) or skip a rule it was told
  only in one line.
- A large model gives up part of its quality for a saving it rarely needs.

### Which one to use

| Your model | Profile |
| --- | --- |
| Large hosted model (Claude, GPT, Gemini, large open models in the cloud) | **Detailed** |
| Local model with a GPU and room in the context window | **Detailed** if it fits the minimum window, otherwise **Concise** |
| Small local model, or any model on the CPU | **Concise**, with few features |
| Helper (worker) model running small jobs | **Concise** is usually enough |

Signs you should **switch to Concise** (or select fewer features): the model form or the
models list warns that the context window is below the minimum (⚠); the first word takes a
long time on every step; Ollama logs `truncating input prompt`; the agent behaves as if it
did not know its tools, which is what happens when the instructions are cut from the front.

Signs you should **switch to Detailed**: the agent calls the wrong tool, repeats calls with
invalid arguments, rewrites whole files instead of editing them, or forgets to compile —
and the model's window holds the Detailed minimum.

Profile and features add up: the most effective saving on a slow machine is **Concise and
only the features you use**. The table of minimum windows is in *Orchestrator, worker, and
model capabilities*, and the features dialog and the model form show the exact minimum of
your selection.

## settings :: Which settings should I use?

**Context window (`num_ctx`)** — this is the single most important setting for local
models. The number you set is the real cap, regardless of what the model advertises: a
"128K model" runs at whatever `num_ctx` your project sets. Size it against your VRAM
(see the local-models topic), and **never below the minimum of the model's profile and
features**, which the form in Edit Models shows (see the models topic).
The chat's context indicator measures against this value,
shows how much of the window is consumed, and reports the tokens the provider actually
charged, not an estimate.

**Mode** — start in **auto** for everyday work. Use **plan** when you want to review
what the assistant intends to do before it touches anything, and **edit** for quick,
targeted fixes.

**Streaming** — leave it on. You see the answer as it is produced, and you can
interrupt a run that is going the wrong way.

**Loop-detection limit** — default `3`. When the assistant repeats the same tool call
with the same arguments this many times, the repeat is blocked before it executes and
the model is told to change its approach. Lower it if a small local model tends to spin;
raise it only if you have a legitimate repetitive workflow.

**Eviction threshold** — default `0.85`. Older turns start being summarised out of the
working context once the window is 85% full, rather than waiting for it to overflow.

**Thinking & Reasoning Fallback** — leave thinking off unless the model's documentation
confirms support. If you use a reasoning model locally (such as DeepSeek-R1 or Qwen
thinking variants) and find that it sometimes leaves the response blank, enable
`empty_response_reasoning_fallback` in Project Settings.

**Skills** — activate only what you need. Every active skill adds its description to the
system prompt, which costs context on every single turn.

### Global IDE Settings (gear icon in the bottom-left ActivityBar)

- **Appearance & Editor** — UI scaling, light/dark theme, editor font sizes, tab size,
  word wrap, and minimap.
- **External Tools** — one-click installer and status checker for Tectonic and Pandoc.
- **Productivity & Media**:
  - Target language for selection translation.
  - Text-to-speech voice selection (in-process Piper voice models or OpenAI TTS).
  - Voice dictation via local Whisper models.
  - Image generation model and output directory settings (`generate_image`).
- **Docker Sandbox (Experimental)** — execute agent shell commands and scripts inside
  an isolated Docker container instead of the host machine. Because it is **experimental**,
  it is disabled by default.

## asset-store :: How do the Asset Store, skills, and templates work?

The **Asset Store** (Store icon in the ActivityBar) is your hub for extending OpalaBot
with reusable skills and LaTeX document templates.

### 1. Skills (`Skills` tab)

Skills are markdown instruction packages (with optional scripts) that teach the AI
specialised capabilities.

- **Catalog sub-tab** — browse and install skills from the repository into your
  project (`<project>/.opalabotcli/skills/<name>/`).
- **Active in project sub-tab** — toggle skills on or off for the current project.
- **Local copies and updates** — when a project-local skill is installed, it shadows any
  bundled version of the same name. If the catalog version is updated, the Asset Store
  detects the drift and shows an **"Update local copy"** button. If you want to revert to
  the built-in version, click **"Restore bundled"**.
- **Skills that need other skills** — some skills load others while they work. Installing
  one also installs and activates the skills it needs (a copy you already have is left
  as it is).
- **Two ways a skill runs** — the agent picks a skill by itself when your request fits
  its description, or you run it by typing **`/name`** in the chat, followed by what it
  should work on (`/grill-with-docs my plan`). Typing `/` lists the commands and, marked
  **skill**, the skills you can run. Some skills run only that way: they never appear to
  the agent until you type them. See the engineering skills topic below.

### 2. LaTeX Templates (`LaTeX templates` tab)

Templates provide complete starting document structures (articles, theses, books,
beamer presentations, CVs).

- **One-click installation** — templates unpack directly at your project root.
- **Conflict detection & safety** — if any template file already exists in your project,
  OpalaBot detects the conflict, warns you, lists the conflicting files, and asks for
  explicit confirmation before overwriting anything.

## skill-pack :: How do I use the engineering skills (grill-with-docs, tdd, code-review…)?

The Asset Store carries a pack of 26 skills for planning and building software, adapted
from Matt Pocock's MIT-licensed skills. They take you from an idea to tested, reviewed
code in small, deliberate steps.

### Installing

- **In the window:** Asset Store → Skills → Catalog → install the skill. The skills it
  needs come with it, and all of them are activated in the project.
- **In the terminal:** `/load_asset skill grill-with-docs` installs it and what it needs;
  then activate each one with `/addskill` (here: `grilling`, `domain-modeling`,
  `grill-with-docs`).

Installed skills live in `<project>/.opalabotcli/skills/`. `/skills` lists them.

### Running a skill

Type `/` in the chat, pick the skill, and write after its name what it should work on:

```
/grill-with-docs I want to export chats to PDF
```

The line you typed stays in the chat; the agent receives the skill's instructions with
your text. Some skills (the ones that *orchestrate* a flow, like `grill-with-docs`,
`to-spec` or `implement`) run **only** when you type them. Others (`tdd`, `code-review`,
`diagnosing-bugs`, `prototype`, `research`…) can also be picked by the agent itself
when your request fits, and the flows above load them along the way.

If you are not sure which one fits, run **`/which-skill what you want to do`**: it
points you to the flow and tells you which skills are still missing.

### The main flow: idea → shipped code

1. **`/grill-with-docs <idea>`** — an interview in rounds. Each round lists numbered
   questions with a recommended answer (➡️); answer them all at once ("1 yes, 2 no,
   prefer X"). The agent looks up facts in the code and on the web by itself and asks
   you only for decisions. Along the way it records the project's terms in
   `GLOSSARY.md` and offers to record hard-to-reverse decisions as ADRs in `docs/adr/`.
   It ends when no question is left, and confirms with you before acting.
2. **`/to-spec`** — turns the conversation into a spec (no new questions).
3. **`/to-tickets`** — splits it into small tickets, each saying which ones block it.
4. **`/implement`** — builds the work test-first (`tdd`) and closes with a two-axis
   review (`code-review`: the project's standards, and the spec), then commits.
5. **`/retro`** — afterwards, suggests improvements to the agent's environment
   (checks, `AGENTS.md`, coding standards).

Keep steps 1–3 in **one chat**, so the spec and tickets build on the same thinking.
Before the first `/to-spec`, run **`/setup-engineering-skills`** once: it asks where
tickets live (GitHub, GitLab or local files under `.scratch/`) and writes that down in
`docs/agents/` and in `AGENTS.md`.

### The other skills

- **Interviews:** `/grill-me` (the same interview, writing no files), `grilling` (the
  interview routine the others use), `/to-questionnaire` (a questionnaire for someone
  who knows what you don't), `/wait-what` (re-explain the last message plainly).
- **Building and fixing:** `tdd`, `diagnosing-bugs` (hard bugs: builds a reproduction
  that fails first, then fixes with a regression test), `code-review`, `prototype`
  (throwaway code that answers a design question), `pr` (the shape of a pull request
  description), `wizard` (a script that walks *you* through steps only a person can
  do, such as creating API keys).
- **Planning big work:** `/wayfinder` (a map of decision tickets for work too big for
  one session), `/triage` (sort incoming issues and write briefs an agent can act on),
  `/improve-codebase-architecture` (a visual report of refactoring opportunities).
- **Knowledge:** `research` (reads primary sources in the background and saves a cited
  note), `domain-modeling` (the glossary and ADRs), `codebase-design` (vocabulary for
  designing modules), `/teach` (learn a topic over several sessions), `/handoff` (a
  summary for another session or agent), `writing-for-agents` (how to write skills and
  `AGENTS.md`).

### Good to know

- **`AGENTS.md`** at the project root is read by the agent on every turn: put the
  project's standing instructions there (how to run the tests, conventions).
- Several skills start **subagents**: helper agents that only read (files, Git, the
  web) and report back, several at a time. They never change your files; the activity
  log shows them as `subagent:…`.
- When a flow says to start fresh, open a **new chat** (New Chat in the chat panel,
  `/clear` as in Claude Code, or `/chat new <name>`); the earlier chats are kept. Do
  **not** use `/clear_project_data`: it erases every chat of the project.
- If a skill answers "installed but not active", activate it with `/addskill <name>` or
  in the Asset Store's *Active in project* tab.

## local-models :: Tips for local models (Ollama)

Running locally is free and private, and it works well when you respect the limits.

- **Ollama 0.30.5 or newer.** Older builds do not support tool calls properly, and
  tool calls are how the assistant reads and edits your files.
- **Choose a model that actually supports tool calling.** A model without it can chat
  but cannot do anything in your project. Qwen2.5-Coder and similar tool-capable
  families are the safe choice.
- **Size `num_ctx` against your VRAM, not against ambition.** A context that does not
  fit in VRAM spills to system RAM and the model becomes unusably slow. Rough starting
  points: ~8 GB VRAM → a 7B model at 8K–16K context; ~12–16 GB → a 7B–14B model at
  16K–32K; less than 6 GB → a 3B model, and treat it as a way to try the interface
  rather than to do real work.
- ⚠️ **Respect the model's minimum window.** With every feature it needs `num_ctx` ≥
  32768; below the minimum, Ollama cuts the instructions and tools off the front of the
  request. If your VRAM (or RAM) only fits 8K–16K, use the Concise profile and few features
  (the Concise default asks for 8192).
- **Without a GPU, or with a model of a few billion parameters, use the Concise profile with
  few features.** On the CPU a prompt with ~50 tools takes minutes to read on every step;
  the Concise default is a ~3k-token request that answers in seconds — close to what you
  see in `ollama run`.
- **With small models in both roles and a GPU, use the Concise profile and `direct` writes.** The
  short prompt is easier to follow, and delegating between two small models adds a
  round-trip without adding capability. If the orchestrator is a large model and the
  worker a small one, the recommendation flips to Detailed + `delegate`. See the table in
  the models topic.
- **Use a smaller worker model than the orchestrator.** Workers are tool executors;
  they do not need the reasoning quality you want in the chat.
- **Keep thinking off for workers.** A local reasoning model given a complex input can
  loop for a very long time inside a tool call.
- **Enable `empty_response_reasoning_fallback`** if your local reasoning model writes
  its output into the thinking channel instead of the response channel.
- **Keep the active skill set small.** Each one costs context on every turn.
- **Be realistic.** Small local models are excellent for short edits, formatting, and
  learning the interface. They struggle with long documents, large data, and
  multi-step refactors — which is what the cloud models topic is about.

## local-skills :: Which skills suit small local models?

Skills are markdown instruction files that teach the assistant a specialised job. Most
are instructions the assistant loads and follows itself; a few (`log-table-condenser`,
`staged-reader`, `elementary-ops`, `web-search`) are helpers it hands an auxiliary job to
with `run_skill`, which spawns a fresh, stateless agent that returns what it found.
For a small local model, prefer skills that turn a big job into a **script** instead of
into a long conversation:

- **`command-line`** — the workhorse. Terminal commands, build scripts, Python
  snippets, bulk file operations. When a job is large, a small model does far better
  writing a ten-line Python script and running it than reasoning over the data itself.
- **`log-table-condenser`** — for large logs and tables (`.jsonl`, `.csv`, `.tsv`,
  `.log`). It streams and condenses the file instead of loading it into the context
  window. Use it whenever a data file is bigger than a few hundred lines.
- **`latex-assistant`** — explains compiler errors and generates LaTeX fragments and
  mathematics. Short, well-bounded prompts, which is exactly what small models handle
  well.

Seeing what you have open takes no skill at all: the assistant already reads your open
tabs, the focused file, and the selected text through the native `get_editor_state` tool.
Say "this file" or "the selected text" and it will know what you mean.

Rules of thumb for small models:

- activate two or three skills, not all of them;
- prefer surgical edits (`search_code` → `read_content_pos` →
  `edit_file` or `replace_content_range`) over asking for a whole rewritten file — long tool-call JSON
  gets truncated by output limits;
- if the same skill fails twice in a row, stop and change the approach; OpalaBot
  detects that and will tell the assistant to stop redelegating.

## tools-features :: What tools and features are available (documents, web search, questions)?

Beyond basic LaTeX file editing, OpalaBot includes powerful built-in tools and capabilities:

- **Native Document Exporters (`create_docx_file`, `create_pptx_file`)** — the assistant
  can generate formatted Microsoft Word (`.docx`) and PowerPoint (`.pptx`) presentations
  natively, complete with styled headings, tables, bullet lists, and embedded images.
- **Live Web Search** — the assistant can search the web in real-time to look up CTAN
  package documentation, LaTeX error solutions, bibtex citations, or library syntax.
  The built-in search engine (and the fallback used when the metasearch is blocked)
  runs on the **chat's model**: chat, then project, then the catalog's global default
  (see *Orchestrator, worker, and model capabilities*).
- **Human-in-the-Loop Clarifications (`ask_question`)** — when the assistant needs
  clarification, preference choices, or column selections, it triggers an interactive
  modal (`AskModal`) in the UI, letting you pick options or write in responses without
  breaking the flow.
- **Safe Confirmations** — potentially destructive actions and plan executions prompt a
  clean confirmation modal before proceeding.
- **Surgical Text Editing** — `search_code`, `read_content_pos`, `edit_file`,
  `replace_content_range` and `write_content_pos` allow the AI to locate and modify precise
  passages without reading or rewriting huge files. `edit_file` finds the passage by its exact
  text, so earlier edits cannot shift it. The last three only edit a file that already exists; a
  new file is always created with `write_file`.
- **Attachments & Multimodal Input** — drag and drop images, PDFs, text, or data files
  into the chat. OpalaBot automatically extracts text from documents or forwards images to
  vision-capable models.
- **AI Image Generation (`generate_image`)** — generate figures, diagrams, and illustrations
  directly into your project folder from text descriptions.
- **Selection Snippet Actions** — highlight any passage in the PDF or preview to
  translate it, pronounce it aloud, or look it up with an instant AI explanation card.
- **Voice Dictation** — dictate prompts directly into the chat composer using local Whisper
  speech-to-text.
- **Diagnostic Activity & Thoughts** — expandable "AI Thoughts" blocks on assistant
  messages let you inspect the model's reasoning trace without cluttering the final text.
- **Docker Sandbox (Experimental)** — opt-in execution of commands and scripts within an
  isolated Docker container mounted to your project folder.
- **Monitor Agents (Experimental)** — background watchers that notify you, or wake a chat
  so the assistant resumes a task, when something happens — even with the window closed.
  See *What are monitor agents, and how do I use them?*
- **Agent Teams (Experimental)** — on your request, a group of agents with roles and
  personas (a brainstorm, a writer/reviewer loop) works on a shared board under a
  coordinator, on copies, while the Agents panel shows what each one is doing. See
  *How do I create a team of agents (brainstorms, review loops)?*
- **Connectors (MCP)** — let the assistant use external services (a social network, an
  issue tracker, a local server) through MCP servers you connect. See *How do I connect
  external services (MCP connectors)?*

## docker-sandbox :: What is the Docker sandbox and how does it work?

> **IMPORTANT: The Docker sandbox is currently an EXPERIMENTAL feature.** It is
> disabled by default and intended for users who want the commands and scripts the AI
> runs to execute inside a container instead of directly on their machine.

### What it does

When enabled, the assistant's terminal commands (`run_command`), Python scripts
(`run_python_script`), interactive commands (`run_interactive_command`) and background
commands (`run_background_command`) execute inside a **Docker container** instead of
directly on your host operating system. This applies to both the **Orchestrator** agent
and **Worker** sub-agents. Your own integrated terminal keeps running on your machine.

Key characteristics:

- **What is isolated** — the processes the assistant starts. Your project directory is
  mounted read-write at `/workspace`, so files created or modified there reflect directly
  in your project, and the assistant's file tools keep editing the project on your machine
  as before. The sandbox does not protect the project folder itself.
- **Your files stay yours** — on Linux, commands run with your user and group IDs, so
  files they create in the project belong to you (with rootless Docker or on
  Windows/macOS the image's user is kept, which Docker already maps to you).
- **Persistent environment** — OpalaBot maintains a persistent container per project
  (`opalabot-sandbox-<hash>`). Packages installed with `pip` (into the user site, since
  commands do not run as root) remain available in later turns until the container is
  reset. Run installed tools with `python3 -m <tool>`. System packages (`apt-get`) need a
  custom image that already contains them.
- **Network modes** — `bridge` (default, allows downloading packages and accessing
  external APIs) or `none` (no internet access).
- **Skills** — skill folders outside the project are mounted read-only, so skill scripts
  still run. Scripts anywhere else outside the project are refused: copy them into the
  project first.
- **Tools not in the image** — Tectonic and Pandoc are not inside the container; the
  IDE's own compile and export keep using the ones on your machine.

### How to configure it

Open **Settings** (gear icon in the lower left) and scroll to the **Docker Sandbox**
section under Preferences:

1. **Enable toggle** — check "Execute agent commands in Docker sandbox".
2. **Docker Image** — choose the image (defaults to `python:3.12-slim`). If you need
   specific tools (like full TeX Live or compilers), you can specify a custom image.
3. **Network** — select `bridge` or `none`.
4. **Verification & Status**:
   - Click **Verify Docker** to test CLI availability, daemon reachability, permissions
     and whether the image is downloaded.
   - If the image has not been downloaded yet, click **Pull Docker Image**. The sandbox
     never downloads it on its own in the middle of a command.
   - Changing the image or the network recreates the container at the next command,
     discarding what was installed in it.
   - If a container gets into a bad state, or a command left something running in it,
     click **Reset Project Container** to recreate it cleanly.

### Requirements & Troubleshooting

- **Docker Engine / Desktop** must be installed and running on your machine:
  - On Linux: your user must be in the `docker` group (`sudo usermod -aG docker $USER`).
    **The group only takes effect in a new login session**: log out and back in (or
    restart the computer). Restarting OpalaBot alone is not enough, because it inherits
    the groups of the session it was started from.
  - On Windows/macOS: make sure Docker Desktop is running and WSL2 backend integration is
    enabled.

Because this feature is **experimental**, standard local execution remains the default.
If you encounter permission issues or do not need container isolation, you can safely
leave it disabled.

## monitors :: What are monitor agents, and how do I use them?

> **IMPORTANT: Monitor agents are currently an EXPERIMENTAL feature.** They work on
> Linux (tested on Ubuntu/GNOME), but the Windows and macOS integrations (notifications,
> start at login) have not yet been tested on real machines, and a wake-up that resumes a
> task with a real model has not been verified end to end. Expect rough edges, keep an eye
> on what your monitors do, and report problems.

A **monitor** watches something in the background and acts when a condition holds: it
shows a **desktop notification**, **wakes a chat** so the assistant continues a task, or
both. Monitors keep running when the OpalaBot window is closed.

### Two ways to use them

- **Ask to be told about something** — just say it in the chat: *"tell me whenever the
  dollar rises more than 10 cents against the real"*, *"warn me when this page changes"*,
  *"remind me in two hours to review chapter 3"*. The assistant registers a monitor that
  notifies you each time the condition fires (or once, if you ask for a single notice).
- **Let the assistant wait instead of spinning** — when a task depends on something that
  finishes later (a long build, a download, a command started with
  `run_background_command`), the assistant can register a monitor, tell you what it is
  waiting for, and end its turn. When the condition holds, the chat is woken with a
  **⏰ Monitor** message and the assistant carries on where it stopped. If the wait runs
  out (too many checks or a time limit), the chat is woken anyway with the reason, so the
  assistant can decide to wait longer or ask you whether to cancel.

**Which chat is woken.** Each monitor that wakes the assistant does it in one of two ways:

- **in the chat where it was created** (the default) — the assistant continues with that
  conversation and everything it remembers from it. This is the right choice for waiting
  on a task.
- **in a new chat every time** — each wake-up opens a fresh chat in the same project (named
  *⏰ monitor name · date and time*), and the original conversation is left untouched. It
  works **in the background**: the window never switches away from what you are doing.
  When it finishes you get a notification, the radar icon shows a count, and the Monitors
  panel lists it under *Recent events* ("New event from monitor …") with **Open chat**.
  This suits recurring work, such as *"each time the dollar moves, write a short analysis"*.
  The new chat starts empty, so the monitor's instructions must say everything the
  assistant needs.

**Once or every time.** A monitor fires every time its condition holds unless you ask for a
single time (**Fire only once** in the form, or say so in the chat). If you say nothing, a
monitor that wakes the chat it was created in fires once (it is waiting for a task), and
every other monitor keeps firing.

Ask for it in your own words (*"…and open a new chat each time"*), or pick it in the
**Wake a chat** field of the New monitor form. If the chat a monitor should wake was
deleted, the wake-up fails with a notification rather than going to another chat.

### What a monitor can check

- **Web address (HTTP)** — reads a page or a JSON API; a JSON path such as `USDBRL.bid`
  or a regular expression extracts the value. This is the cheap, reliable choice for
  prices and status endpoints.
- **Command** — runs a command in the project folder (inside the Docker sandbox when it
  is enabled) and looks at its output or exit code.
- **File** — whether a file exists, or whether its modification time or content changed.
- **Timer** — no check at all: it simply fires after the time you set.
- **Question for the model** — the project's worker model answers a question, with web
  search. Use it only when the condition needs judgment ("only if the news involves AI"):
  each check is a model call that costs tokens, so the minimum interval is 5 minutes.

Conditions include *changes*, *moves by* (e.g. ±0.10 since the last notice), *greater /
less than*, *equals*, *contains*, *matches pattern*, *exit code is*, *exists / is missing*.
The first check runs when the monitor is registered: if the address does not answer or
the JSON path matches nothing, you get the error right away instead of a monitor that
fails silently.

### Where it runs

Monitors run in a small background service, `opalabotcli monitors daemon`, separate from the
window. **Start at login** is on by default so your monitors survive a restart (a
`systemd --user` service on Linux, the per-user `Run` key on Windows); you can turn it off in the Monitors panel.
The service stops by itself after a while when there is nothing left to watch.

- **Tray icon** — while the service runs, a OpalaBot icon in the system tray shows it is
  working in the background, even with the window closed (closing the window still closes
  it). Its menu shows the active monitors and new events (a red dot marks unseen ones) and
  offers **Open OpalaBot**, **Monitors panel…**, **Pause all monitors** / **Resume
  monitors**, and **Stop background service** (monitors then wait until OpalaBot is opened
  or you log in again). On Ubuntu it needs the *Ubuntu AppIndicators* extension, which is on
  by default; vanilla GNOME needs the AppIndicator extension. Turn it off with **Tray icon**
  in the Monitors panel or `opalabotcli monitors tray off`.
- **Notifications** — native ones: the GNOME/KDE notification center on Linux, toasts on
  Windows, Notification Center on macOS. Clicking a notification (on Linux and Windows)
  opens OpalaBot on the chat it belongs to.
- **When the window is open** on that project, a wake-up runs right there as a normal,
  streamed turn. Otherwise it runs in the background and a notification brings you its
  answer.
- **Everything happens in the chat** — a monitor's turn runs on its own and never opens a
  question or approval dialog outside its chat (the new one or the original, as you
  chose). If it needs something from you — an answer, or approval for an action that
  `edit` mode would ask about — it says so in its reply in that chat, and you answer there.
  Nothing is approved for you. So when you ask for a monitor, give the assistant enough
  detail (what to look for, where, how to report it) for it to finish without asking.
- **One turn per chat** — while a background turn is running in a chat, a new message to
  that same chat is refused until it finishes.

### Managing monitors

- **Monitors panel** — the radar icon in the left activity bar (a count shows events you have not
  seen). It shows the *Recent events* with **Open chat** (**Clear** empties that list; the chats
  stay), and lists every monitor with its type (*Task wait* or
  *Watch*), trigger, last check, last value and errors, with **Pause/Resume**, **Test**
  (checks now without changing anything), **Cancel/Remove**, the history of each monitor,
  a **New monitor** form, the service status, **Start at login**, **Tray icon** and **Test
  notification**.
- **In the chat** — ask the assistant to list, pause or cancel monitors
  (`list_monitors`, `pause_monitor`, `cancel_monitor`).
- **In the terminal** — `opalabotcli monitors list`, `info <id>`, `pause <id>`,
  `resume <id>`, `cancel <id>`, `test <id>`,
  `daemon --status`, `service status|install|uninstall`, `tray status|on|off`, `notify-test`; `/monitors` does
  the same inside `opalabotcli`.

### Cautions

- Registering a monitor counts as an action: in **edit** mode the assistant asks before
  creating one, and in **plan** mode it cannot. A command monitor runs its command
  repeatedly with nobody watching — read it before approving.
- A monitor that fails five checks in a row stops and notifies you.
- If notifications do not appear, use **Test notification** (or
  `opalabotcli monitors notify-test`), and check `opalabotcli monitors daemon --status`. The
  service writes a log at `<OpalaBot data folder>/monitors/daemon.log`.

## agent-teams :: How do I create a team of agents (brainstorms, review loops)?

> **IMPORTANT: Agent teams are currently an EXPERIMENTAL feature.** They have been tested
> with scripted models only; a long session with real models, costs and quality across
> providers have not been verified yet. Expect rough edges, watch the agent panel while a
> team works, and report problems.

A **team** is a group of agents the assistant assembles for one problem, **only when you ask
for it** in the chat. Each agent has a **role** and a **persona**; they talk to each other on a
shared **board** under the coordination of one of them, until the team reaches the
**consensus** you describe, its limits run out, or you end it.

**Examples of what to ask:**

- *"Create a brainstorm with three agents — a philosopher, an anthropologist and a
  cognitive scientist — coordinated by a computer scientist, to come up with 10 promising
  ideas about the future of societies with AI."*
- *"Set up a review loop on `paper.tex`: a writer fixes the text, a reviewer reports the
  errors, and a coordinator repeats it until no critical error is left."*

**How it works:**

- **You approve the team first.** Before anything runs, a confirmation shows the goal, the
  consensus rule, every agent and what it may do, the model and the limits — in every mode,
  even *auto*, because many agents in many rounds cost tokens. In *plan* mode the assistant
  puts the team in its plan; it starts after you approve the plan and then the team.
- **The coordinator keeps the whole conversation; the members start fresh** every time
  they are called, knowing only their persona, the goal, the consensus rule, the
  coordinator's instructions and the part of the board it shows them.
- **The project does not change while the team works.** Members read the project; a
  member that writes (a *draft* member, such as the writer) writes only in a copy, under
  `.opalabotcli/teams/<id>/work/`. When the team ends, the assistant shows you the result and
  applies what you want from it, as it applies any other change.
- **Everything is kept** in `.opalabotcli/teams/<id>/`: the topology (`spec.json`), the board
  (`board.md`, `board.jsonl`) and the result (`result.json`).

**Following and ending a team.** While agents work, an **Agents** panel above the chat box
(and an *Agents: N* badge) shows each agent — main agent, helpers, subagents, coordinator
and members — with what it is doing now (the tool and its target), how many tools it has
used and for how long. A team has a **Board** button, which opens its board live, and
**End team, use partial result**: the team stops at once and the coordinator hands the
assistant the best result the board supports, saying what is incomplete. In the terminal,
the first **Ctrl+C** while a team works does the same; a second Ctrl+C interrupts the turn.

**Which model the team uses.** Every agent of a team runs on the project's **Team Model**
(Project settings → *Worker* tab, or `/set-team-model <id>` in the terminal; `none` goes
back to the default). Left empty, teams run on the worker model.

**Good to know:**

- Limits default to 6 rounds and 24 member runs, and a team has at most 8 members besides
  the coordinator.
- Members cannot run commands, ask you questions, start other agents or analyse images.
- In *edit* mode, a draft member's writes to its copy still ask for your confirmation.
- A team lives within one turn of the chat.

## connectors :: How do I connect external services (MCP connectors)?

A **connector** links OpalaBot to an external service through an **MCP server** (Model
Context Protocol). Whatever tools the server offers — publishing a post, reading issues,
searching notes — become tools the assistant can use in chat.

**From the catalog.** Open **Connectors** (cable icon in the activity bar) → **Add connector**.
The **catalog** at the top has ready-made entries: pick one, fill in what it asks for and save.

- **Notion, Linear, Sentry** — OAuth: your browser opens to sign in as soon as you save.
- **GitHub, X (read-only)** — ask for a token (a GitHub personal access token, or your X app's
  bearer token).
- **X developer docs, Hugging Face, DeepWiki, Context7** — open, nothing to fill in.
- **Files (a local folder), Fetch** — run on your computer; need Node.js (`npx`) or uv (`uvx`).

**By hand**, for any other server:

- **Remote or local URL** — the server's address (`https://…/mcp`; plain `http://` only for
  `localhost`). Choose the authentication the service uses: **OAuth** (you sign in through
  your browser, like authorizing Google Drive), a **bearer token**, or none. With OAuth,
  OpalaBot registers itself when the service allows it; if the service requires an app you
  registered with it, enter that app's **client id**, and optionally the **scopes** to request.
- **Local command** — a server OpalaBot starts on your computer (for example `npx` with
  its arguments, one per line). It runs with your permissions: only use commands you trust.

**Or just ask the assistant.** With the **Connector setup (MCP)** feature on for the model,
say "connect the GitHub MCP server" or "add a connector for https://example.com/mcp": it
registers and connects it, asking you to approve the change (a local command is shown in full
first) and for any token in a password field. It cannot change the approval policy; you do
that in the panel. See *Can OpalaBot configure itself?*

Then click **Connect** (OAuth connectors connect on save). The connector shows *connected* and
lists its tools. Under **Tools the agent may use** you can keep only the ones you want — a
server may offer hundreds.

**Approval.** By default (**Always ask**) every call shows an approval prompt with the
exact arguments — the text of a post, the recipient of a message — even in auto mode. With
**Follow the chat mode**, calls behave like the built-in tools (auto runs, edit asks, plan
blocks). Background monitor turns can never use an *Always ask* connector.

### Your X account

X only accepts sign-in through an app you register with it, and bills API usage to the app's
owner, so OpalaBot does not ship one: you use your own (and pay your own usage).

1. At **developer.x.com**, create a project and an app, and set a spending limit.
2. In the app's **User authentication settings**: OAuth 2.0 on, type **Native App**,
   permissions **Read and write**, and these three callback URLs:
   `http://127.0.0.1:47821/oauth/callback`, `http://127.0.0.1:47822/oauth/callback`,
   `http://127.0.0.1:47823/oauth/callback`.
3. Copy the **OAuth 2.0 Client ID** (a Native App has no secret).
4. In OpalaBot, **Add connector** by hand: URL `https://api.x.com/mcp`, authentication
   **OAuth**, your **client id**, scopes `tweet.read tweet.write users.read offline.access`,
   approval **Always ask**. Save, and sign in to X in your browser.

X's own rules still apply: no automated likes or follows, and AI-generated replies need X's
approval; using an MCP server does not change that. To only read, the **X (read-only)**
catalog entry takes your app's bearer token instead.

**Good to know.**

- Tool descriptions and results come from the server; the assistant treats them as data.
- If a connector says it needs authorization, open Connectors and click **Connect** again.
  **Sign out** deletes the stored credentials.
- From the terminal: `/connectors` (see `/help /connectors`).

## external-agents :: How do I use Claude Code or Antigravity CLI with OpalaBot?

Coding agents that run in a terminal, such as **Claude Code** and **Antigravity CLI**,
can connect to OpalaBot as clients of its **MCP server** and drive the window: open and
close tabs, change the layout, show where a LaTeX line lands in the PDF, read the open
tabs, the cursor and selection, the Problems panel and the main terminal, and compile
the document with OpalaBot's own Tectonic. The agent keeps editing files with its own
tools; OpalaBot gives it what only the window has. If you do not use these agents,
nothing changes: the feature is **off by default**.

**Turning it on.** Settings (gear icon) → **External agents (MCP)** → *Let coding agents
on this computer control this window*. Turn it off there at any time.

**OpalaBot's plugin.** What connects an agent to OpalaBot is a small **plugin** OpalaBot
installs in the agent itself: it brings OpalaBot's MCP server and the *hooks* that take a
**checkpoint of each of the agent's turns**, so Review can show and undo it (see below).
With the plugin installed, this holds for **every** session of the agent, started from
OpalaBot or by you in any terminal. Install it in Settings → **External agents (MCP)**,
which shows the plugin's state in each agent with **Install plugin**, **Install again**
and **Remove** buttons. Before changing anything, OpalaBot shows the exact command it
will run, and runs it only if you agree. They are the agent's own commands; OpalaBot does
not edit the agent's files:

- Claude Code: `claude plugin install opalabotcli --marketplace … --scope user`
- Antigravity CLI: `agy plugin install …` (and `agy mcp remove opalabot`, if you had
  registered the server before with `agy mcp add`, so it is not there twice)

To remove it, use the **Remove** button (it runs `claude plugin uninstall
opalabot@opalabot-local` or `agy plugin uninstall opalabot`). If OpalaBot is reinstalled
somewhere else or updated, Settings shows the plugin as out of date: click **Install
again**.

**Starting an agent from OpalaBot.** In the terminal panel, the robot button next to
**+** lists Claude Code and Antigravity CLI, and says which ones are installed. Choosing
one opens a new terminal tab in the project folder with the agent already connected to
this window. If the access is off, OpalaBot asks to turn it on first. Antigravity CLI
takes neither a server nor hooks per session, so without the plugin the button first
asks whether it may install it, showing the command. Claude Code opens even without the
plugin: the button passes the server and the hooks for that session only
(`--mcp-config` and `--settings`), and a `claude` you type in another terminal gets no
checkpoints until you install the plugin.

**The Study layout.** Choose **Study** in the layout selector to turn the window into a
PDF reader. It shows the open tab when that is a PDF, or a LaTeX source (as its compiled
PDF); otherwise it asks which of the project's PDFs to open, and it asks again when you
switch to another project inside it. The PDF fills the centre and the chat is on the right,
to ask about what you read; the workspace files and the terminal start retracted. The list
button of the PDF toolbar (in this and every other layout) shows the outline on the left:
the sections and subsections as a tree you can expand and collapse. Click one to go to
it; the section you are reading stays marked as you scroll.

**The CLI layout.** Choose **CLI** in the layout selector, at the right end of the status
bar, to give the whole window to the terminal, which suits working with a terminal agent.
The workspace files (with the project list) and the chat start retracted: the buttons next
to the selector expand and retract them, the files on the left and the chat (Ctrl+T) on
the right; the activity bar's Explorer, Source Control and chat buttons do the same. Opening a
file switches to the IDE layout, since the CLI layout has no editor; pick another layout
in the same selector to leave it.

**From another terminal.** With the plugin installed, just start `claude` or `agy` inside
the folder of a project that is open in OpalaBot. The agent finds the OpalaBot window that
has that project open, so keep the project open. If you prefer the server alone, without
checkpoints, Settings also shows the command to register it by hand in each agent
(`claude mcp add opalabot -- …`, `agy mcp add opalabot …`).

**Your approval.** Reading the window and changing what it shows run directly. Anything
that writes, such as compiling (which writes the PDF), first shows a dialog in the
OpalaBot window, whatever the agent's own permission settings: **Yes**, **No**, or
**Always Allow** (for that tool in that project, until you turn the access off or
restart OpalaBot). A request you do not answer within 5 minutes counts as a refusal.

**Checkpoints and Review of the agents' turns.** With the plugin (or with Claude Code
opened from the robot button), each request you make to the agent sits between OpalaBot
checkpoints, like a turn of the built-in assistant: **Review** shows it as one row,
*Agent checkpoint — Claude Code* or *Agent checkpoint — Antigravity CLI*, with that
turn's whole diff and the option to undo it. A turn that changed nothing leaves no row.
If you interrupt a response, what it changed gets a row of its own, at the latest when
you make the next request (in Claude Code, also when you quit it). Caveats:

- **OpalaBot must be open on that project**, with the access on. With OpalaBot closed, in
  a folder that is not a project open in it, or under the `none` Git strategy, the turn
  passes **silently, without a checkpoint**: the plugin shows no error in the agent, so
  it does not get in the way of your work outside OpalaBot.
- The agents run hooks only in a **folder you trusted** (Claude Code asks the first
  time). Disabling the plugin, or hooks, in the agent turns the checkpoints off; Settings
  shows a disabled plugin.
- The checkpoints are snapshots of the whole project. If the built-in assistant, or
  another agent session, works on the same project at the same time, the row also holds
  their changes, and undoing it undoes theirs too. Let one agent work at a time.
- Antigravity CLI waits for the hook to finish: in a large project, the start of each
  request may take a moment while OpalaBot takes the checkpoint.

**What you give up.** Apart from those checkpoints, OpalaBot's safeguards cover its own
assistant's turns, not the work an external agent does with its own tools:

- **No chat mode.** Plan, edit and auto, and the approvals of file writes and commands,
  apply to the built-in assistant only. OpalaBot asks only before the OpalaBot tools that
  write (such as compiling); everything else follows the external agent's own permission
  settings.
- **No Docker sandbox**: the agent's commands run wherever the agent runs.
- **None of the built-in assistant's context**: its chats and memory, skills, connectors,
  monitors and the models you registered stay with the built-in assistant.

Where OpalaBot takes no checkpoints (without the plugin, or with OpalaBot closed), whether
you can review and undo what an external agent did, and how, is up to **that agent**: some keep checkpoints of their own or offer
an undo command; see its documentation. If the project is a Git repository, the
**Source Control** sidebar still shows every change on disk, whoever made it.

**The agents' conversations on your phone.** The OpalaBot mobile app can show the
conversations you had with Claude Code and Antigravity CLI. This is **off by default**:
turn it on in Settings → **External agents (MCP)** → *Share external agents'
conversations with the mobile app*. When it is on, at the end of each of an agent's turns
in a project open in OpalaBot, that session's conversation is copied into the project
(`.opalabotcli/session/external/`), and the cloud sync takes it to the phone.

- **What goes**: your requests, the agent's answers and one line per tool it used, with
  the file it worked on (for example, *Edit main.tex*).
- **What does not**: OpalaBot **does not send tool output**, nor the agent's reasoning,
  nor command lines or file contents.
- On the phone, the conversation appears in the chat list with the agent's name and is
  **read-only**: the phone does not drive the agent on the computer. **Continue in a new
  chat** (or *Continue from here*, in a message's menu) makes a phone chat with a copy of
  the conversation, answered by the model chosen on the phone; none of it reaches the
  agent. To drive the agent that runs on the computer from your phone, use the agent's
  own remote control, if it has one.

Caveats:

- The conversations go to **your Google Drive**: they are uploaded only with the
  project's cloud sync on and **Conversations and history** checked in it.
- Only conversations from now on are copied: older sessions are not imported. A session
  appears from its next turn.
- Turning the option off stops new copies but **does not delete** what was uploaded. For
  that, use **Remove shared conversations**, which deletes the copies of the open
  project; the next sync deletes them from Drive too. The agent's own records on your
  computer are not touched.
- The agents' conversation files have no official format. An agent update may stop the
  copy; Settings then shows the last attempt's error.

**Snap.** If you installed OpalaBot as a **snap**, external agents may not work: the
snap's confinement hides the hidden folders of your home (`~/.local/bin`, `~/.claude`,
`~/.gemini`) where these agents install themselves, so the button may not find them and
an agent started outside OpalaBot may fail to connect. OpalaBot warns about this when you
turn the access on. To use external agents, install OpalaBot from the `.deb` package or
with the installer (see *Which systems are supported, and how do I install OpalaBot?*).

## cloud-for-big-data :: When should I use cloud models?

**When your problem involves a large amount of data, use a cloud model.** This is the
single most useful piece of advice in this guide.

Large documents, long logs, big datasets, whole-project refactors, and long multi-step
tasks need a large context window and a model that gets tool calls right the first
time. A small local model in that situation will fill its window, start evicting the
conversation, produce malformed tool calls, and burn far more of your time than the API
call would have cost.

Two good options, both configured exactly like any other provider:

- **Ollama Cloud** — the same Ollama you already know, with the models running on
  their infrastructure. Register a connection with provider `ollama`, API base
  `https://ollama.com`, and your key; model names carry a `:cloud` suffix. OpalaBot
  recognises those ids and applies a 65K context window by default. This is the
  smallest step up if you are already using local Ollama.
- **API providers** — **OpenRouter** gives you one key and one connection for models
  from many vendors, which makes it easy to switch models without re-registering
  credentials (provider slug `openrouter`, API base `https://openrouter.ai/api/v1`).
  Gemini, OpenAI, Anthropic, Mistral, Groq and Together AI are also supported directly.

A practical hybrid that works well: keep a local model as the **worker** for cheap
mechanical steps, and use a cloud model as the **orchestrator** for the reasoning. You
can change either one from the chat toolbar at any moment, without touching the project.

## context :: How does the context window work here?

The chat header shows a context indicator. It reports the tokens the provider actually
charged for the request — not a character-count guess — and it measures against the
effective window (`num_ctx`), which is the real cap regardless of what the model
advertises. The number is how much is **consumed**, and the bar drains as the window
fills.

Two behaviours follow from that, and both are intentional:

- **`read_file` refuses a file that does not fit the remaining budget.** It tells you
  the file size, the budget left, and the paging path to use instead. An oversized read
  is unrecoverable: it would land in the history, the provider would truncate the
  request from the front, and the assistant would end up answering a question it can no
  longer see.
- **`read_content_pos` pages through a large file** and always says so when it returns
  less than you asked for, including the exact call to resume with. The normal recipe
  for a big file is `search_code` to find the line numbers, then `read_content_pos` for
  just that range.

When the window fills anyway, the oldest turns are summarised into a running summary
rather than dropped — and the turn in progress is never evicted.

## compile-git :: Compiling, the PDF, and reviewing changes

**Compiling** — Tectonic compiles locally; no system LaTeX installation is needed. You
get a full compile, a partial compile (a single chapter or file), and a fast single-pass
draft for quick checks. Compilation errors can be pasted at the assistant, or fixed
straight from the problems panel.

**PDF and SyncTeX** — the preview sits next to the source, and SyncTeX maps a place in
the PDF back to the `.tex` line that produced it.

**Checkpoints and Review mode** — every agent turn is wrapped in shadow-Git
checkpoints: one before it runs, one after. If the turn changed nothing, both are
discarded. If it did change something, **Review** mode shows that turn as a single row
whose diff is the whole start-to-end change, so you can see exactly what the assistant
did and undo it if you disagree. Regular Git (your own commits, branches, history) is
available in the Source Control sidebar and is entirely separate from those checkpoints.

## chat-memory :: Chats, memory, and editing messages

**Multiple chats** — a project can hold many conversations. Each one has its own
history and its own working context, so a long debugging session does not pollute the
chat where you are writing your paper. Create one with the `+` in the chat sidebar.

**Memory** — the assistant keeps persistent facts in *core memory* (things worth
remembering across conversations) and can search the full conversation history of the
project. It writes to core memory after meaningful decisions; you do not have to manage
it.

**Clearing a chat** — "Clear chat" is a real server-side operation: it erases the
stored history, resets the assistant's working state, drops that chat's archival
entries, and resets the context indicator. It is not a UI reset that leaves the model
still remembering everything.

**Editing a message** — nothing is ever destroyed:

- editing your **last** message marks it and everything after it as superseded — the
  answer disappears from view, but the history stays auditable;
- editing an **earlier** message branches the conversation into a new chat and leaves
  the original untouched.

**Interrupting** — you can stop a run at any time. What the assistant had already done
is kept as context, so you can tell it to continue with corrected instructions instead
of starting over.

**Slash commands** — messages starting with `/` are OpalaBot commands rather than
prompts: `/help`, `/clear`, `/skills`, `/models`, `/set-main-model <id>`,
`/set-worker-model <id>`, `/set-team-model <id>`, `/undo`, `/commit <msg>`, and others. Typing `/` opens a
list of the commands that narrows as you type: ↑/↓ to pick one, Enter to run it
(a command that needs an argument is put in the box for you to complete), Tab to
complete it, Esc to close the list. A command's output opens in a window of its
own and is never added to the conversation.

## command-line :: Can I run OpalaBot from the terminal, without the window?

Yes. The same agent, the same projects, the same skills — rendered in a terminal
instead of a window.

**Starting it** — `opalabotcli` opens the interactive session. Run it inside a
project directory and it opens that project; add `--here` to register the current
directory as a new project, or `--project <name>` to pick one by name.

**A single question** — `opalabotcli -p "fix the compilation errors in chapter 3"` runs one
turn and exits, which is the form to use in a script or a Makefile. `-p -` reads the
prompt from standard input.

**What you see while it works** — the answer streams in as the model writes it, each
tool call appears as `⏺ tool_name(...)` with its result underneath, and the reasoning
is shown dimmed. `/thoughts off` and `/tools off` quieten either one.

**Interrupting** — `Ctrl+C` stops the running turn, not the session: whatever the agent
had already written is saved, and `/continue` continues from there. `Ctrl+D` or `/exit`
quits.

**Long turns** — while a turn that passes 20 seconds runs, OpalaBot asks the system not to
go to sleep for lack of use (from WSL, it asks Windows). The screen may still turn off, and
closing the lid or choosing Sleep works as always.

**Approving things** — in `edit` mode the agent asks in the terminal before each change,
and in `plan` mode it shows the plan for approval the same way the window does. `/mode`
switches between `auto`, `plan` and `edit`.

**Images and files** — write `@` and a path (`what is wrong in @figures/plot.png?`) to
attach an image, a PDF, a Word or a PowerPoint file; names with spaces go in quotes,
`@"my plot.png"`. `Alt+V` pastes the image on the clipboard (`Ctrl+V` too, in terminals that
do not keep that key): it is saved in the project, under `.opalabotcli/attachments/`, and
mentioned in your message. The model must accept images, and OpalaBot warns when it is not
known to. Any other `@path` is a mention: the agent opens the file itself.

**Commands** — `/help` lists them by section with the arguments each one takes, and
`/help <command>` shows that command's worked examples (`/help /models`,
`/help /providers`, `/help /chat`). Everything in the desktop chat works here, plus a
few that only make sense in a terminal: `/resume` to reopen an earlier chat from a list,
`/chat` to list, create and switch conversations, `/model` and `/effort` to pick the
current chat's model and reasoning effort from a menu, `/continue` to continue an
interrupted turn, `/compile` to build the PDF with Tectonic, `/cost` to see how full the
context window is, and `/monitors` to manage the background monitors (experimental; also
`opalabotcli monitors`).

**Claude Code names** — the commands a Claude Code user types by habit work here too:
`/clear` (also `/new`, `/reset`) starts a new conversation and keeps the old ones,
`/rename` names the current chat, `/plan` is `/mode plan`, `/status` shows the project,
`/mcp` opens the connectors, `/login` signs in to OpenRouter, `/rewind` undoes the
agent's last change. `/alias` lists them and adds your own (`/alias /s /mode plan`); an
alias can never take the name of an OpalaBot command. To erase the project's memory and
every chat, the command is `/clear_project_data`.

**Installing** — with Python 3.11 or newer,
`pipx install "git+https://github.com/opalacoderdev/opalabotcli"` (or the
same with `uv tool install`) installs the `opalabotcli` command in its own environment.
`opalabotcli --version` checks it. LaTeX compilation uses a `tectonic` found on your
`PATH`.

**What it cannot do** — anything that is the editor rather than the agent: the PDF
preview, SyncTeX, the rich-text and WYSIWYG modes, PDF annotations, PDF presentation mode,
dictation and read-aloud. Those live in the window.

## cli-models :: How do I register a model and a provider from the terminal?

**The short way** — `/connect` lists the providers (OpenRouter, OpenCode Go, Anthropic,
OpenAI, Gemini, DeepSeek, Groq, Mistral, xAI, Ollama, or any OpenAI-compatible server),
signs you in or asks for the key, and shows the models the provider offers. Pick one and
say whether it is for this chat or the default. A key the provider refuses is not saved.
The rest of this section is the same work by hand.

A usable model is two records, and you create both from any text front-end — the
`--cli` session, `opalabotcli -p`, the stdin protocol, or this chat's command box.

**1. The provider connection** holds the credentials, shared by every model under it:

```
/providers add label="Ollama Gil" provider=ollama api_base=http://192.168.0.10:11434/v1
/providers add label="OpenAI" provider=openai api_key=sk-...
/providers                       # list them, with how many models each one carries
```

The id is derived from the label (`ollama-gil`); pass `id=<your-id>` to choose it.
Running `add` again with the same id edits that connection, and leaving `api_key` out
keeps the stored one — only `api_key=` (empty) clears it.

**2. The catalog model** names a model under a connection and describes it:

```
/models add name=gemma4:26b connection=ollama-gil num_ctx=65000 supports_thinking=true
/models add name=gpt-4o-mini connection=openai temperature=0.3
/models list
/models show ollama/gemma4:26b
/models set ollama/gemma4:26b profile=concise features=web,read,write,commands
/models remove ollama/gemma4:26b
```

**3. Point the project at it:**

```
/set-main-model ollama/gemma4:26b
/set-worker-model ollama/gemma4:26b
```

**4. Tune the model this chat runs on** — the settings changed most often have a
command each, as `/model` and `/effort` do. With no argument a menu opens with the
current value marked; with one, it applies at once. They change the model's catalog
entry, so every chat that uses the model gets the change from the next message:

```
/profile concise            # one line of guidance per tool group: a smaller prompt
/profile detailed           # the full guidance: a larger prompt, for capable models
/num-ctx 32768              # the context window (also /num-ctx 32k, or auto)
/thinking off               # answer without reasoning first
/features                   # each tool group, on or off
/features +read +write      # add groups (-web removes one; none: a plain chat)
/temperature 0.2            # or default
```

A window too small for the profile and the tool groups is kept, with a warning that
says what to change. What the two profiles cost is in *What are the prompt profiles,
and which one should I use?*; for `lfm2.5-thinking` with the quick start's tool groups,
the fixed request measured about 4,400 tokens under `concise` and 7,400 under
`detailed`.

**Why both steps matter** — `/set-main-model` only stores an id. Without a catalog
entry behind it there is no API base, no key and no capabilities, so the run reaches the
provider unauthenticated and every per-model setting reads as unset.

**Fields** — `name`, `connection` (alias of `connection_id`), `id`, `num_ctx` (alias
`context`), `supports_thinking` (alias `thinking`), `requires_single_system_message`,
`prompt_profile` (alias `profile`: `detailed` or `concise`), `prompt_features`
(alias `features`: the features, comma-separated — `web`, `memory`, `read`, `write`,
`commands`, `documents`, `images`, `skills`, `agents`, `monitors`, `connectors`,
`connector_setup`, `catalog`, `ask`, `tasks` — or `none`), `orchestrator_policy` (alias
`policy`: `direct` or `delegate`), `temperature`, `max_tokens`, `seed`, `top_p`, `top_k`,
`min_p`, `frequency_penalty`, `presence_penalty`, `repetition_penalty`,
`reasoning_effort`, `supports_image_generation`, `image_route`,
`supports_speech_synthesis`, `speech_route`.

Anything else is refused rather than guessed at, so a typo cannot become an invisible
setting. A parameter you *do* want forwarded to the provider is written with a prefix:
`extra.keep_alive=30m`.

Values with spaces are quoted: `label="My provider"`.
