"""The optional task list: the `tasks` feature and how the terminal shows it."""

import io

from rich.console import Console

from opalabotcli import terminal as T
from opalabotcli.cli_render import TerminalEventRenderer
from opalabotcli.prompt_profiles import DEFAULT_FEATURES, feature_tool_names


def test_the_task_list_is_off_until_its_feature_is_chosen():
    assert "update_task_list" not in feature_tool_names(DEFAULT_FEATURES)
    assert feature_tool_names(["tasks"]) == {"update_task_list"}


def test_the_terminal_draws_the_steps_as_written(monkeypatch):
    out = io.StringIO()
    monkeypatch.setattr(T, "console", Console(file=out, width=80))
    TerminalEventRenderer().handle({"event": "task_list", "tasks": [
        {"content": "Read [draft]", "status": "completed"},
        {"content": "Rewrite", "status": "in_progress"},
        {"content": "Check", "status": "pending"},
    ]})
    assert [line.strip() for line in out.getvalue().splitlines() if line.strip()] == [
        "✔ Read [draft]", "▸ Rewrite", "○ Check"]
