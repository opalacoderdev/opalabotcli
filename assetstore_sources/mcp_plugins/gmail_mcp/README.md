# gmail_mcp

An MCP server (stdio) that lets an agent read your Gmail and prepare drafts.
**It cannot send mail**: it only requests the `gmail.readonly` and `gmail.compose`
OAuth scopes.

## Tools

| Tool | What it does |
| --- | --- |
| `search_messages` | Gmail query syntax (`from:ana is:unread newer_than:7d`); newest first |
| `read_message` | Headers, text body (HTML converted when there is no plain part), labels, attachment names |
| `read_thread` | A whole conversation, oldest first |
| `list_labels` | The account's labels |
| `create_draft` | Creates a draft (optionally in an existing thread); you send it from Gmail |

## Setup (once)

Google requires your own OAuth client; OpalaBot ships none.

1. In Google Cloud Console, enable the **Gmail API** and create an OAuth client
   of type **Desktop app**. Download its JSON.
2. Save it as `~/.gmail_mcp/credentials.json` (or in the folder named by the
   `GMAIL_MCP_HOME` environment variable).
3. Run once, with the plugin's Python:
   `<opalabotcli home>/mcp_plugins/gmail_mcp/.venv/Scripts/python server.py --auth`
   A browser opens to authorize your account. The token is saved next to
   `credentials.json`.

Credentials and token live outside the plugin folder, so reinstalling or
updating the plugin never touches them. Until step 3 is done, every tool
answers with how to authorize instead of opening a browser.

## Security

The agent can read all your mail the account allows. OpalaBot registers the
server with the approval policy "always": every call asks you first. Revoke
access any time at https://myaccount.google.com/permissions and delete
`token.json`.
