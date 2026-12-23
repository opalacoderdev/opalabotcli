"""run_command's shell: PowerShell by default on Windows, cmd on request, sh elsewhere.

A model without file tools writes files through this shell. On Windows it used
to be cmd.exe, which ran only the first line of a multi-line `echo ... > file`,
wrote nothing and reported exit code 0.
"""
import asyncio
import json
import os
import sys
from types import SimpleNamespace

import pytest

windows_only = pytest.mark.skipif(os.name != "nt", reason="Windows shells")


def _call(tool, *args, **kwargs):
    return asyncio.run((getattr(tool, "_func", None) or tool)(*args, **kwargs))


def _result(raw):
    return json.loads(json.loads(raw)["result"])


@pytest.fixture
def project(tmp_path, monkeypatch):
    from opalabotcli import sandbox_config
    from opalabotcli.tools import set_project_context

    monkeypatch.setattr(sandbox_config, "is_enabled", lambda: False)
    set_project_context(SimpleNamespace(project_path=str(tmp_path)))
    return tmp_path


# --- which shell runs (pure; every platform) ---------------------------------

@pytest.mark.parametrize("shell,expected", [("", "powershell"), ("PowerShell", "powershell"), ("cmd", "cmd")])
def test_windows_defaults_to_powershell_and_accepts_cmd(shell, expected):
    from opalabotcli.tools import _command_shell

    assert _command_shell(shell, windows=True, sandbox=False) == expected


@pytest.mark.parametrize("windows,sandbox", [(False, False), (True, True)])
def test_sh_hosts_refuse_a_windows_shell_by_name(windows, sandbox):
    from opalabotcli.tools import _command_shell

    assert _command_shell("", windows=windows, sandbox=sandbox) == "sh"
    with pytest.raises(ValueError) as error:
        _command_shell("powershell", windows=windows, sandbox=sandbox)
    assert "/bin/sh" in str(error.value)


def test_an_unknown_shell_is_refused_with_the_choices():
    from opalabotcli.tools import _command_shell

    with pytest.raises(ValueError) as error:
        _command_shell("bash", windows=True, sandbox=False)
    assert 'shell="powershell"' in str(error.value) and 'shell="cmd"' in str(error.value)


def test_the_description_names_the_shell_and_the_file_tool_rule():
    from opalabotcli.tools import _run_cmd_desc

    assert "When write_file is among your tools" in _run_cmd_desc
    assert "NEVER use echo/printf/cat to write file content" not in _run_cmd_desc
    assert "SHELL:" in _run_cmd_desc


# --- edit-mode approval ------------------------------------------------------

@pytest.mark.parametrize("command,read_only", [
    ("dir", True),
    ("Get-ChildItem -Recurse", True),
    ("echo $(Remove-Item x)", False),
    ("dir & del x", False),
    ("Get-Content a; Remove-Item b", False),
    ("type a > b", False),
    ("dir\nRemove-Item x", False),
    ("Remove-Item x", False),
])
def test_only_a_plain_read_command_skips_approval(command, read_only):
    from opalabotcli.tools import _is_read_only_shell_command

    assert _is_read_only_shell_command(command) is read_only


# --- PowerShell (Windows) ------------------------------------------------------

@windows_only
def test_a_multi_line_here_string_writes_the_file_verbatim(project):
    from opalabotcli.tools import run_command

    text = "\\documentclass{book}\nA ``citação'' e $x^2$.\n\\end{document}"
    result = _result(_call(run_command, f"@'\n{text}\n'@ | Set-Content -Path main.tex"))
    assert result["exit_code"] == 0, result
    written = (project / "main.tex").read_text(encoding="utf-8-sig")
    assert written.replace("\r\n", "\n").rstrip("\n") == text


@windows_only
def test_accented_output_and_redirection_are_utf8(project):
    from opalabotcli.tools import run_command

    result = _result(_call(run_command, 'echo "Limitações"\necho "Seção" > out.txt'))
    assert result["stdout"] == "Limitações"
    assert (project / "out.txt").read_bytes().decode("utf-8-sig").strip() == "Seção"


@windows_only
def test_exit_codes_follow_the_last_statement(project):
    from opalabotcli.tools import run_command

    exe = sys.executable
    assert _result(_call(run_command, f'& "{exe}" -c "import sys; sys.exit(3)"'))["exit_code"] == 3
    assert _result(_call(run_command, f'& "{exe}" -c "import sys; sys.exit(3)"\necho ok'))["exit_code"] == 0
    failed = _result(_call(run_command, "Get-Content missing.txt"))
    assert failed["exit_code"] == 1 and failed["stderr"]
    assert "CLIXML" not in failed["stderr"]


@windows_only
def test_a_chain_with_and_and_gets_a_hint(project):
    from opalabotcli.tools import run_command

    result = _result(_call(run_command, "cd . && echo ok"))
    assert result["exit_code"] != 0
    assert "if ($?)" in result["hint"]
    assert result["stdout"] == ""


@windows_only
def test_a_quoted_program_path_gets_a_hint(project):
    from opalabotcli.tools import run_command

    result = _result(_call(run_command, f'"{sys.executable}" -c "print(1)"'))
    assert result["exit_code"] != 0
    assert "& " in result["hint"]


# --- cmd (Windows) -----------------------------------------------------------------

@windows_only
def test_cmd_runs_a_one_line_command(project):
    from opalabotcli.tools import run_command

    result = _result(_call(run_command, "echo hi && echo there", shell="cmd"))
    assert result["exit_code"] == 0
    assert result["stdout"].split() == ["hi", "there"]


@windows_only
def test_cmd_refuses_a_multi_line_command_instead_of_dropping_lines(project):
    from opalabotcli.tools import run_command

    command = 'echo "\\documentclass{book}\n\\end{document}" > main.tex'
    with pytest.raises(ValueError) as error:
        _call(run_command, command, shell="cmd")
    assert "only the first line" in str(error.value)
    assert not (project / "main.tex").exists()


@windows_only
def test_cmd_accepts_a_trailing_line_break(project):
    from opalabotcli.tools import run_command

    assert _result(_call(run_command, "echo hi\n", shell="cmd"))["stdout"] == "hi"
