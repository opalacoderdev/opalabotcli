"""Assisted editing: an opt-in per model for models that copy text poorly.

With the catalog field `edit_assist` on, the read tools number their lines,
edit_file requires a read of the file as it is now, and edit_file accepts a
passage that matches exactly once after correcting escapes (``\\u00e7``, doubled
backslashes) or indentation and trailing spaces, saying what it corrected. With
it off -- the default -- every tool behaves exactly as before.
"""
import asyncio
from types import SimpleNamespace

import pytest

from opalabotcli import tools
from opalabotcli.config import model_edit_assist


def _raw(tool):
    return getattr(tool, "_func", None) or tool


def _run(tool, *args, **kwargs):
    return asyncio.run(_raw(tool)(*args, **kwargs))


@pytest.fixture
def assisted(tmp_path, monkeypatch):
    """A project whose calling model has assisted editing on."""
    monkeypatch.setattr(tools, "_edit_assist_active", lambda: True)
    tools.set_project_context(SimpleNamespace(project_path=str(tmp_path)))
    return tmp_path


@pytest.fixture
def plain(tmp_path, monkeypatch):
    """A project whose calling model has assisted editing off."""
    monkeypatch.setattr(tools, "_edit_assist_active", lambda: False)
    tools.set_project_context(SimpleNamespace(project_path=str(tmp_path)))
    return tmp_path


LATEX = (
    "\\section{Fundação}\n"
    "Um \\emph{Modelo de Fundação} é um modelo grande.\n"
    "\\begin{itemize}\n"
    "    \\item Corpo\n"
    "    \\item Cérebro\n"
    "\\end{itemize}\n"
)


# ── The catalog field ─────────────────────────────────────────────────────────

def _register(tmp_path, monkeypatch, model_id, **fields):
    from opalabotcli import models_store

    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models_store.json")
    models_store.add_or_update_connection(
        {"id": "c1", "label": "c", "provider": "ollama", "api_key": "", "api_base": ""}
    )
    models_store.add_or_update_model(
        {"id": model_id, "connection_id": "c1", "name": model_id.split("/", 1)[-1], **fields}
    )


def test_the_field_is_off_by_default_and_round_trips(tmp_path, monkeypatch):
    from opalabotcli import models_store

    _register(tmp_path, monkeypatch, "ollama/small", edit_assist=True)
    models_store.add_or_update_model({"id": "ollama/big", "connection_id": "c1", "name": "big"})

    assert model_edit_assist("ollama/small") is True
    assert model_edit_assist("ollama/big") is False
    assert model_edit_assist("ollama/never-registered") is False
    assert {m["id"]: m["edit_assist"] for m in models_store.load_models()} == {
        "ollama/small": True, "ollama/big": False,
    }


def test_the_main_agent_gets_its_own_models_setting(tmp_path, monkeypatch):
    from opalabotcli.project import ProjectData

    _register(tmp_path, monkeypatch, "ollama/small", edit_assist=True)
    (tmp_path / "a.tex").write_text("x\n", encoding="utf-8")
    tools.set_project_context(ProjectData(
        name="t", project_name="t", project_path=str(tmp_path), model="ollama/small", mode="auto",
    ))

    assert tools._edit_assist_active() is True
    assert _run(tools.read_file, "a.tex").endswith("1\tx\n")


# ── Numbered reads ────────────────────────────────────────────────────────────

def test_reads_are_numbered_with_a_note(assisted):
    (assisted / "cap.tex").write_text(LATEX, encoding="utf-8")

    whole = _run(tools.read_file, "cap.tex")
    part = _run(tools.read_content_pos, "cap.tex", 2, 3)

    assert whole.startswith(tools._LINE_NUMBER_NOTE)
    assert "1\t\\section{Fundação}\n" in whole
    assert "4\t    \\item Corpo\n" in whole
    assert part.startswith(tools._LINE_NUMBER_NOTE)
    assert "2\tUm \\emph{Modelo de Fundação}" in part
    assert "3\t\\begin{itemize}" in part
    assert "1\t" not in part


def test_reads_are_plain_text_when_the_option_is_off(plain):
    (plain / "cap.tex").write_text(LATEX, encoding="utf-8")

    assert _run(tools.read_file, "cap.tex") == LATEX
    assert _run(tools.read_content_pos, "cap.tex", 2, 3).startswith("Um \\emph{")


# ── A read before edit_file ───────────────────────────────────────────────────

def test_edit_file_refuses_a_file_it_never_read(assisted):
    target = assisted / "cap.tex"
    target.write_text(LATEX, encoding="utf-8")
    tools._SEEN_FILES.pop(tools.os.path.normcase(str(target)), None)

    with pytest.raises(ValueError, match="before editing it"):
        _run(tools.edit_file, "cap.tex", "Corpo", "Corpo e mãos")
    assert target.read_text(encoding="utf-8") == LATEX

    _run(tools.read_file, "cap.tex")
    _run(tools.edit_file, "cap.tex", "Corpo", "Corpo e mãos")
    assert "\\item Corpo e mãos" in target.read_text(encoding="utf-8")


def test_edit_file_refuses_a_file_that_changed_since_the_read(assisted):
    import os

    target = assisted / "cap.tex"
    target.write_text(LATEX, encoding="utf-8")
    _run(tools.read_file, "cap.tex")
    stat = target.stat()
    target.write_text(LATEX + "% nota\n", encoding="utf-8")
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))

    with pytest.raises(ValueError, match="changed since you last read it"):
        _run(tools.edit_file, "cap.tex", "Corpo", "Corpo e mãos")


def test_without_the_option_edit_file_needs_no_read(plain):
    target = plain / "nunca_lido.tex"
    target.write_text(LATEX, encoding="utf-8")

    _run(tools.edit_file, "nunca_lido.tex", "Corpo", "Corpo e mãos")
    assert "\\item Corpo e mãos" in target.read_text(encoding="utf-8")


# ── Passages accepted besides an exact one ────────────────────────────────────

def _read_then_edit(root, name, old, new, **kwargs):
    _run(tools.read_file, name)
    return _run(tools.edit_file, name, old, new, **kwargs)


def test_unicode_escapes_are_decoded_in_both_strings(assisted):
    target = assisted / "cap.tex"
    target.write_text(LATEX, encoding="utf-8")

    result = _read_then_edit(
        assisted, "cap.tex",
        "Um \\emph{Modelo de Funda\\u00e7\\u00e3o} \\u00e9 um modelo grande.",
        "Um \\emph{Modelo de Funda\\u00e7\\u00e3o} \\u00e9 um modelo enorme.",
    )

    assert "Um \\emph{Modelo de Fundação} é um modelo enorme.\n" in target.read_text(encoding="utf-8")
    assert "decoding \\uXXXX escapes" in result
    assert "new_string was corrected the same way" in result


def test_doubled_backslashes_are_halved_in_both_strings(assisted):
    target = assisted / "cap.tex"
    target.write_text(LATEX, encoding="utf-8")

    result = _read_then_edit(
        assisted, "cap.tex", "\\\\section{Fundação}", "\\\\section{Fundamentos}",
    )

    assert target.read_text(encoding="utf-8").startswith("\\section{Fundamentos}\n")
    assert "doubled backslashes" in result


def test_indentation_is_corrected_and_carried_into_new_string(assisted):
    target = assisted / "cap.tex"
    target.write_text(LATEX, encoding="utf-8")

    # Copied without the four spaces the file has, and with a trailing space.
    result = _read_then_edit(
        assisted, "cap.tex",
        "\\item Corpo \n\\item Cérebro",
        "\\item Corpo\n\\item Cérebro\n\\item Ambiente",
    )

    assert target.read_text(encoding="utf-8") == LATEX.replace(
        "    \\item Cérebro\n", "    \\item Cérebro\n    \\item Ambiente\n"
    )
    assert "ignoring differences in indentation" in result


def test_extra_indentation_is_removed_from_new_string(assisted):
    target = assisted / "main.py"
    target.write_text("def f():\n    return 1\n", encoding="utf-8")

    _read_then_edit(assisted, "main.py", "    def f():\n        return 1", "    def f():\n        return 2")

    assert target.read_text(encoding="utf-8") == "def f():\n    return 2\n"


def test_an_ambiguous_tolerant_match_is_refused(assisted):
    target = assisted / "main.py"
    original = "def f():\n    x = 1\n\ndef g():\n    x = 1\n"
    target.write_text(original, encoding="utf-8")

    with pytest.raises(ValueError, match="ignoring indentation it occurs 2 times"):
        # A trailing space keeps it from matching exactly; without it, it fits twice.
        _read_then_edit(assisted, "main.py", "x = 1 ", "x = 2")
    assert target.read_text(encoding="utf-8") == original


def test_uneven_indentation_is_not_guessed(assisted):
    target = assisted / "main.py"
    original = "if a:\n    if b:\n        go()\n"
    target.write_text(original, encoding="utf-8")

    # Line 2 is off by four spaces, line 3 by eight: no single correction fits.
    with pytest.raises(ValueError, match="does not occur"):
        _read_then_edit(assisted, "main.py", "if b:\ngo()", "if b:\nstop()")
    assert target.read_text(encoding="utf-8") == original


def test_tolerance_keeps_crlf_line_breaks(assisted):
    target = assisted / "cap.tex"
    target.write_bytes(LATEX.replace("\n", "\r\n").encode("utf-8"))

    _read_then_edit(assisted, "cap.tex", "\\item Corpo\n\\item Cérebro", "\\item Corpo\n\\item Mente")

    assert target.read_bytes().decode("utf-8") == LATEX.replace("Cérebro", "Mente").replace("\n", "\r\n")


def test_without_the_option_nothing_is_corrected(plain):
    target = plain / "cap.tex"
    target.write_text(LATEX, encoding="utf-8")

    with pytest.raises(ValueError, match="does not occur"):
        _run(tools.edit_file, "cap.tex", "Funda\\u00e7\\u00e3o}\nUm", "x")
    with pytest.raises(ValueError, match="does not occur"):
        _run(tools.edit_file, "cap.tex", "\\item Corpo\n\\item Cérebro", "x")
    assert target.read_text(encoding="utf-8") == LATEX


def test_copied_line_numbers_are_named_in_the_refusal(plain):
    target = plain / "cap.tex"
    target.write_text(LATEX, encoding="utf-8")

    with pytest.raises(ValueError, match="start with a line number and a tab"):
        _run(tools.edit_file, "cap.tex", "4\t    \\item Corpo\n5\t    \\item Cérebro", "x")
    assert target.read_text(encoding="utf-8") == LATEX
