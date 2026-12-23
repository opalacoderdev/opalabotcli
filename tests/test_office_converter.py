"""LibreOffice conversion: discovery, the command line, refusals and file handling.

LibreOffice itself is replaced by a fake ``subprocess.run`` that writes what
``soffice --convert-to`` would write, so these tests check OpalaBot's side of
the contract, not LibreOffice's.
"""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from opalabotcli import office_converter


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("OPALABOTCLI_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "docs").mkdir()
    (root / "docs" / "report.docx").write_bytes(b"DOCX")
    (root / "sheet.xlsx").write_bytes(b"XLSX")
    return root


@pytest.fixture
def fake_soffice(monkeypatch, home):
    """A LibreOffice that converts by writing `<stem>.<ext>` into --outdir."""
    calls = []

    def run(cmd, **kwargs):
        calls.append({"cmd": cmd, "kwargs": kwargs})
        target = cmd[cmd.index("--convert-to") + 1].split(":", 1)[0]
        outdir = cmd[cmd.index("--outdir") + 1]
        source = cmd[-1]
        Path(outdir, Path(source).stem + "." + target).write_bytes(b"CONVERTED " + target.encode())
        return SimpleNamespace(returncode=0, stdout=f"convert {source} -> {target}", stderr="")

    monkeypatch.setattr(office_converter, "get_soffice_path", lambda: "/opt/lo/soffice")
    monkeypatch.setattr(office_converter.subprocess, "run", run)
    return calls


def test_converts_next_to_the_source_with_an_isolated_profile(project, fake_soffice, home):
    result = office_converter.convert_document(str(project), "docs/report.docx", "pdf")

    assert result["success"] is True
    assert result["relative_output_path"] == "docs/report.pdf"
    assert (project / "docs" / "report.pdf").read_bytes() == b"CONVERTED pdf"
    cmd = fake_soffice[0]["cmd"]
    assert cmd[0] == "/opt/lo/soffice"
    assert "--headless" in cmd and cmd[cmd.index("--convert-to") + 1] == "pdf"
    # Its own profile, so a LibreOffice open on the desktop does not swallow the run.
    profile_arg = next(a for a in cmd if a.startswith("-env:UserInstallation="))
    assert profile_arg == "-env:UserInstallation=" + Path(home, "libreoffice", "profile").resolve().as_uri()
    assert cmd[-1] == str(project / "docs" / "report.docx")
    # The conversion writes into a scratch directory, never into the project directly.
    assert not str(project) in cmd[cmd.index("--outdir") + 1]
    assert fake_soffice[0]["kwargs"]["stdin"] is office_converter.subprocess.DEVNULL


def test_text_and_csv_targets_use_utf8_filters(project, fake_soffice):
    office_converter.convert_document(str(project), "docs/report.docx", "txt")
    office_converter.convert_document(str(project), "sheet.xlsx", "csv")

    assert fake_soffice[0]["cmd"][fake_soffice[0]["cmd"].index("--convert-to") + 1] == "txt:Text (encoded):UTF8"
    assert fake_soffice[1]["cmd"][fake_soffice[1]["cmd"].index("--convert-to") + 1].endswith(":44,34,76,1")
    assert (project / "sheet.csv").is_file()


def test_explicit_output_path_gets_the_extension_and_replaces_by_default(project, fake_soffice):
    (project / "out").mkdir()
    (project / "out" / "final.odt").write_bytes(b"OLD")

    result = office_converter.convert_document(str(project), "docs/report.docx", ".ODT", "out/final")

    assert result["relative_output_path"] == "out/final.odt"
    assert (project / "out" / "final.odt").read_bytes() == b"CONVERTED odt"


def test_without_overwrite_an_existing_output_is_kept_and_reported(project, fake_soffice):
    (project / "docs" / "report.pdf").write_bytes(b"MINE")

    result = office_converter.convert_document(str(project), "docs/report.docx", "pdf", overwrite=False)

    assert result["success"] is False and result["exists"] is True
    assert result["relative_output_path"] == "docs/report.pdf"
    assert (project / "docs" / "report.pdf").read_bytes() == b"MINE"
    assert fake_soffice == []


@pytest.mark.parametrize("source, fmt, message", [
    ("docs/report.docx", "xlsx", "cannot be converted to 'xlsx'"),
    ("sheet.xlsx", "xlsx", "already a .xlsx file"),
    ("docs/missing.docx", "pdf", "File not found"),
])
def test_impossible_requests_are_refused_before_libreoffice_runs(project, fake_soffice, source, fmt, message):
    result = office_converter.convert_document(str(project), source, fmt)

    assert result["success"] is False
    assert message in result["log"]
    assert fake_soffice == []


def test_unsupported_input_lists_what_is_accepted(project, fake_soffice):
    (project / "notes.md").write_text("# hi", encoding="utf-8")

    result = office_converter.convert_document(str(project), "notes.md", "pdf")

    assert result["success"] is False and ".docx" in result["log"] and ".odp" in result["log"]


def test_paths_outside_the_project_are_refused(project, fake_soffice, tmp_path):
    (tmp_path / "outside.docx").write_bytes(b"X")

    with pytest.raises(ValueError, match="inside the project"):
        office_converter.convert_document(str(project), "../outside.docx", "pdf")
    with pytest.raises(ValueError, match="inside the project"):
        office_converter.convert_document(str(project), "docs/report.docx", "pdf", "../escaped.pdf")


def test_missing_libreoffice_is_a_clear_failure(project, monkeypatch, home):
    monkeypatch.setattr(office_converter, "get_soffice_path", lambda: None)

    result = office_converter.convert_document(str(project), "docs/report.docx", "pdf")

    assert result["success"] is False and result["soffice_found"] is False
    assert "libreoffice.org" in result["log"]


def test_success_without_an_output_file_is_a_failure(project, monkeypatch, home):
    monkeypatch.setattr(office_converter, "get_soffice_path", lambda: "soffice")
    monkeypatch.setattr(office_converter.subprocess, "run",
                        lambda cmd, **kw: SimpleNamespace(returncode=0, stdout="", stderr="Error: source file could not be loaded"))

    result = office_converter.convert_document(str(project), "docs/report.docx", "pdf")

    assert result["success"] is False
    assert "could not be loaded" in result["log"] and "produced no output" in result["log"]
    assert not (project / "docs" / "report.pdf").exists()


def test_timeout_is_reported(project, monkeypatch, home):
    def run(cmd, **kw):
        raise office_converter.subprocess.TimeoutExpired(cmd, kw["timeout"])

    monkeypatch.setattr(office_converter, "get_soffice_path", lambda: "soffice")
    monkeypatch.setattr(office_converter.subprocess, "run", run)

    result = office_converter.convert_document(str(project), "docs/report.docx", "pdf")

    assert result["success"] is False and "did not finish" in result["log"]


def test_target_formats_follow_the_document_family():
    assert "csv" in office_converter.target_formats_for("a.ods")
    assert "docx" not in office_converter.target_formats_for("a.ods")
    assert office_converter.target_formats_for("a.ODP") == ["odp", "pdf", "ppt", "pptx"]
    assert office_converter.target_formats_for("a.png") == []


# ── discovery ────────────────────────────────────────────────────────────────

def test_discovery_prefers_find_tool(monkeypatch):
    monkeypatch.setattr(office_converter.sys, "platform", "linux")
    monkeypatch.setattr(office_converter, "find_tool", lambda name: "/home/u/.opalabotcli/bin/soffice")
    assert office_converter.get_soffice_path() == "/home/u/.opalabotcli/bin/soffice"


def test_discovery_on_windows_uses_the_console_launcher_next_to_soffice_exe(monkeypatch, tmp_path):
    program = tmp_path / "LibreOffice" / "program"
    program.mkdir(parents=True)
    (program / "soffice.exe").write_bytes(b"")
    (program / "soffice.com").write_bytes(b"")
    monkeypatch.setattr(office_converter.sys, "platform", "win32")
    monkeypatch.setattr(office_converter, "find_tool", lambda name: str(program / "soffice.exe"))

    assert office_converter.get_soffice_path() == str(program / "soffice.com")


def test_discovery_on_windows_reads_the_installer_location(monkeypatch, tmp_path):
    program = tmp_path / "custom" / "program"
    program.mkdir(parents=True)
    (program / "soffice.exe").write_bytes(b"")
    monkeypatch.setattr(office_converter.sys, "platform", "win32")
    monkeypatch.setattr(office_converter, "find_tool", lambda name: None)
    monkeypatch.setattr(office_converter, "_windows_registry_install_dirs", lambda: [str(program)])
    for name in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        monkeypatch.delenv(name, raising=False)

    assert office_converter.get_soffice_path() == str(program / "soffice.exe")


def test_discovery_on_linux_accepts_the_libreoffice_launcher(monkeypatch):
    monkeypatch.setattr(office_converter.sys, "platform", "linux")
    monkeypatch.setattr(office_converter, "find_tool", lambda name: None)
    monkeypatch.setattr(office_converter.shutil, "which",
                        lambda name: "/usr/bin/libreoffice" if name == "libreoffice" else None)

    assert office_converter.get_soffice_path() == "/usr/bin/libreoffice"


def test_discovery_reports_none_when_nothing_is_installed(monkeypatch):
    monkeypatch.setattr(office_converter.sys, "platform", "linux")
    monkeypatch.setattr(office_converter, "find_tool", lambda name: None)
    monkeypatch.setattr(office_converter.shutil, "which", lambda name: None)
    monkeypatch.setattr(office_converter, "_standard_candidates", lambda: [os.path.join("nowhere", "soffice")])

    assert office_converter.get_soffice_path() is None


# ── the agent tool ───────────────────────────────────────────────────────────

def test_agent_tool_is_a_gated_workspace_action():
    from opalabotcli import tools

    assert tools.convert_office_document in tools.get_workspace_action_tools()
    # Not safe: blocked in plan mode and asks the user in edit mode.
    assert tools.TOOL_SAFETY["convert_office_document"] is False


# ── the HTTP endpoints the explorer uses ─────────────────────────────────────


