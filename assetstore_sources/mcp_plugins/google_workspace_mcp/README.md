# google_workspace_mcp

An MCP server (stdio) that lets an agent find, read and edit your Google Docs,
Sheets and Slides, and read the comments on them. It requests the
`documents`, `spreadsheets`, `presentations` and `drive.readonly` OAuth
scopes. Without the full `drive` scope **it cannot delete, move, rename or
share** a file.

## Tools

| Tool | What it does |
| --- | --- |
| `search_files` | Finds Docs, Sheets and Slides by name or content; newest first, with the URL to open each |
| `list_comments` | Comments on a file, with the quoted text and the replies |
| `read_document` | A Doc as Markdown-like text (headings, bullets, tables) |
| `create_document` | A new Doc, optionally with initial text |
| `append_to_document` | Adds text at the end of a Doc |
| `insert_text_after` | Adds text right after a passage that occurs once in the Doc |
| `replace_text_in_document` | Replaces every occurrence of a text in a Doc, keeping the formatting |
| `list_sheets` | A spreadsheet's sheets (tabs) and their sizes |
| `read_range` | Cell values in A1 notation (`Sheet1!A1:D20`) |
| `write_range` | Writes rows of values, as if typed (formulas work) |
| `append_rows` | Adds rows after a table |
| `create_spreadsheet` | A new spreadsheet |
| `read_presentation` | Each slide's text and speaker notes |
| `create_presentation` | A new, empty presentation |
| `add_slide` | A "Title and body" slide |
| `replace_text_in_presentation` | Replaces text on every slide |

Every tool that takes a file accepts its id or its `docs.google.com` URL.

## Setup (once)

Google requires your own OAuth client; OpalaBot ships none.

1. In Google Cloud Console, enable the **Google Docs API**, **Google Sheets
   API**, **Google Slides API** and **Google Drive API**, and create an OAuth
   client of type **Desktop app**. Download its JSON. (The client you made for
   the Gmail plugin works too, once these APIs are enabled in its project.)
2. Save it as `~/.google_workspace_mcp/credentials.json` (or in the folder
   named by the `GOOGLE_WORKSPACE_MCP_HOME` environment variable).
3. Run once, with the plugin's Python:
   `<opalabotcli home>/mcp_plugins/google_workspace_mcp/.venv/Scripts/python server.py --auth`
   (`.venv/bin/python` on Linux and macOS). A browser opens to authorize your
   account. The token is saved next to `credentials.json`.

While your OAuth app is in "Testing" in Google Cloud, add your own account as
a test user; Google then lets it authorize these scopes without verifying the
app.

Credentials and token live outside the plugin folder, so reinstalling or
updating the plugin never touches them. Until step 3 is done, every tool
answers with how to authorize instead of opening a browser.

## Security

The agent can read and change every Doc, Sheet and Slides file your account
can edit. OpalaBot registers the server with the approval policy "always":
every call asks you first. Google keeps a version history of each file
(File > Version history) if a change has to be undone. Revoke access any time
at https://myaccount.google.com/permissions and delete `token.json`.
