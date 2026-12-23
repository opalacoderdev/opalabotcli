"""The Google Docs/Sheets/Slides MCP plugin (assetstore_sources/mcp_plugins/google_workspace_mcp).

The tools run against ``googleapiclient``'s offline discovery documents and an
``HttpMockSequence``, so the requests they send are checked without Google.
"""

import importlib.util
import json
import sys
import zipfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from opalabotcli.assetstore import list_assets

ROOT = Path(__file__).resolve().parent.parent
PLUGIN_DIR = ROOT / "assetstore_sources" / "mcp_plugins" / "google_workspace_mcp"


@pytest.fixture(scope="module")
def ws():
    spec = importlib.util.spec_from_file_location("google_workspace_mcp_workspace", PLUGIN_DIR / "workspace.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def google(ws, monkeypatch):
    """Answer each API call from a queue of JSON responses; record the requests."""
    pytest.importorskip("googleapiclient")
    from googleapiclient.discovery import build
    from googleapiclient.http import HttpMockSequence

    responses = []
    http = HttpMockSequence(responses)

    def service(api):
        return build(api, ws._API_VERSIONS[api], http=http, static_discovery=True)

    monkeypatch.setattr(ws, "_service", service)

    class Google:
        def reply(self, *payloads, status="200"):
            responses.extend(({"status": status}, json.dumps(p)) for p in payloads)

        @property
        def requests(self):
            return [
                {"url": urlparse(uri), "query": parse_qs(urlparse(uri).query), "method": method,
                 "body": json.loads(body) if body else None}
                for uri, method, body, _headers in http.request_sequence
            ]

    return Google()


# ── catalog and package ──────────────────────────────────────────────────────

def test_plugin_is_in_the_catalog_without_any_secret():
    plugin = next(a for a in list_assets("mcp_plugin") if a["id"] == "google_workspace_mcp")
    assert plugin["connector_id"] == "gworkspace"
    assert set(plugin["platforms"]) == {"windows", "linux", "macos"}
    with zipfile.ZipFile(plugin["_zip"]) as zf:
        names = set(zf.namelist())
        code = zf.read("workspace.py").decode("utf-8")
    assert {"server.py", "workspace.py", "requirements.txt", "README.md"} <= names
    assert not {n for n in names if "token" in n.lower() or "credentials" in n.lower()}
    # No full Drive scope: it cannot delete, move or share files.
    assert '"https://www.googleapis.com/auth/drive"' not in code
    assert "https://www.googleapis.com/auth/drive.readonly" in code


def test_every_tool_has_a_docstring_for_the_agent(ws):
    for function in ws.TOOLS:
        assert (function.__doc__ or "").strip(), function.__name__


def test_tools_refuse_to_open_a_browser_without_a_token(ws, monkeypatch, tmp_path):
    monkeypatch.setattr(ws, "TOKEN_FILE", tmp_path / "token.json")
    monkeypatch.setattr(ws, "_services", {})
    pytest.importorskip("google.oauth2")
    with pytest.raises(ws.NotAuthorized, match="--auth"):
        ws.read_document("1AbCdEfGhIjKlMnOp")


# ── pure helpers ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("value, expected", [
    ("https://docs.google.com/document/d/1AbC_dEf-GhIjKlMn/edit?tab=t.0", "1AbC_dEf-GhIjKlMn"),
    ("https://docs.google.com/spreadsheets/d/1ZyXwVuTsRqPoNm/edit#gid=0", "1ZyXwVuTsRqPoNm"),
    ("https://drive.google.com/open?id=1QwErTyUiOpAsDf", "1QwErTyUiOpAsDf"),
    ("  1AbCdEfGh  ", "1AbCdEfGh"),
])
def test_file_id_accepts_ids_and_urls(ws, value, expected):
    assert ws.file_id(value) == expected


def test_file_id_rejects_anything_else(ws):
    with pytest.raises(ValueError):
        ws.file_id("x' or name contains 'y")


def test_drive_query_escapes_the_search_text(ws):
    q = ws.drive_query("Ana's \\ plan", "spreadsheet")
    assert "mimeType = 'application/vnd.google-apps.spreadsheet'" in q
    assert "name contains 'Ana\\'s \\\\ plan'" in q
    assert "document" not in q
    with pytest.raises(ValueError, match="kind"):
        ws.drive_query("", "pdf")


def _run(text, start):
    return {"startIndex": start, "endIndex": start + len(text), "textRun": {"content": text}}


DOC = {
    "title": "Plan",
    "lists": {"L1": {"listProperties": {"nestingLevels": [{"glyphType": "DECIMAL"}]}},
              "L2": {"listProperties": {"nestingLevels": [{"glyphSymbol": "●"}, {"glyphSymbol": "○"}]}}},
    "body": {"content": [
        {"sectionBreak": {}},
        {"paragraph": {"elements": [_run("Goals\n", 1)], "paragraphStyle": {"namedStyleType": "HEADING_1"}}},
        {"paragraph": {"elements": [_run("Ship ", 7), _run("it\n", 12)], "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"}}},
        {"paragraph": {"elements": [_run("first\n", 15)], "bullet": {"listId": "L1"}}},
        {"paragraph": {"elements": [_run("nested\n", 21)], "bullet": {"listId": "L2", "nestingLevel": 1}}},
        {"table": {"tableRows": [
            {"tableCells": [{"content": [{"paragraph": {"elements": [_run("Who\n", 30)]}}]},
                            {"content": [{"paragraph": {"elements": [_run("When\n", 36)]}}]}]},
            {"tableCells": [{"content": [{"paragraph": {"elements": [_run("Ana\n", 43)]}}]},
                            {"content": [{"paragraph": {"elements": [_run("May\n", 49)]}}]}]},
        ]}},
        {"paragraph": {"elements": [_run("Ship it again\n", 55)]}},
    ]},
}


def test_document_markdown_keeps_headings_lists_and_tables(ws):
    assert ws.document_markdown(DOC) == (
        "# Goals\nShip it\n1. first\n  - nested\n| Who | When |\n|---|---|\n| Ana | May |\n\nShip it again\n"
    )


def test_index_after_unique_text_maps_to_document_indices(ws):
    # "Ship it" also starts the last paragraph, so it is ambiguous; "Goals" is not.
    assert ws.index_after_unique_text(DOC, "Goals") == 6
    assert ws.index_after_unique_text(DOC, "it again") == 68
    assert ws.index_after_unique_text(DOC, "Ana") == 46  # inside a table cell
    with pytest.raises(ValueError, match="occurs 2 times"):
        ws.index_after_unique_text(DOC, "Ship it")
    with pytest.raises(ValueError, match="does not occur"):
        ws.index_after_unique_text(DOC, "Nope")


def test_presentation_outline_reads_shapes_groups_tables_and_notes(ws):
    def shape(text, oid="x"):
        return {"objectId": oid, "shape": {"text": {"textElements": [{"paragraphMarker": {}}, {"textRun": {"content": text}}]}}}

    presentation = {"slides": [{
        "objectId": "p1",
        "pageElements": [
            shape("Title\n"),
            {"elementGroup": {"children": [shape("In a group\n")]}},
            {"table": {"tableRows": [{"tableCells": [{"text": {"textElements": [{"textRun": {"content": "a\n"}}]}}, {}]}]}},
            {"objectId": "img", "image": {}},
        ],
        "slideProperties": {"notesPage": {
            "notesProperties": {"speakerNotesObjectId": "n1"},
            "pageElements": [shape("slide image", "thumb"), shape("Say hello\n", "n1")],
        }},
    }]}
    assert ws.presentation_outline(presentation) == [
        {"number": 1, "objectId": "p1", "texts": ["Title", "In a group", "| a |  |"], "notes": "Say hello"},
    ]


# ── tools against the mocked API ─────────────────────────────────────────────

def test_search_files_queries_drive_and_labels_kinds(ws, google):
    google.reply({"files": [
        {"id": "d1", "name": "Plan", "mimeType": "application/vnd.google-apps.document",
         "modifiedTime": "2026-12-01T00:00:00Z", "webViewLink": "https://docs.google.com/document/d/d1/edit"},
    ]})

    found = ws.search_files("plan", max_results=500)

    assert found == [{"id": "d1", "name": "Plan", "kind": "document", "modifiedTime": "2026-12-01T00:00:00Z",
                      "webViewLink": "https://docs.google.com/document/d/d1/edit"}]
    request = google.requests[0]
    assert request["url"].path.endswith("/drive/v3/files")
    assert request["query"]["pageSize"] == ["50"]
    assert "fullText contains 'plan'" in request["query"]["q"][0]


def test_insert_text_after_reads_then_inserts_at_the_anchor(ws, google):
    google.reply(DOC, {"replies": [{}]})

    result = ws.insert_text_after("https://docs.google.com/document/d/1DocIdDocId/edit", "Goals", "\nNew line")

    assert result["inserted_at_index"] == 6
    get, update = google.requests
    assert get["method"] == "GET" and "/documents/1DocIdDocId" in get["url"].path
    assert update["body"] == {"requests": [{"insertText": {"location": {"index": 6}, "text": "\nNew line"}}]}


def test_replace_text_in_document_reports_occurrences(ws, google):
    google.reply({"replies": [{"replaceAllText": {"occurrencesChanged": 3}}]})

    result = ws.replace_text_in_document("1DocIdDocId", "2025", "2026", match_case=False)

    assert result["occurrences_changed"] == 3
    assert google.requests[0]["body"]["requests"][0]["replaceAllText"] == {
        "containsText": {"text": "2025", "matchCase": False}, "replaceText": "2026"}


def test_write_range_enters_values_as_typed(ws, google):
    google.reply({"updatedRange": "Sheet1!A1:B2", "updatedCells": 4})

    result = ws.write_range("1SheetIdSheet", "Sheet1!A1", [["Name", "Total"], ["Ana", "=SUM(C1:C3)"]])

    assert result == {"updatedRange": "Sheet1!A1:B2", "updatedCells": 4}
    request = google.requests[0]
    assert request["method"] == "PUT"
    assert request["query"]["valueInputOption"] == ["USER_ENTERED"]
    assert request["body"]["values"][1] == ["Ana", "=SUM(C1:C3)"]


def test_write_range_rejects_a_flat_list(ws, google):
    with pytest.raises(ValueError, match="list of rows"):
        ws.write_range("1SheetIdSheet", "A1", ["a", "b"])
    assert google.requests == []


def test_read_range_truncates_rows(ws, google):
    google.reply({"range": "Sheet1!A1:A3", "values": [["1"], ["2"], ["3"]]})

    result = ws.read_range("1SheetIdSheet", "Sheet1!A1:A3", max_rows=2)

    assert result == {"range": "Sheet1!A1:A3", "values": [["1"], ["2"]], "rows_returned": 2, "truncated": True}


def test_add_slide_maps_placeholders_and_fills_them(ws, google):
    google.reply({"replies": [{}, {}, {}]})

    result = ws.add_slide("1SlidesIdSlides", title="Results", body="One\nTwo", position=2)

    requests = google.requests[0]["body"]["requests"]
    create = requests[0]["createSlide"]
    assert create["objectId"] == result["slideObjectId"]
    assert create["insertionIndex"] == 2
    title_id, body_id = (m["objectId"] for m in create["placeholderIdMappings"])
    assert requests[1:] == [{"insertText": {"objectId": title_id, "text": "Results"}},
                            {"insertText": {"objectId": body_id, "text": "One\nTwo"}}]


def test_api_errors_become_one_readable_line(ws, google):
    google.reply({"error": {"code": 403, "message": "Google Docs API has not been used in project 1 before or it is disabled."}},
                 status="403")

    with pytest.raises(RuntimeError, match="Google API error 403: Google Docs API has not been used"):
        ws.read_document("1DocIdDocId")


def test_list_comments_hides_resolved_unless_asked(ws, google):
    payload = {"comments": [
        {"id": "c1", "content": "Fix this", "resolved": False, "author": {"displayName": "Ana"},
         "quotedFileContent": {"value": "teh"}, "replies": [{"content": "ok", "author": {"displayName": "Bo"}}]},
        {"id": "c2", "content": "Done", "resolved": True, "author": {"displayName": "Bo"}},
    ]}
    google.reply(payload, payload)

    open_only = ws.list_comments("1DocIdDocId")
    everything = ws.list_comments("1DocIdDocId", include_resolved=True)

    assert [c["id"] for c in open_only] == ["c1"]
    assert open_only[0]["quoted"] == "teh" and open_only[0]["replies"] == [{"author": "Bo", "content": "ok"}]
    assert [c["id"] for c in everything] == ["c1", "c2"]
