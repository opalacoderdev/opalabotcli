<p align="center">
  <img src="icon.png" width="110" alt="OpalaBot logo">
</p>

<h1 align="center">OpalaBot CLI</h1>

<p align="center">
  A project-centric coding and writing agent for the terminal.<br>
  Site and quick start: <a href="https://opalacoderdev.github.io/opalabotcli/">opalacoderdev.github.io/opalabotcli</a>
</p>

<p align="center">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-6d5ce8">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-6d5ce8">
  <img alt="Status: early release" src="https://img.shields.io/badge/status-early%20release-6d5ce8">
</p>

OpalaBot CLI reads, writes and runs things in your project folder. You can start for free
with a small model on your own computer, through Ollama, or register any provider you
already use. It asks before it changes anything you did not authorise, and an editor or a
graphical client can drive it over the Agent Client Protocol.

It is the agent of the [OpalaBot](https://github.com/opalacoderdev/opalabot) desktop app,
taken out of the window and kept as a command-line tool. The desktop app is unchanged.

## Install

You need Python 3.11 or newer and about 1 GB of disk for the dependencies.

```bash
pipx install "git+https://github.com/opalacoderdev/opalabotcli"
# or
uv tool install "git+https://github.com/opalacoderdev/opalabotcli"
```

`opalabotcli --version` should print `OpalaBot CLI 0.1.0`.

## First run

Run `opalabotcli`. With no model registered yet it opens a short menu:

- **Local Ollama**: free and private. On Linux it installs Ollama for your user, with no
  administrator password. You pick a small model from a list (0.7 to 4.6 GB) that shows
  its memory use and licence. Windows and macOS use Ollama's own installer. It runs on a CPU, slowly; a GPU helps.
- **OpenRouter**: sign in in the browser and use its free models.
- **OpenCode Go**: use your OpenCode Go subscription.
- Or register a provider and a model yourself, or skip for now.

`/quickstart` opens the same menu later.

Then open a project in the folder you want to work on:

```bash
cd ~/my-project
opalabotcli --here
```

Type what you want, in your own language. Each tool call shows up as `● tool(...)` with its
result under it. A few commands you will use often:

| Command | What it does |
|---|---|
| `/help`, `/help <command>` | The commands, and one command's examples |
| `/mode` | `auto`, `plan` (proposes and waits) or `edit` (asks before each change) |
| `/model`, `/effort` | The model this chat runs on, and how hard it thinks |
| `/profile`, `/num-ctx`, `/features` | The model's prompt profile, context window and tool groups |
| `/clear`, `/resume` | A new chat; an earlier one |
| `/undo` | Revert the agent's last change |
| `Ctrl+C`, `/continue` | Stop the running turn; continue it |

You can also ask the agent to set things up, for example "add an OpenRouter connection
and use its free model in this chat". It asks for your approval, and for the key in a
password field, so the key never goes through the model.

## Scripts and editors

```bash
opalabotcli -p "fix the compilation errors in chapter 3"   # one turn, then exit
git diff | opalabotcli -p -                                  # the prompt from stdin
opalabotcli acp                                              # serve an ACP client on stdio
opalabotcli setup local --list                               # local models; --model <id> installs one
opalabotcli setup status                                     # version, contract and default model
opalabotcli setup features --model <id> --add read,write     # turn a model's features on
```

What `opalabotcli acp` offers a client, and what it does not offer yet, is in
[docs/specs/gui_cli_contract.md](docs/specs/gui_cli_contract.md).

## Coming from the OpalaBot desktop app

`opalabotcli import --dry-run` lists what it would bring over: the model catalog, provider
connections, API keys and MCP connectors. `opalabotcli import` copies them. OpalaBot's own
data folder is only read. The two programs keep separate data folders (`~/.opalabot` and
`~/.opalabotcli`), so both can be installed side by side.

## Learn more

- `/help` inside the CLI lists every command, and `/guide` opens the usage guide.
- [The guide](opalabotcli/guides/tutorial.en.md) ([Portuguese](opalabotcli/guides/tutorial.pt.md))
  covers models and providers, prompt profiles, local models, undo, skills, MCP connectors,
  plugins and hooks, monitors, agent teams and use from an editor.
- [PROJECT_DESIGN.md](PROJECT_DESIGN.md) explains how it is built and why.
- Bugs and requests: [issues](https://github.com/opalacoderdev/opalabotcli/issues). Please
  include the command you ran and what it printed.

## Development

```bash
git clone https://github.com/opalacoderdev/opalabotcli
cd opalabotcli
python -m venv .venv
.venv/bin/pip install -e . -r requirements.txt pytest pytest-xdist pytest-timeout
.venv/bin/python -m pytest -n 8 --timeout=180
```

`agenticblocks/` is the agent framework, kept in this repository as first-party code.

## License

MIT. See [LICENSE](LICENSE).
