# OpalaBot — Usage guide

**OpalaBot** is a free AI agent for the terminal: it reads and edits the files of your
projects, runs commands, searches the web, writes code and documents, and keeps watch with
background monitors. It runs on your machine, and the AI runs either on a local Ollama model
or on a provider you connect with your own key. There is no OpalaBot account, no billing and
no cloud service of ours.

`/guide` lists the topics below and `/guide <topic>` opens one. No model is needed to read
them.

## overview :: How does OpalaBot work?

OpalaBot is an AI agent you talk to in the terminal. It works inside a **project**, which is
a folder of yours: it reads and edits the files, runs commands, searches the web, writes
Office documents, follows **skills** for specialised work, and hands auxiliary jobs (long
reads, log condensing, web research) to helper agents.

The usual way in:

1. **Connect a model.** The first run offers ready options; `/connect` adds any other
   provider. See *How do I register a provider and a model?*
2. **Open a project.** In the folder you want to work on, run `opalabotcli --here`.
3. **Say what you want**, in your own language. Each tool the agent uses shows up as it runs.
4. **Look at the result**, and take it back with `/undo` if you disagree. See *How do I undo
   what the agent did?*

The agent runs in one of three **modes**. `Shift+Tab` cycles them and `/mode` sets one; a new
project starts in **auto**:

- **auto** — it acts without asking at each step;
- **plan** — it changes nothing: it gathers context and proposes a plan for you to approve;
- **edit** — it asks before each change and each command that is not read-only.

OpalaBot also has a kind of **"self-awareness"**: the agent sees its own configuration (the
registered providers and models, the model this chat runs on) and changes it when you ask,
with your approval: "register model X on my provider Y", "use model Z in this chat". See *Can
OpalaBot configure itself?*

`/help` lists every command, and `/guide` opens this guide.

## command-line :: How do I use the terminal session?

**Starting** — `opalabotcli` opens the interactive session. In a project's folder it offers
that project; `--here` opens the current folder's project, or creates one there, without the
menu; `--project <name>` picks one by name.

**A single question** — `opalabotcli -p "fix the failing tests"` runs one turn and exits, the
form for a script. `-p -` reads the prompt from standard input:
`git diff | opalabotcli -p -`.

**Typing** — Enter sends; `\` followed by Enter, or `Alt+Enter`, adds a line. `/` completes
commands and `@` completes files. A line starting with `!` is a shell command of yours, run
in the project's folder.

**While it works** — the answer streams in, each tool call appears as `⏺ tool_name(...)` with
its result under it, and the reasoning is dimmed. `/thoughts off` and `/tools off` quieten
either one. A message you send meanwhile reaches the agent at its next step.

**Interrupting** — `Esc` or `Ctrl+C` stops the running turn, not the session. What the agent
had written is kept, and `/continue` carries on from there. `Ctrl+D` or `/exit` quits.

**Long turns** — while a turn that passes 20 seconds runs, OpalaBot asks the system not to go
to sleep for lack of use (from WSL, it asks Windows). The screen may still turn off, and
closing the lid or choosing Sleep works as always.

**Images and files** — write `@` and a path (`what is wrong in @figures/plot.png?`) to attach
an image, a PDF, a Word or a PowerPoint file; names with spaces go in quotes,
`@"my plot.png"`. `Alt+V` pastes the image on the clipboard (`Ctrl+V` too, in terminals that
do not keep that key): it is saved in the project, under `.opalabotcli/attachments/`, and
mentioned in your message. The model must accept images, and OpalaBot warns when it is not
known to. Any other `@path` is a mention: the agent opens the file itself.

**Commands** — `/help` lists them by section, and `/help <command>` shows one command's
examples (`/help /models`). A few you will use often:

| Command | What it does |
|---|---|
| `/mode` | `auto`, `plan` or `edit` |
| `/model`, `/effort` | The model this chat runs on, and how hard it thinks |
| `/clear`, `/resume` | A new chat; an earlier one |
| `/undo` | Take back the agent's last change |
| `/cost`, `/usage` | How full the context window is; the tokens spent |
| `/continue` | Carry on an interrupted turn |

**Claude Code names** — the commands a Claude Code user types by habit work too: `/new` and
`/reset` are `/clear`, `/plan` is `/mode plan`, `/status` shows the project, `/mcp` opens the
connectors, `/login` signs in to OpenRouter, `/rewind` is `/undo`. `/alias` lists them and
adds your own (`/alias /s /mode plan`).

## installation :: How do I install OpalaBot?

You need Python 3.11 or newer and about 1 GB of disk. With `pipx` or `uv`:

```bash
pipx install "git+https://github.com/opalacoderdev/opalabotcli"
# or
uv tool install "git+https://github.com/opalacoderdev/opalabotcli"
```

`opalabotcli --version` checks it. Then run `opalabotcli`: with no model registered yet, it
offers a local Ollama model (free, private), an OpenRouter sign-in, an OpenCode Go key, or
skipping. For the local model you pick one from a list (0.7 to 4.6 GB) that shows its memory
use, its licence and whether it takes images. `/quickstart` opens the same menu later.
In a script, `opalabotcli setup local --list` shows the same local models and `opalabotcli setup
local --model <id>` installs one without asking anything.

**Updating** — `pipx upgrade opalabotcli`, or `uv tool upgrade opalabotcli`.

**Your data** — settings, chats, credentials and the model catalog live in `~/.opalabotcli`
(or in the folder the `OPALABOTCLI_HOME` environment variable names). Each project keeps its
own files in a `.opalabotcli` folder inside it.

**Coming from the OpalaBot desktop app** — `opalabotcli import --dry-run` lists what it would
bring: the model catalog, connections, API keys and MCP connectors. `opalabotcli import`
copies them. The desktop app's data is only read, and both can be installed side by side.

## uninstall :: How do I uninstall OpalaBot?

If you used monitors, remove their login service first:

```bash
opalabotcli monitors service uninstall
```

Then remove the program with the tool that installed it: `pipx uninstall opalabotcli` or
`uv tool uninstall opalabotcli`.

Your data stays. To erase it too, delete `~/.opalabotcli`, which holds the settings, every
chat, the API keys and, when OpalaBot installed Ollama for you on Linux, Ollama itself. The
`.opalabotcli` folder in each project holds its skills, checkpoints and attachments. Your own
files are never touched.

## projects :: How do I create and open a project?

A project is a folder on your disk plus what OpalaBot keeps about it: its models, mode, chats,
memory and checkpoints. A folder holds only one.

- **In the current folder** — `opalabotcli --here` opens its project, or creates one.
- **From the start menu** — `opalabotcli` alone lists your projects and offers to create one
  or to import an existing folder.
- **Inside a session** — `/project new` creates one, `/list` shows them all, `/load <name>`
  switches, `/project rename <name>` renames, and `/project` shows the current one.
- `/delete <name>` removes a project from OpalaBot.

**Standing instructions** — an `AGENTS.md` file at the project's root is read on every turn:
how to run the tests, conventions, the language to answer in. For instructions that hold in
every project, write `~/.opalabotcli/AGENTS.md`.

**What the agent remembers about you (`/memory`)** — short facts shared between projects. Each
project decides whether to use them: `/memory read` shows them to its agent, `/memory write` also
lets it record new ones, asking you each time, and `/memory off` is the default. `/memory` lists
the entries; `add`, `edit` and `forget` change them. The model needs the `memory` feature.

**Which model a project uses** — it follows the global default until you give it its own with
`/set-main-model <id>`. There is no built-in model: with none configured anywhere, the agent
stops and says so. Projects store the model's catalog id, never credentials, so changing an
API key reaches every project at once.

## project-settings :: Which settings does a project have?

`/project` shows the current project. Each setting has its command:

| Setting | Command |
|---|---|
| Mode | `/mode auto`, `/mode plan` or `/mode edit` |
| Main model | `/set-main-model <id>` |
| Helpers' model | `/set-worker-model <id>` |
| Teams' model (experimental) | `/set-team-model <id>`, or `none` to follow the helpers' |
| Skills | `/addskill <name>`, `/rmskill <name>` |
| Text put before each of your messages | `/prompt-prefix <text>`, or `clear` |
| Any parameter below | `/set-model-param <name> <value>` |

Parameters, which apply to the project's main agent:

- `num_ctx` — the context window for this project alone, when it must be smaller than the
  model's.
- `auto_compact_threshold` (default `0.8`) — how full the window gets before the conversation
  is summarised; `1.0` turns it off.
- `max_heartbeats` — how many steps a turn may take. When they run out, the agent is asked
  once more for its answer, with no further tool calls.
- `loop_detection_limit` (default `3`) — how many identical tool calls in a row are allowed
  before the repeat is blocked; `loop_detection false` turns the check off.
- `max_idle_heartbeats` — how many times in a row the model may keep the turn open without
  acting.
- `empty_response_reasoning_fallback` — when a reasoning model leaves its answer in the
  thinking channel and the visible one empty, show the reasoning as the answer.
- `force_vision` — send images although the model is not known to accept them.
- `pdf_truncate_pct` (default `50`) — how much of the free window an attached document may
  take; `pdf_truncate false` sends it whole.
- `stream`, `debug` — token streaming, and verbose logs.

Temperature, `top_p`, `max_tokens`, the seed and the other sampling settings belong to the
**model**, in the catalog, and hold in every project that uses it: see *How do I register a
provider and a model?*

## cli-models :: How do I register a provider and a model?

**The short way** — `/connect` lists the providers (OpenRouter, OpenCode Go, Anthropic,
OpenAI, Gemini, DeepSeek, Groq, Mistral, xAI, Ollama, or any OpenAI-compatible server), signs
you in or asks for the key, and shows the models the provider offers. Pick one and say
whether it is for this chat or the default. A key the provider refuses is not saved.

**Or ask the agent** — "register model X on my provider Y": see *Can OpalaBot configure
itself?*

The rest of this section is the same work by hand. A usable model is two records. Step by
step, `/add-provider` and `/add-model` ask for each field; in one line:

**1. The provider connection** holds the credentials, shared by every model under it:

```
/providers add label="Ollama Gil" provider=ollama api_base=http://192.168.0.10:11434/v1
/providers add label="OpenAI" provider=openai api_key=sk-...
/providers                       # list them, with how many models each one carries
```

The provider is LiteLLM's name for it: `ollama`, `openai`, `gemini`, `anthropic`, `mistral`,
`groq`, `openrouter`… A service compatible with OpenAI's API uses `openai` with its own
address. The id is derived from the label (`ollama-gil`); pass `id=<your-id>` to choose it.
Running `add` again with the same id edits that connection, and leaving `api_key` out keeps
the stored one — only `api_key=` (empty) clears it. A connection that still has models is not
removed.

**2. The catalog model** names a model under a connection, spelled exactly as the provider
does, and describes it:

```
/models add name=gemma4:26b connection=ollama-gil num_ctx=65000 supports_thinking=true
/models add name=gpt-4o-mini connection=openai temperature=0.3
/models list
/models show ollama/gemma4:26b
/models set ollama/gemma4:26b profile=concise features=web,read,write,commands
/models remove ollama/gemma4:26b
```

**3. Use it** — in this chat, or as the project's default:

```
/model ollama/gemma4:26b
/set-main-model ollama/gemma4:26b
```

**4. Tune the model this chat runs on** — with no argument a menu opens with the current value
marked; with one, it applies at once. These change the model's catalog entry, so every chat
that uses the model gets the change from the next message:

```
/profile concise            # one line of guidance per tool group: a smaller prompt
/profile detailed           # the full guidance: a larger prompt, for capable models
/num-ctx 32768              # the context window (also /num-ctx 32k, or auto)
/thinking off               # answer without reasoning first
/features                   # each tool group, on or off
/features +read +write      # add groups (-web removes one; none: a plain chat)
/temperature 0.2            # or default
```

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

## models :: Orchestrator, worker, and model capabilities

A project uses **two model roles**:

- **Orchestrator** — the main agent, the model you talk to in the chat. It does your
  task: it plans, reads, makes **every** change to your files, runs commands, and writes
  the final answers. Give it your best model.
- **Worker** — the model of the **helpers**: ephemeral agents (`run_skill`) that do an
  auxiliary job for the main agent — reading or summarising a long document, extracting
  parts of a file, condensing a log, researching the web — and return what they found.
  Helpers never change your files. Their jobs are narrow, so a smaller/faster model is
  fine and saves tokens. A helper skill can also name its own model.

Skills come in the same two kinds. Most skills are instructions the main agent loads
(`load_skill`) and carries out itself; a skill marked `role: helper` runs as a helper.

**Which model runs, and where it comes from.** The chat's model is resolved in this
order: the model chosen for the **chat** (`/model`), else the **project's** default
(`/set-main-model`), else the **global default** of the catalog (chosen in `/connect`).
Everything that works for the chat uses that same model: the web search, image analysis,
chat titles and subagents. Helpers and teams use the worker model
(`/set-worker-model`), which falls back to the chat's.

Only when none of those three names a model does OpalaBot read an `agents.yaml` file
(the project's, then the one in the OpalaBot data folder) or the `OPALABOTCLI_MODEL`
environment variable. That is a last resort, and it is never silent: a warning names the model
and the file it came from. There is **no built-in model**: if nothing is configured anywhere, the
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
  A model without it can still be used to talk, with no feature (`/features none`) and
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
- **Features** (`/features`, the field `prompt_features`) — what the main agent can do with
  this model, in groups: see *What tools and features are available?* Each group brings its
  tools and the prompt text that describes them, and nothing else. **A new model starts with web
  search, commands and asking you**; add the rest as you need it. With no feature the
  model only chats, like `ollama run` (plan mode still offers `create_plan`).
- **Prompt profile** (`/profile`, the field `prompt_profile`: `detailed` or `concise`) — how
  much the model is told about each selected feature. **Detailed** sends each one's full
  guidance: when to use each tool, the pitfalls to avoid, examples; with every feature selected
  it is the prompt large models have always received. **Concise** sends one line per feature and
  lets the tools describe themselves, for small or local models. See the minimum window just
  below, and the pros and cons of each in *What are the prompt profiles, and which one should I
  use?*
- **Auxiliary work** (the field `orchestrator_policy`: `direct` or `delegate`) — how much
  auxiliary work this model, **when it is the orchestrator**, hands to helpers. On `direct` it
  reads and searches itself and calls a helper only for a job too big for its own context. On
  `delegate` it sends reading, summarising, extracting, log condensing and web research to
  helpers by default, and keeps its own context for your task. Under both, the orchestrator
  makes every change itself.
- **`force_vision`** (`/set-model-param force_vision true`, for the project) — declares that a
  model accepts images when LiteLLM does not know it (a local llava or Qwen-VL, for instance).
  It decides whether a helper running on that model is offered image work.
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
| No feature (chat only) | ~150 tokens (Concise), ~2k (Detailed) | **4096** |
| Default (web, commands, ask), Concise | ~3.5k tokens | **8192** |
| Default, Detailed | ~7k tokens | **16384** |
| All, Concise | ~18k tokens | **32768** |
| All, Detailed | ~24k tokens | **32768** |

⚠️ **Below the minimum, the agent does not work properly.** Ollama cuts the request from the
**front** — exactly the instructions and the tools — and the model answers without knowing what
it can do; other providers refuse the request. `/features`, `/profile` and `/num-ctx` warn when
the window is below the minimum. Note that "Auto" for a local Ollama is 8192: with many
features, set `num_ctx` explicitly or choose fewer. Active skills, monitors and connectors add
to the fixed size.

On a machine without a GPU the model reads the prompt at a few hundred tokens per second:
~20k tokens take **minutes** before the first word, on every agent step, while a ~3.5k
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

Auxiliary work is set with `/models set <id> policy=delegate` (or `direct`).

## prompt-profiles :: What are the prompt profiles, and which one should I use?

Every model in the catalog has a **prompt profile**: **Detailed** or **Concise**. It
decides **how much the agent is told** about the features you selected for that model,
never **what it can do**. The tools are the same under both: a feature you selected is
available whichever profile you choose, and one you did not select is absent from both.
The rules the agent follows are also the same; only how long the explanation is changes.

You choose it with `/profile concise` or `/profile detailed`, for the model this chat runs on,
or ask the agent to change it. A new model starts on **Detailed**.

### What each profile sends

**Detailed** sends, for each selected feature, its full guidance: when to reach for each
tool and when not to, the pitfalls to avoid (prefer editing to rewriting a file, run
the tests before reporting, never guess line numbers…) and examples. It also sends the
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

- A larger prompt on **every** request (with the default features about 7k tokens against
  about 3.5k on Concise; with all features about 24k against about 18k).
- Needs a larger context window: **16384** with the default features, where Concise works
  with **8192**.
- Slower and costlier: each agent step reads the whole prompt again. On a hosted model it
  costs more input tokens; on a local model it delays every answer.

### Concise: pros and cons

✅ **Pros**

- A much smaller prompt, which fits in smaller context windows and leaves more room for the
  conversation and your files.
- Much faster on local models: on a machine without a GPU, reading ~20k tokens takes
  **minutes** before the first word, on every step, while ~3.5k starts answering in seconds.
- Cheaper per request on paid providers.
- Small models often follow a short prompt better than a long one they cannot hold in
  attention.

❌ **Cons**

- Less guidance: a smaller model may misuse a tool, call one with the wrong arguments,
  forget a step (running the tests after a change, for instance) or skip a rule it was told
  only in one line.
- A large model gives up part of its quality for a saving it rarely needs.

### Which one to use

| Your model | Profile |
| --- | --- |
| Large hosted model (Claude, GPT, Gemini, large open models in the cloud) | **Detailed** |
| Local model with a GPU and room in the context window | **Detailed** if it fits the minimum window, otherwise **Concise** |
| Small local model, or any model on the CPU | **Concise**, with few features |
| Helper (worker) model running small jobs | **Concise** is usually enough |

Signs you should **switch to Concise** (or select fewer features): a warning says that the
context window is below the minimum; the first word takes a
long time on every step; Ollama logs `truncating input prompt`; the agent behaves as if it
did not know its tools, which is what happens when the instructions are cut from the front.

Signs you should **switch to Detailed**: the agent calls the wrong tool, repeats calls with
invalid arguments, rewrites whole files instead of editing them, or skips steps —
and the model's window holds the Detailed minimum.

Profile and features add up: the most effective saving on a slow machine is **Concise and
only the features you use**. The table of minimum windows is in *Orchestrator, worker, and
model capabilities*.

## settings :: Which settings should I use?

**Context window (`/num-ctx`)** — the most important setting for local models. The number you
set is the real cap, whatever the model advertises. Size it against your VRAM (see *Tips for
local models (Ollama)*) and never below the minimum of the model's profile and features (see
*Orchestrator, worker, and model capabilities*): `/num-ctx` warns when it is.

**Mode (`/mode`)** — **auto** for everyday work, **plan** to see what the agent intends before
it touches anything, **edit** to approve each change.

**Features (`/features`)** — turn on only what you use. Each group adds its tools to every
request, and so does each active skill.

**Reasoning (`/thinking`, `/effort`)** — leave it off unless the model's documentation
confirms support. If a local reasoning model sometimes leaves the answer blank, run
`/set-model-param empty_response_reasoning_fallback true`.

**Repeated calls (`loop_detection_limit`, default `3`)** — lower it if a small model tends to
spin; raise it only for a legitimately repetitive job.

**Image generation (`/image-gen`)** — `/image-gen model <id>` chooses the model that draws, and
`size` and `folder` set the defaults. The model must be marked as able to generate images
(`/models set <id> supports_image_generation=true`), and the chat's model needs the `images`
feature (`/features +images`).

**Docker sandbox (`/sandbox`)** — see *What is the Docker sandbox and how does it work?*

**Hooks** — kept in the file `~/.opalabotcli/hooks.json`: see *How do I use plugins and hooks?*

## self-config :: Can OpalaBot configure itself?

Yes. OpalaBot has a kind of **"self-awareness"**: the assistant knows how it is configured and
can change that configuration when you ask. There is no need to memorise commands: just say what
you want, for example:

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

- **Set up MCP connectors** (with the `connector_setup` feature): list the connectors and the
  ready-made ones, add a ready-made or a custom server (a URL, or a local command), connect it,
  choose which of its tools the assistant may use, turn it off or remove it. Tokens and other
  secrets are asked in the same password field as API keys. The assistant cannot change a
  connector's **approval policy** (always ask / follow the mode) or point an existing connector
  at another server: those stay with you (`/connectors approval`). A connector it adds always
  asks before each call. A new connector's tools reach the assistant from your next message. See
  *How do I connect external services (MCP connectors)?*

A connection that still has models is not removed: the assistant removes the models first,
if you ask.

### When the assistant says a feature is off

What the assistant can do is chosen **per model**, with `/features`. Changing the catalog needs
`catalog`, which the models set up by `/quickstart` and `/connect` have; connectors need
`connector_setup`. If you ask for something its model has no tool for, a model on the
**Detailed** profile tells you which feature is missing. Turn it on
(`/features +connector_setup`), send the request again, and it works. The **Concise** profile
does not send this hint, so with it check `/features` yourself.

### Your API key never passes through the assistant

When a connection needs a key, OpalaBot opens a **password field** for you alone: what
you type is not shown. The key goes straight to the catalog on your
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

### Good to know

- The assistant needs the **model name exactly as the provider spells it**. If it does not
  know it, it can search the web; check the name on the provider's page when in doubt.
- It does not create accounts or obtain API keys: that is up to you, on the provider's
  site.
- Only the main assistant has this power. Helpers and team members do not change the
  catalog.
- Everything the assistant does here you can also do by hand: see *How do I register a
  provider and a model?*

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
  16K–32K; less than 6 GB → a 3B model, and treat it as a way to try OpalaBot
  rather than to do real work.
- ⚠️ **Respect the model's minimum window.** With every feature it needs `num_ctx` ≥
  32768; below the minimum, Ollama cuts the instructions and tools off the front of the
  request. If your VRAM (or RAM) only fits 8K–16K, use the Concise profile and few features
  (the Concise default asks for 8192).
- **Without a GPU, or with a model of a few billion parameters, use the Concise profile with
  few features.** On the CPU a prompt with ~50 tools takes minutes to read on every step;
  the Concise default is a ~3.5k-token request that answers in seconds — close to what you
  see in `ollama run`.
- **With small models in both roles and a GPU, use the Concise profile and `direct` auxiliary
  work.** The short prompt is easier to follow, and delegating between two small models adds a
  round-trip without adding capability. If the orchestrator is a large model and the worker a
  small one, the recommendation flips to Detailed + `delegate`. See the table in the models
  topic.
- **Use a smaller worker model than the orchestrator.** Workers are tool executors;
  they do not need the reasoning quality you want in the chat.
- **Keep thinking off for workers.** A local reasoning model given a complex input can
  loop for a very long time inside a tool call.
- **Run `/set-model-param empty_response_reasoning_fallback true`** if your local reasoning
  model writes its output into the thinking channel instead of the response channel.
- **Keep the active skill set small.** Each one costs context on every turn.
- **Be realistic.** Small local models are excellent for short edits, formatting, and
  small commands. They struggle with long documents, large data, and
  multi-step refactors — which is what the cloud models topic is about.

## cloud-for-big-data :: When should I use cloud models?

**When your problem involves a large amount of data, use a cloud model.** This is the
single most useful piece of advice in this guide.

Large documents, long logs, big datasets, whole-project refactors, and long multi-step
tasks need a large context window and a model that gets tool calls right the first
time. A small local model in that situation will fill its window, start evicting the
conversation, produce malformed tool calls, and burn far more of your time than the API
call would have cost.

Two good options, both a matter of `/connect` or `/providers add`:

- **Ollama Cloud** — the same Ollama you already know, with the models running on
  their infrastructure. Register a connection with provider `ollama`, API base
  `https://ollama.com`, and your key; model names carry a `:cloud` suffix. OpalaBot
  recognises those ids and applies a 65K context window by default. This is the
  smallest step up if you are already using local Ollama.
- **API providers** — **OpenRouter** gives you one key and one connection for models
  from many vendors, which makes it easy to switch models without re-registering
  credentials (provider slug `openrouter`, API base `https://openrouter.ai/api/v1`).
  Gemini, OpenAI, Anthropic, Mistral, Groq and Together AI are also supported directly.

A practical hybrid that works well: keep a local model as the **worker** for cheap mechanical
steps, and use a cloud model as the **orchestrator** for the reasoning. `/set-worker-model` sets
the first and `/model` the second.

## context :: How does the context window work here?

`/cost` (also `/context`) shows how full the window is, and the status line shows it while you
type. The number is what the provider charged for the last request, not a guess, measured
against `num_ctx`, which is the real cap.

- **When it fills, the conversation is summarised.** Past 80% (`auto_compact_threshold`) the
  agent writes a detailed summary — requests, files, decisions, pending work — and continues
  from it. The messages stay in the chat. `/compact` does it when you want, and
  `/compact focus on the failing tests` says what matters.
- **`read_file` refuses a file that does not fit** in what is left, and tells the agent how to
  read it in parts. An oversized read would push the instructions out of the window.
- **`read_content_pos` reads a large file in pages** and says when there is more. The usual
  recipe is `search_code` to find the lines, then only that range.

## chat-memory :: Chats and memory

**Chats** — a project holds many conversations, each with its own history and context, so a
long debugging session does not weigh on the chat where you write. `/clear` starts a new one
and keeps the others; `/resume` reopens one; `/chat` lists them; `/rename` names the current
one; `/history` prints it.

**Memory** — with the `memory` feature (`/features +memory`) the agent keeps facts worth
remembering and can search the project's earlier conversations. It writes them itself; you do
not have to manage it.

**Erasing** — `/clear_chat` empties the current chat, its memory included.
`/clear_project_data` erases the project's memory and **every** chat, and asks first.

**Messages during a turn** — what you type while the agent works reaches it at its next step,
so you can correct it without stopping it.

## undo :: How do I undo what the agent did?

`/undo` takes back the last change. OpalaBot saves a checkpoint of the project before and
after each turn that changes files, in a Git repository of its own
(`.opalabotcli/.shadowgit`), apart from yours: your commits, branches and history are never
touched, and the project need not use Git.

- `/checkpoints` lists them; `/restoreckp <id>` takes the project back to one of them.
- `/commit <message>` saves a checkpoint now, with a name.
- `/removechk <id>` removes one.

⚠️ **`/undo` and `/restoreckp` put the whole project back as it was.** What you edited by hand
after the last checkpoint is lost with it. If you have changes of your own to keep, run
`/commit <message>` first, and use `/restoreckp` on the checkpoint you want.

Files your `.gitignore` excludes are not in the checkpoints. Neither is anything a command did
outside the project: installed packages, databases, a `git push`.

## tools-features :: What tools and features are available?

What the agent can do is chosen per model, in groups. `/features` shows them, and
`/features +read +write` turns some on. A new model starts with `web`, `commands` and `ask`.

| Group | What it brings |
|---|---|
| `web` | Search the web and read pages |
| `memory` | Remember facts, search earlier conversations |
| `read` | Read and search files |
| `write` | Create and edit files, by the exact passage instead of the whole file |
| `commands` | Run commands and Python scripts, also in the background |
| `documents` | Create Word (`.docx`) and PowerPoint (`.pptx`) files |
| `images` | Look at images, and generate them (see *Which settings should I use?*) |
| `skills` | Skills and helpers |
| `agents` | Subagents, and teams (experimental) |
| `monitors` | Background monitors (experimental) |
| `connectors` | Tools of the MCP servers you connected |
| `connector_setup` | Set up connectors for you |
| `catalog` | Register providers and models for you |
| `ask` | Ask you a question with options to pick |
| `tasks` | Keep a visible task list during long work |

Some of them have a topic of their own:

- **Monitor Agents (Experimental)** — *What are monitor agents, and how do I use them?*
- **Agent Teams (Experimental)** — *How do I create a team of agents (brainstorms, review
  loops)?*
- **Docker Sandbox (Experimental)** — *What is the Docker sandbox and how does it work?*
- **Connectors (MCP)** — *How do I connect external services (MCP connectors)?*

The web search asks search engines and, when they fail, the chat's own model. `/web-search`
turns it on or off, and chooses the engines, the model alone or a tool of an MCP server.

## asset-store :: How do skills work, and where do I get them?

A **skill** is a folder with instructions in Markdown, and sometimes scripts, that teaches the
agent a specialised job.

- **Get one** — `/list_assets skill` lists the ones that come with OpalaBot, and
  `/load_asset skill <name>` installs one in the project (`.opalabotcli/skills/<name>/`),
  with the skills it needs.
- **Turn it on** — `/addskill <name>` activates it in this project, and `/rmskill <name>` turns
  it off. `/skills` lists them all, the active ones marked; `/lsskills` only the active.
- **Run it** — the agent picks a skill by itself when your request fits its description, or
  you type `/<name>` followed by what it should work on (`/grill-with-docs my plan`). Some run
  only when you type them.
- **Write your own** — a folder with a `SKILL.md` in `.opalabotcli/skills/`. A project's copy
  is used instead of a skill of the same name that comes with OpalaBot.

The agent needs the `skills` feature (`/features +skills`). Each active skill adds its
description to every request, so activate only what you use. Skills can also come in a plugin:
see *How do I use plugins and hooks?*

## skill-pack :: How do I use the engineering skills (grill-with-docs, tdd, code-review…)?

OpalaBot carries a pack of 26 skills for planning and building software, adapted
from Matt Pocock's MIT-licensed skills. They take you from an idea to tested, reviewed
code in small, deliberate steps.

### Installing

`/load_asset skill grill-with-docs` installs it and what it needs; then activate each one with
`/addskill` (here: `grilling`, `domain-modeling`, `grill-with-docs`).

Installed skills live in `<project>/.opalabotcli/skills/`. `/skills` lists them.

### Running a skill

Type `/`, pick the skill, and write after its name what it should work on:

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
- When a flow says to start fresh, open a **new chat** (`/clear`, or
  `/chat new <name>`); the earlier chats are kept. Do
  **not** use `/clear_project_data`: it erases every chat of the project.
- If a skill answers "installed but not active", activate it with `/addskill <name>`.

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

Rules of thumb for small models:

- activate two or three skills, not all of them;
- prefer surgical edits (`search_code` → `read_content_pos` → `edit_file` or
  `replace_content_range`) over asking for a whole rewritten file — long tool-call JSON gets
  truncated by output limits;
- if the same skill fails twice in a row, stop and change the approach; OpalaBot
  detects that and will tell the assistant to stop redelegating.

## docker-sandbox :: What is the Docker sandbox and how does it work?

> **IMPORTANT: The Docker sandbox is currently an EXPERIMENTAL feature.** It is off by default
> and is for those who want the commands the agent runs to execute in a container instead of
> directly on their machine.

With it on, the agent's commands and Python scripts, and its helpers', run inside a Docker
container. Your own `!` commands keep running on your machine.

- **What is isolated** — the processes the agent starts. The project folder is mounted
  read-write at `/workspace`, and the agent's file tools edit it on your machine as before, so
  the sandbox does not protect the project folder itself.
- **Your files stay yours** — on Linux, commands run with your user, so the files they create
  belong to you.
- **It persists** — there is one container per project (`opalabot-sandbox-<hash>`). Packages
  installed with `pip` stay until it is recreated; run them with `python3 -m <tool>`. System
  packages (`apt-get`) need an image that already has them.
- **Skills** outside the project are mounted read-only, so their scripts still run. Other
  scripts outside the project are refused: copy them into it first.

### Turning it on

`/sandbox on` turns it on for every project, and `/sandbox off` turns it off. `/sandbox` shows
the settings and whether Docker is ready. Download the image with `/sandbox pull`, since the
sandbox never does it in the middle of a command.

`/sandbox image <name>` changes the image (`python:3.12-slim` by default), and
`/sandbox network none` cuts the internet (`bridge` brings it back). Changing either recreates
the container at the next command; `/sandbox recreate` does it by hand. A recreated container
loses what was installed in it.

### Requirements

- **Linux** — Docker Engine running, and your user in the `docker` group
  (`sudo usermod -aG docker $USER`), which only takes effect in a new login session.
- **Windows and macOS** — Docker Desktop running.

## monitors :: What are monitor agents, and how do I use them?

> **IMPORTANT: Monitor agents are currently an EXPERIMENTAL feature.** They work on
> Linux (tested on Ubuntu/GNOME), but the Windows and macOS integrations (notifications,
> start at login) have not yet been tested on real machines, and a wake-up that resumes a
> task with a real model has not been verified end to end. Expect rough edges, keep an eye
> on what your monitors do, and report problems.

A **monitor** watches something in the background and acts when a condition holds: it
shows a **desktop notification**, **wakes a chat** so the assistant continues a task, or
both. Monitors keep running when OpalaBot is closed.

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
  works in the background, and a notification tells you when it finishes; `/resume` opens the
  chat. This suits recurring work, such as *"each time the dollar moves, write a short
  analysis"*.
  The new chat starts empty, so the monitor's instructions must say everything the
  assistant needs.

**Once or every time.** A monitor fires every time its condition holds unless you ask for a
single time (say so in the chat). If you say nothing, a
monitor that wakes the chat it was created in fires once (it is waiting for a task), and
every other monitor keeps firing.

Ask for it in your own words (*"…and open a new chat each time"*). If the chat a monitor should
wake was deleted, the wake-up fails with a notification rather than going to another chat.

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

Monitors run in a small background service, `opalabotcli monitors daemon`, separate from your
sessions. **Start at login** is on by default so your monitors survive a restart (a `systemd
--user` service on Linux, the per-user `Run` key on Windows); `opalabotcli monitors service
uninstall` turns it off. The service stops by itself after a while when there is nothing left to
watch.

- **Tray icon** (optional) — shows that the service is working, with a menu to pause the
  monitors or stop the service. It needs the `tray` extra (`pipx install --force
  "opalabotcli[tray] @ git+https://github.com/opalacoderdev/opalabotcli"`) and, on GNOME, the
  AppIndicator extension. `opalabotcli monitors tray off` turns it off.
- **Notifications** — native ones: the GNOME/KDE notification center on Linux, toasts on
  Windows, Notification Center on macOS. To read what the assistant did, open the project and
  pick the chat with `/resume`.
- **Everything happens in the chat** — a monitor's turn runs on its own and never opens a
  question or approval dialog outside its chat (the new one or the original, as you
  chose). If it needs something from you — an answer, or approval for an action that
  `edit` mode would ask about — it says so in its reply in that chat, and you answer there.
  Nothing is approved for you. So when you ask for a monitor, give the assistant enough
  detail (what to look for, where, how to report it) for it to finish without asking.
- **One turn per chat** — while a background turn is running in a chat, a new message to
  that same chat is refused until it finishes.

### Managing monitors

- **In the chat** — ask the assistant to list, pause or cancel monitors
  (`list_monitors`, `pause_monitor`, `cancel_monitor`).
- **In the terminal** — `opalabotcli monitors list`, `info <id>`, `pause <id>`, `resume <id>`,
  `cancel <id>`, `test <id>`, `daemon --status`, `service status|install|uninstall`, `tray
  status|on|off`, `notify-test`; `/monitors` does the same inside a session.

### Cautions

- Registering a monitor counts as an action: in **edit** mode the assistant asks before
  creating one, and in **plan** mode it cannot. A command monitor runs its command
  repeatedly with nobody watching — read it before approving.
- A monitor that fails five checks in a row stops and notifies you.
- If notifications do not appear, run
  `opalabotcli monitors notify-test`, and check `opalabotcli monitors daemon --status`. The
  service writes a log at `~/.opalabotcli/monitors/daemon.log`.

## agent-teams :: How do I create a team of agents (brainstorms, review loops)?

> **IMPORTANT: Agent teams are currently an EXPERIMENTAL feature.** They have been tested
> with scripted models only; a long session with real models, costs and quality across
> providers have not been verified yet. Expect rough edges, watch the team while it
> works, and report problems.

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

**Following and ending a team.** The terminal shows the team starting and each agent's work as
it happens, and `board.md` can be read at any time. The first **Ctrl+C** while a team works
ends it: the coordinator hands the assistant the best result the board supports, saying what
is incomplete. A second Ctrl+C interrupts the turn.

**Which model the team uses.** Every agent of a team runs on the project's team model
(`/set-team-model <id>`; `none` goes back to the default). Left empty, teams run on the worker
model.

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

**From the catalog.** `/connectors presets` lists the ready-made ones, and
`/connectors add-preset <name>` adds one:

- **Notion, Linear, Sentry** — OAuth: add it, then `/connectors connect notion` opens your
  browser to sign in.
- **GitHub, X (read-only)** — need a token: `/connectors add-preset github --bearer <token>` (a
  GitHub personal access token, or your X app's bearer token).
- **X developer docs, Hugging Face, DeepWiki, Context7** — open, nothing to fill in.
- **Files (a local folder), Fetch** — run on your computer; need Node.js (`npx`) or uv (`uvx`).

**By hand**, for any other server:

```
/connectors add docs https://example.com/mcp --oauth        # sign in through the browser
/connectors add api https://example.com/mcp --bearer <token>
/connectors add local http://127.0.0.1:8000/mcp             # plain http only for localhost
/connectors add-stdio fs -- npx -y @modelcontextprotocol/server-filesystem ~/notes
```

The last form is a program OpalaBot starts on your computer with your permissions: use only
commands you trust. With OAuth, OpalaBot registers itself when the service allows it; for one
that requires an app of yours, add `--client-id <id>`.

**Or just ask the assistant.** With the `connector_setup` feature, say "connect the GitHub MCP
server" or "add a connector for https://example.com/mcp": it registers and connects it, asking
you to approve the change (a local command is shown in full first) and for any token in a
password field. It cannot change the approval policy. See *Can OpalaBot configure itself?*

`/connectors` shows the state of each one, and `/connectors tools <name>` its tools. A server
may offer hundreds: `/connectors tools <name> createPosts,getUsersMe` keeps only those. The
chat's model needs the `connectors` feature.

**Approval.** By default (`always`) every call shows an approval prompt with the
exact arguments — the text of a post, the recipient of a message — even in auto mode. With
`/connectors approval <name> mode`, calls behave like the built-in tools (auto runs, edit asks, plan
blocks). Background monitor turns can never use an `always` connector.

### Your X account

X only accepts sign-in through an app you register with it, and bills API usage to the app's
owner, so OpalaBot does not ship one: you use your own (and pay your own usage).

1. At **developer.x.com**, create a project and an app, and set a spending limit.
2. In the app's **User authentication settings**: OAuth 2.0 on, type **Native App**,
   permissions **Read and write**, and these three callback URLs:
   `http://127.0.0.1:47821/oauth/callback`, `http://127.0.0.1:47822/oauth/callback`,
   `http://127.0.0.1:47823/oauth/callback`.
3. Copy the **OAuth 2.0 Client ID** (a Native App has no secret).
4. Add it, then sign in to X in your browser with `/connectors connect x`:
   `/connectors add x https://api.x.com/mcp --oauth --client-id <id> --scope "tweet.read tweet.write users.read offline.access"`.
   `/connectors scopes x <scopes>` changes the scopes later.

X's own rules still apply: no automated likes or follows, and AI-generated replies need X's
approval; using an MCP server does not change that. To only read, the **X (read-only)**
catalog entry takes your app's bearer token instead.

**Good to know.**

- Tool descriptions and results come from the server; the assistant treats them as data.
- If a connector says it needs authorization, run `/connectors connect <name>`
  again. `/connectors disconnect <name> --forget` deletes the stored credentials.
- `/help /connectors` has every form of the command.

## plugins-hooks :: How do I use plugins and hooks?

**A plugin** is a folder in Claude Code's layout that brings hooks, MCP servers and skills
together:

```
/plugins install ~/my-plugin       # shows the commands it runs, and asks
/plugins                           # the installed ones, and what each brings
/plugins off my-plugin             # on turns it back on; remove deletes it
/plugins approval my-plugin mode   # its tools follow the chat's mode
```

An installed plugin works in every project. Its skills are run as `/<plugin>:<skill>`, and its
MCP tools ask before every call unless you choose `mode`. Agents, commands and other parts
OpalaBot does not use are listed when you install it. The same from the shell:
`opalabotcli plugin install <folder>`.

**A hook** is a command of yours that OpalaBot runs at a fixed moment. They are kept in
`~/.opalabotcli/hooks.json`, never in a project, and `/hooks` lists them:

| Event | When it runs |
|---|---|
| `UserPromptSubmit` | You sent a message: what it prints is added for the agent, and exit code 2 refuses the message |
| `Stop` | The answer is complete: exit code 2 sends the agent back to work |
| `PreCompact`, `PostCompact` | Before and after the conversation is summarised |
| `SessionEnd` | You leave the chat |

This one runs the tests whenever the agent says it is done, and sends it back when they fail:

```json
{"hooks": {"Stop": [{"hooks": [
  {"type": "command", "command": "python -m pytest -q 1>&2 || exit 2", "timeout": 300}
]}]}}
```

`/help /hooks` has the details. Install only plugins, and write only hooks, whose commands you
trust: they run with your permissions.

## editors :: Can I use OpalaBot from my editor?

Yes, from any editor or application that speaks the **Agent Client Protocol** (ACP). Register
an agent in it with the command `opalabotcli` and the argument `acp`; the editor's
documentation says where. The editor starts OpalaBot and talks to it over standard input and
output.

- **It uses the same data**: your models, projects, skills, connectors and plugins.
- **In the editor** you get the answers, the tool calls, the requests for approval, the slash
  commands, and the choice of model, mode and reasoning effort, as far as the editor shows
  them.
- **Set up a model first**, in the terminal: run `opalabotcli` once and use `/quickstart` or
  `/connect`. Those menus need the terminal.

For scripts, `opalabotcli -p "..."` runs one turn and exits.
