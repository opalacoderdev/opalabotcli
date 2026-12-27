# Roadmap and hand-off

Where OpalaBot CLI stands and what comes next, for whoever picks up the work in a new
session. Read [PROJECT_DESIGN.md](../../PROJECT_DESIGN.md) §0 and
[gui_cli_contract.md](gui_cli_contract.md) first; this file only orders the work.

## Context

- This repository is an experiment: OpalaBot's agent extracted as a command-line tool,
  later driven by a separate GUI (`opalatex_gui`, see *Next*) over ACP and MCP.
- **The existing repositories are off limits.** Do not change OpalaTex
  (`~/lab/OpalaTex`) or OpalaBot (`~/lab/opalabot`, the Windows copy) for this work,
  and never write to OpalaBot's data folder `~/.opalabot` (`opalabotcli import` only
  reads it).
- Public at <https://github.com/opalacoderdev/opalabotcli>, branch `main`. The site is
  <https://opalacoderdev.github.io/opalabotcli/>, built from `site/`.

## Done (2026-12-23)

- Stage A: the desktop app, the cloud mirror and the window integrations removed.
- The rename to `opalabotcli`: data folder `~/.opalabotcli`, `OPALABOTCLI_*` variables,
  its own monitor service ids. `opalabotcli import` brings over OpalaBot's catalog,
  keys and connectors. `opalabotcli --version --json` reports the contract version.
- `opalabotcli acp` (contract §3.8): sessions, permissions, session MCP servers, config
  options, commands, usage, plan (the optional `tasks` feature), the session title and
  the client's `fs/*` methods.
- The system does not idle-sleep during a turn longer than 20 seconds, WSL included.
- `/connect`: provider, sign-in or key, model from the provider's list.
- Images and documents in a terminal message: `@path`, and `Alt+V` to paste an image.
- Plugins in Claude Code's layout (`/plugins`, `opalabotcli plugin`; PROJECT_DESIGN §2.28.1).
- Turn hooks `UserPromptSubmit`, `Stop` and `SessionEnd` (PROJECT_DESIGN §2.28).
- MCP servers' `instructions` reach the prompt (contract §6).
- Linux quick start installs Ollama for the user, with no `zstd` program and no sudo.
- The quick-start model holds the `catalog` tools: it can add providers and models.
- `/profile`, `/num-ctx`, `/thinking`, `/features`, `/temperature`.
- `/sandbox`, `/image-gen`, `/prompt-prefix`, `/memory`, `/web-search` and `/connectors scopes`: the settings that
  only had a dialog.
- A click on a monitor's notification or on the tray opens a terminal window; messages name
  commands instead of the window's controls.
- README and site. `.github/workflows/site.yml` publishes `site/` to `gh-pages` when it
  changes on `main`.
- The MCP connectors identify themselves with this project's own OAuth client document.
  Sign-ins made under OpalaBot's need that one to stay published on its site.
- The quick start lets the user pick the local model from a list (contract §13).
- `opalabotcli setup local --list|--model <id> [--json]`: the same list for the GUI
  (contract §13). `setup status` and `setup features` tell it what is set up and turn on a
  model's file tools (contract 0.2).
- `/guide`, and the guide rewritten for the CLI in both languages, checked against the
  program by `tests/test_tutorial.py` (PROJECT_DESIGN §2.11).

## Next, in order

1. **`llama-server` fallback** (contract §13), where Ollama cannot be installed. Put off by
   the user on 2026-12-27 until the GUI needs it.
2. `opalatex_gui`, by the stages of [opalatex_gui_plan.md](opalatex_gui_plan.md), in
   `~/lab/opalatex_gui` (local only for now).

## Working notes

- `bin/tectonic` (57 MB) left the tree with stage A; only the history still holds it.
- Tests: `.venv/bin/python -m pytest -q -n 8 --timeout=180`. Five failures predate the
  extraction and are not regressions: `test_mcp_plugins.py::test_gmail_server_pure_helpers`,
  `test_mcp_plugins.py::test_shipped_zips_match_their_sources`,
  `test_connector_admin_tools.py::test_a_preset_asks_for_its_secret_and_takes_plain_values_as_arguments`,
  `test_office_converter.py::test_discovery_on_windows_reads_the_installer_location`,
  `test_speech_phonemizer_discovery.py::test_the_directory_the_installer_recorded_is_loaded_by_full_path`.
- Commits use the identity in the project's history, `Gilzamir Gomes <dev@opalacoder.com>`
  (the repository has none configured): `git -c user.name=... -c user.email=... commit`.
- The installed `gh` is old: change a repository's visibility with
  `gh api -X PATCH repos/<owner>/<repo> -f visibility=...`.
- A real turn with the local model can be driven without the REPL: a scratch
  `OPALABOTCLI_HOME`, a copy of `sessions.db`, and `agent_stdin.handle_run` with an input
  transport. That is how the catalog tools were checked with `lfm2.5-thinking`.
