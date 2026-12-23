<p align="center">
  <img src="icon.png" width="120" alt="OpalaBot logo">
</p>

<h1 align="center">OpalaBot</h1>

<p align="center">
  <strong>OpalaBot: a complete, free and open-source AI bot for your desktop and terminal.</strong><br>
  It reads and edits files, runs commands, searches the web, writes code and documents,<br>
  and keeps watch with background monitors, on a local model or on a provider you choose.<br>
  Site: <a href="https://opalacoderdev.github.io/opalabot/">opalacoderdev.github.io/opalabot</a>
</p>

<p align="center">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-6d5ce8">
  <img alt="Platforms: Ubuntu 24.04, Ubuntu 26.04 and Windows 11" src="https://img.shields.io/badge/platform-Ubuntu%2024.04%20%7C%2026.04%20%7C%20Windows%2011-6d5ce8">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-6d5ce8">
  <img alt="Interface: English and Brazilian Portuguese" src="https://img.shields.io/badge/UI-English%20%7C%20Portugu%C3%AAs-6d5ce8">
</p>

<p align="center">
  <a href="#-install">Install</a> ·
  <a href="#-quick-start">Quick start</a> ·
  <a href="#-features">Features</a> ·
  <a href="#%EF%B8%8F-command-line-interface">CLI</a> ·
  <a href="#%EF%B8%8F-development">Development</a> ·
  <a href="#-feedback-and-bug-reports">Feedback</a>
</p>

<p align="center">
  <img src="docs/images/workspace-studio.png" alt="OpalaBot Studio layout: a Markdown file in the editor with its live preview, the agent chat and the integrated terminal" width="100%">
  <br>
  <sub>The <b>Studio</b> layout: editor and live preview on top, the agent chat and the integrated terminal below.</sub>
</p>

> [!NOTE]
> **Everything runs on your machine.** There is no account, no subscription and no telemetry.
> Use a local model through [Ollama](https://ollama.com), bring your own API key for a third-party provider, or sign in to [OpenRouter](https://openrouter.ai) with OAuth.

---

## Contents

- [Features](#-features)
- [How it works](#-how-it-works)
- [Install](#-install)
- [Quick start](#-quick-start)
- [The workspace](#%EF%B8%8F-the-workspace)
- [Monitors](#-monitors)
- [Connectors (MCP)](#-connectors-mcp)
- [Command-line interface](#%EF%B8%8F-command-line-interface)
- [Uninstall](#%EF%B8%8F-uninstall)
- [Feedback and bug reports](#-feedback-and-bug-reports)
- [Development](#%EF%B8%8F-development)
- [Security and credentials](#-security-and-credentials)
- [Contributing](#-contributing)
- [License](#-license)

---

## ✨ Features

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>🤖 An agent that does the work</h3>
      Tools for files, code search, the shell, the web and office documents, plus <b>skills</b> and <b>helper agents</b> for specialised work.
    </td>
    <td width="50%" valign="top">
      <h3>🔒 Local and private</h3>
      Local models through Ollama, or external providers configured with your own key. Your projects stay in your folders.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h3>🛡️ You stay in control</h3>
      Choose how much the agent may do on its own (<code>auto</code>, <code>edit</code> or <code>plan</code>). Agent turns are checkpointed, so changes can be reviewed and undone.
    </td>
    <td valign="top">
      <h3>⏰ Background monitors</h3>
      Watch a page, a file, a command or a timer, then notify you or wake a chat. Monitors keep running while the window is closed.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h3>🧑‍💻 A complete workspace</h3>
      Editor, terminal, Git, and Markdown, HTML and PDF previews, in several layouts.
    </td>
    <td valign="top">
      <h3>📄 Documents and LaTeX built in</h3>
      Word, PowerPoint and PDF output, plus LaTeX with SyncTeX preview and local Tectonic compilation, as one capability among many.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h3>⌨️ Command-line interface</h3>
      The same agent, projects and skills in a terminal, with no desktop window.
    </td>
    <td valign="top">
      <h3>🌐 Bilingual interface</h3>
      English and Brazilian Portuguese.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h3>🔑 OpenRouter sign-in (OAuth)</h3>
      Connect <a href="https://openrouter.ai">OpenRouter</a> with your browser instead of pasting a key. OpalaBot creates the key through OAuth (PKCE) and adds a free model to start with.
    </td>
    <td valign="top">
      <h3>🔌 Connectors (MCP)</h3>
      External services through MCP servers, with OAuth, tokens or local commands.
    </td>
  </tr>
</table>

---

## 🧭 How it works

OpalaBot has **two front-ends and one agent engine**. The desktop window and the command-line interface drive the same agent. The agent works on your project folder and talks only to the model provider you configured.

```mermaid
flowchart TB
    subgraph machine["Your machine"]
        GUI["🖥️ Desktop window"] -->|HTTP + streamed events| Server["Local server"]
        Server --> Engine["Agent engine"]
        CLI["⌨️ Terminal CLI"] --> Engine
        Daemon["⏰ Monitor service"] -.->|wakes a chat| Engine
        Engine --> Agent["Main agent<br/>+ helper agents and skills"]
        Agent --> Tools["Tools: files · shell · web · documents · Git"]
        Tools --> Project[("📁 Your project")]
    end
    Agent <-->|your key, or none| Provider["Ollama (local)<br/>or a provider you configure"]
```

The architecture and design decisions are documented in [PROJECT_DESIGN.md](PROJECT_DESIGN.md).

---

## 📦 Install

### Supported systems

| Operating system | Supported versions |
|------------------|--------------------|
| 🐧 Ubuntu        | 24.04 and 26.04 (x86_64/amd64) |
| 🪟 Windows       | Windows 11 |

The installer downloads the current OpalaBot Community release from GitHub Releases, extracts it into your user profile and creates shortcuts. It does **not** require administrator privileges.

### Ubuntu

Open a terminal and run:

```bash
curl -fsSL https://raw.githubusercontent.com/opalacoderdev/opalabot/main/install.sh | bash
```

<details>
<summary>Prefer to inspect the script first?</summary>

```bash
curl -fsSL https://raw.githubusercontent.com/opalacoderdev/opalabot/main/install.sh -o install.sh
less install.sh
bash install.sh
```

</details>

| What                | Where |
|---------------------|-------|
| Application         | `~/.local/share/OpalaBot` |
| Command             | `~/.local/bin/opalabot` (symlink) |
| Desktop launcher    | `~/.local/share/applications/opalabot.desktop` |

### Debian / Ubuntu 22.04+ / Linux Mint 21+ (`.deb`)

Download `opalabot_<version>_amd64.deb` from [GitHub Releases](https://github.com/opalacoderdev/opalabot/releases/latest) and install it with:

```bash
sudo apt install ./opalabot_*_amd64.deb
```

### Windows

Open PowerShell and run:

```powershell
irm https://raw.githubusercontent.com/opalacoderdev/opalabot/main/install.ps1 | iex
```

<details>
<summary>Prefer to inspect the script first?</summary>

```powershell
Invoke-WebRequest https://raw.githubusercontent.com/opalacoderdev/opalabot/main/install.ps1 -OutFile install.ps1
Get-Content .\install.ps1
.\install.ps1
```

</details>

The application is installed under `%LOCALAPPDATA%\OpalaBot`. The installer adds its executable directory to the user `PATH` and creates shortcuts on the Desktop and in the Start menu.

Alternatively, download `OpalaBot-windows-x64-setup.exe` from the [latest release](https://github.com/opalacoderdev/opalabot/releases/latest) and run it. It installs for your user only, without administrator rights, under `%LOCALAPPDATA%\Programs\OpalaBot`, and is removed from **Settings › Apps › Installed apps**. Install with only one of the two methods: they use different folders.

### Command line only

To install the agent without the desktop window:

```bash
uv tool install opalabot     # or: pip install opalabot
```

The desktop application needs the `gui` extra: `pip install "opalabot[gui]"`. LaTeX compilation uses a `tectonic` found on your `PATH`.

---

## 🚀 Quick start

```mermaid
flowchart LR
    A["1 · Open or create<br/>a project"] --> B["2 · Connect<br/>a model"] --> C["3 · Choose it for<br/>the project"] --> D["4 · Ask the agent"]
```

1. **Open or create a project.** A project is a folder on your disk. Use the **+** (new project) or the folder (import) button in the explorer.
2. **Connect a model.** Open **Connections and models** in the left activity bar.
   - **Ollama:** click **Load from Local Ollama** to add the models your Ollama server already has.
   - **OpenRouter, without copying a key:** click **Sign in with OpenRouter**. Your browser opens OpenRouter's authorization page; once you approve, OpalaBot receives a key of your own through OAuth (PKCE, on a `127.0.0.1` callback) and adds the free model `openrouter/free`, ready to use.
   - **Another hosted provider:** use **Manage Connections…** to add the provider and your API key, then **Add Model**.
3. **Choose it for the project** in the **Orchestrator** selector at the top of the chat.
4. **Ask.** For example: *"Add unit tests for `src/clean.py` and run them"*, *"Summarise the changes since the last commit"* or *"Fix the compilation errors in chapter 3"*.

<p align="center">
  <img src="docs/images/model-catalog.png" alt="The Edit Models / Providers dialog with a local Ollama model in the catalog" width="85%">
  <br>
  <sub>The model catalog. Each model sits under a provider connection that holds its credentials.</sub>
</p>

---

## 🖥️ The workspace

The layout selector at the right end of the status bar switches between layouts, so you can give the chat, the files or the terminal the space they need. Next to it, three buttons show and hide the workspace files, the terminal and the chat within the current layout (Ctrl+J and Ctrl+T toggle the last two). The activity bar on the left holds the sidebar views (Explorer, Source Control), the chat button and the tools.

| Layout | What it shows |
|--------|---------------|
| **IDE** | The editor and its preview, with the workspace files, the chat and the terminal around it |
| **Chat** | The conversation, with the chat history and project explorer beside it |
| **Chat with bottom panel** | The chat plus the output, problems, agent-thinking and terminal panel |
| **Studio** | Editor and preview on top, chat and terminal below (screenshot at the top of this page) |
| **Study** | A PDF reader: the PDF fills the window and the chat is on the right, to ask about what you read; the PDF toolbar's list button shows its outline (sections and subsections) |
| **CLI** | The terminal fills the window; the workspace files and the chat expand beside it |
| **Review** | The changed files next to the editor, to stage, discard or restore an agent checkpoint |

<p align="center">
  <img src="docs/images/layout-chat.png" alt="OpalaBot Chat layout: chat history and project explorer on the left, the chat with model selectors on the right" width="100%">
  <br>
  <sub>The <b>Chat</b> layout, with the orchestrator model and web search toggle at the top of the conversation.</sub>
</p>

The window also includes:

- **Source control:** Git status, diffs, staging and commits.
- **Previews:** Markdown, HTML and PDF.
- **LaTeX:** PDF preview with SyncTeX forward and inverse search, and local compilation with Tectonic.
- **Reading and voice tools:** PDF annotations, a PDF presentation mode, dictation in the chat, read-aloud, and translating or asking about a selected excerpt.

These editor features belong to the window and have no terminal equivalent.

---

## ⏰ Monitors

A monitor is a background watcher. You define **what** to check (a timer, a web page, a command, a file, or a question for the model), **when** to check it, and **what to do** when the condition holds: show a system notification, wake the chat that asked for it, or both.

Ask for one in the chat, for example *"tell me whenever the dollar moves 10 cents"*, or create one in the **Monitors** panel. Monitors run in a service of their own, so they keep working while OpalaBot is closed. That service can start at login.

<p align="center">
  <img src="docs/images/monitors.png" alt="The Monitors panel, showing the monitor service status, a start-at-login option and the list of monitors" width="85%">
</p>

From a terminal, `opalabotcli monitors` (or `/monitors` inside the CLI) lists and manages them.

---

## 🔌 Connectors (MCP)

Connectors let the assistant use external services through [MCP](https://modelcontextprotocol.io) (Model Context Protocol) servers. Whatever tools a server offers become tools of the chat agent.

**Add one:** open **Connectors** (cable icon in the activity bar) → **Add connector**.

- **From the catalog**: pick an entry and fill in what it asks for. OAuth services (Notion, Linear, Sentry) open your browser to sign in as soon as you save. Services that need a token (GitHub, X read-only) ask for it. Open ones (X developer docs, Hugging Face, DeepWiki, Context7) need nothing. Local ones (a folder of your files, web fetching) need Node.js or uv.
- **By hand**, for any other server:
  - **Remote or local URL**: the server's `https://…/mcp` address (plain `http://` only for `localhost`), with OAuth, a bearer token or no authentication. For OAuth, OpalaBot registers itself automatically when the server allows it. Otherwise enter the client id of an app you registered with the service, and optionally the scopes to request.
  - **Local command (stdio)**: the command that starts the server and its arguments, one per line, plus any environment variables it needs.

Then click **Connect** and choose, under **Tools the agent may use**, which of the server's tools the assistant may hold.

**Approval.** By default every call shows an approval prompt with its exact arguments, even in auto mode (**Always ask**). **Follow the chat mode** makes calls behave like the built-in tools.

**Your X account.** X only accepts sign-in through an app you register with it, and bills API usage to that app's owner, so OpalaBot does not ship one. To let the assistant read and post on your account:

1. At [developer.x.com](https://developer.x.com), create a project and an app, and set a spending limit (usage is billed to you).
2. Under *User authentication settings*, configure:
   - OAuth 2.0 on;
   - type **Native App**;
   - permissions **Read and write**;
   - callback URLs `http://127.0.0.1:47821/oauth/callback`, `http://127.0.0.1:47822/oauth/callback` and `http://127.0.0.1:47823/oauth/callback`.
3. Copy the app's **OAuth 2.0 Client ID**. A Native App has no secret.
4. In OpalaBot, add a connector by hand:
   - URL `https://api.x.com/mcp`;
   - authentication **OAuth**;
   - your client id;
   - scopes `tweet.read tweet.write users.read offline.access`;
   - approval **Always ask**.

   Save, then sign in to X in the browser.

X's own rules still apply: no automated likes or follows, and AI-generated replies need X's approval. For reading only, the **X (read-only)** catalog entry takes your app's bearer token instead.

From a terminal, `/connectors` inside the CLI does the same (`/help /connectors`).

---

## ⌨️ Command-line interface

The same agent, projects and skills, in a terminal instead of a window.

### Usage

```bash
cd my-thesis
opalabot --cli                       # interactive session for the project in this folder
opalabot --cli --here                # register this folder as a new project first
opalabot --cli --project my-thesis   # pick a project by name

opalabot -p "fix the compilation errors in chapter 3"   # one turn, then exit
echo "summarise the changes" | opalabot -p -            # prompt from standard input
```

| While a session runs | |
|---|---|
| Streaming | The answer streams as the model writes it, opened by `⏺`. Tool calls appear as `⏺ tool_name(...)` with their results under `⎿`, and reasoning is dimmed. A spinner above the input says what the agent is doing (thinking, writing, running a tool) and for how long. |
| Shell commands | `!git status` runs the command in your shell (PowerShell on Windows, `$SHELL` elsewhere) in the project folder, without asking the model, and shows its output. The command and its output go to the agent with your next message, so you can ask about them. |
| Quieter output | `/thoughts off` and `/tools off` |
| Interrupting | `Ctrl+C` interrupts the running turn without ending the session. What the agent had already written is kept, and `/continue` continues from there. |
| Permissions | In `edit` mode the agent asks for permission in the terminal before each change. In `plan` mode it presents the plan for approval. |
| Help | `/help` lists the commands by section with their arguments. `/help <command>` shows worked examples, such as `/help /models`, `/help /providers` or `/help /chat`. |

Beyond the commands shared with the desktop chat, the terminal adds `/resume` (reopen an earlier chat from a list), `/chat` (list, create and switch conversations), `/model` and `/effort` (this chat's model and reasoning effort, from a menu), `/continue` (the interrupted turn), `/compile` and `/cost`. The names a Claude Code user types by habit work too: `/clear` (also `/new`, `/reset`) starts a new conversation and keeps the old ones, `/rename` names the current chat, and `/plan`, `/status`, `/mcp`, `/login` and `/rewind` are aliases of the OpalaBot commands that do the same job. `/alias` lists them and adds your own. `/clear_project_data` erases the project's memory and every chat.

### Registering a model

A usable model is two records: a **provider connection** that holds the credentials, and a **catalog entry** that names a model under it. Both can be managed from any text front-end.

```mermaid
flowchart LR
    P["Provider connection<br/>/providers add<br/>credentials + API base"] --> M["Catalog entry<br/>/models add<br/>model name + capabilities"] --> S["Project<br/>/set-main-model"]
```

```bash
/providers add label="Ollama Gil" provider=ollama api_base=http://192.168.0.10:11434/v1
/providers add label="OpenAI" provider=openai api_key=sk-...
/providers login openrouter                   # sign in to OpenRouter with OAuth, adds openrouter/free
/providers                                    # list connections

/models add name=gemma4:26b connection=ollama-gil num_ctx=65000 supports_thinking=true
/models list                                  # the catalog
/models show ollama/gemma4:26b
/models set ollama/gemma4:26b profile=concise features=web,read,write,commands,latex
/models remove ollama/gemma4:26b

/set-main-model ollama/gemma4:26b             # point this project at it
```

Any of these also runs as a one-shot, so a machine can be set up from a script:

```bash
opalabot -p '/providers add label="Ollama Gil" provider=ollama api_base=http://192.168.0.10:11434/v1'
opalabot -p '/models add name=gemma4:26b connection=ollama-gil num_ctx=65000'
```

> [!TIP]
> `/set-main-model` only stores an id. Without a catalog entry behind it there is no API base, no key and no capabilities. An unrecognised field is refused rather than guessed at, so a typo cannot become an invisible setting. To forward a parameter to the provider, write it as `extra.<name>`, for example `extra.keep_alive=30m`.

---

## 🗑️ Uninstall

Uninstalling keeps your settings, chats, caches, credentials and project directories by default. **Project directories are never removed.**

| Installation | How to uninstall |
|--------------|------------------|
| Ubuntu (`install.sh`) | `opalabot-uninstall`. Add `--purge` to also remove the global OpalaBot data directory. |
| Debian / Ubuntu / Mint (`.deb`) | `sudo apt remove opalabot` |
| Windows | **Settings › Apps › Installed apps › OpalaBot**, or **Uninstall OpalaBot** in the Start menu. The PowerShell `-Purge` switch removes global application data after confirmation. |

<details>
<summary>Older installations without an uninstall command</summary>

Ubuntu:

```bash
curl -fsSL https://raw.githubusercontent.com/opalacoderdev/opalabot/main/uninstall.sh | bash
```

Windows:

```powershell
irm https://raw.githubusercontent.com/opalacoderdev/opalabot/main/uninstall.ps1 | iex
```

</details>

---

## 💬 Feedback and bug reports

- **Suggestions, criticism and feature ideas:** use the [OpalaBot feedback form](https://forms.gle/MsfYN4Yx9Cy8QNAR6), also available inside OpalaBot under **Settings › About › Send feedback (form)**.
- **Bugs:** use **Settings › About › Send feedback on GitHub**. The application opens a pre-filled issue at the [OpalaBot issue tracker](https://github.com/opalacoderdev/opalabot/issues) with version and runtime information. Nothing is submitted automatically, so review the issue and remove private information before publishing it.

---

## 🛠️ Development

Requirements: **Python 3.11 or newer**, **Node.js/npm** and **Git**.

<details open>
<summary><b>Bash (Ubuntu)</b></summary>

```bash
git clone https://github.com/opalacoderdev/opalabot.git
cd OpalaBot
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
npm install --prefix ./gui_src
npm run build --prefix ./gui_src
python main.py
```

</details>

<details>
<summary><b>PowerShell (Windows)</b></summary>

```powershell
git clone https://github.com/opalacoderdev/opalabot.git
cd OpalaBot
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
npm install --prefix .\gui_src
npm run build --prefix .\gui_src
python .\main.py
```

If script execution is disabled for the current PowerShell process, run `Set-ExecutionPolicy -Scope Process Bypass` before activating the virtual environment.

</details>

### Project layout

| Path | What lives there |
|------|------------------|
| [`opalabot/`](opalabot/) | Python backend: local server, agent engine, tools, CLI, monitors |
| [`agenticblocks/`](agenticblocks/) | The AgenticBlocks agent framework, first-party source in this repository |
| [`gui_src/`](gui_src/) | React/Vite desktop interface |
| [`skills/`](skills/) | Built-in agent skills |
| [`tests/`](tests/) | Test suite |
| [`docs/`](docs/) | Specifications, knowledge base and images |

### Build and test

| Task | Command |
|------|---------|
| Run the test suite (from the repository root) | `python -m pytest` |
| Rebuild only the web interface | `npm run build --prefix gui_src` |
| Packaged desktop build on Windows | `.\build_exe.ps1` |
| Packaged desktop build on Ubuntu | `bash ./build_exe.sh` |

The build scripts install the build dependencies, build the React/Vite interface, download pinned Tectonic and Pandoc releases, and package the application with PyInstaller. Outputs are written under `dist/`.

<details>
<summary><b>Release publishing (maintainers only)</b></summary>

The `binpacking.ps1` and `binpacking.sh` scripts package an existing build and upload it over SSH. They intentionally contain no server address, username, credential or private server path. Maintainers must provide:

- `OPALABOTCLI_RELEASE_HOST`
- `OPALABOTCLI_RELEASE_USER`
- `OPALABOTCLI_RELEASE_DIR`

Authentication is handled by the local SSH client, preferably with an SSH key or agent. Credentials must never be committed to the repository.

</details>

---

## 🔐 Security and credentials

- API keys configured in the application are local user data and must not be committed.
- Connector secrets (tokens, header values, environment variables) and OAuth credentials stay on your machine in owner-only files; the Connectors panel never shows a stored secret again.
- Environment files, private keys, credentials, databases, logs, build outputs and local runtime data are excluded by `.gitignore`.
- Report a suspected leaked credential privately to the maintainers. Revoke and rotate any credential that may have entered Git history: deleting it only from the latest commit is not enough.

---

## 🤝 Contributing

OpalaBot is open source under the MIT License, but the repository does **not** accept pull requests or code contributions from third parties.

To request a feature or report a bug, please **[open an issue](https://github.com/opalacoderdev/opalabot/issues)** describing what you would like to see. The maintainer will review and prioritise requests.

---

## 📜 License

OpalaBot is available under the [MIT License](LICENSE).

If you would like to support its maintenance, **Settings › About** has a donation link. Donations are voluntary and do not unlock any feature.
