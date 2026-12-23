# OpalaBot Mobile (Android) — decisions and current state

Status: implemented in [`mobile/`](../../mobile/); 0.5.0 opens on chats of the phone's own, with Google Drive optional, and has a new look; 0.4.0 shows external coding agents' conversations read-only, 0.3.1 carries over the desktop's provider fixes (OpenCode Go among them), 0.3.0 adds OpalaBot's own web search and a faster sync with progress, 0.2.0 web search through an API and one tool set for every model (0.1.0 was the first version).
Verified by unit tests, a browser end-to-end check and a debug/release Gradle
build. **Not yet verified on a device against a real Google account** — see
*Open items*.

The architecture is §2.21 of [PROJECT_DESIGN.md](../../PROJECT_DESIGN.md); the
file contract with the desktop is [chats_export.md](chats_export.md).

## Scope decisions

| Question | Decision |
| --- | --- |
| What the app is | A standalone companion: chat, and continue a project's conversations and read its files. No backend of its own. |
| What needs a Google account | Only projects. The app opens on its own chats, kept on the phone (see *Chats without a project*). |
| Where a project's data comes from | The project folder the desktop mirrors to Google Drive (`OpalaBot/<project>/`). |
| How its conversations reach the desktop | A per-device journal (`.opalabotcli/session/devices/<id>.json`), never `chats.json`. |
| Agent | A small JavaScript loop in the app, not the desktop's MemGPT orchestrator. |
| Tools | In a project, the same for every model, with no per-model feature choice: `list_files`, `read_file`, `search_files`, `edit_file`, `create_file`, `web_search`, `fetch_page`. Writes need approval, as on the desktop. |
| Web search | OpalaBot's own by default, no key: a metasearch of DuckDuckGo Lite, Bing and Wikipedia, and the desktop's LLM search engine on the chat's model when they find nothing. That LLM search can also be chosen on its own (*OpalaBot LLM search*, the desktop's `llm_rag` provider): no engine is asked. A search API with a key typed on the phone (Brave Search, Tavily, Ollama) can be chosen instead, or search turned off. A chosen API without its key → the tool says so; no other service is tried. |
| What it cannot do | Compile LaTeX, run commands, checkpoints, git. The system prompt says so. |
| Model credentials | Typed on the phone, stored encrypted with an Android Keystore key. Never uploaded, never read from the project (`.env` is not mirrored). |
| Which model a chat uses | Chosen per chat from the model chip at the top of the chat: any model of any connection, or the desktop project's model when a connection can serve it. A new chat starts with the project's last pick; a chat keeps its own. Connections hold a list of models, typed or loaded from the provider (`/models`, Anthropic `/v1/models`). |
| First model connection | Made from the chat or the first screen: choose a provider, paste its key, pick one of the models it lists. A key the provider refuses is reported and not saved. Sending without a model opens this and keeps the typed text. Addresses, names and more connections stay in Settings. |
| First screen | Two tabs: *Chats* (a new chat one tap away, then the phone's chats by day, with a search from six on) and *Projects* (connect Drive, then the list). |
| Back button | Leaves what was opened last — sheet, chat, file, folder, tab, project — and then puts the app in the background. A running turn's chat is not left. Escape does the same on a hardware keyboard. |
| Theme | Light by default, whatever the phone uses; dark (deep violet, not black) or *same as the phone* in Settings. Chosen 2026-12-18, when the app followed the phone and its dark theme was reported as "all black". |
| Navigation | Settings, a chat and the file viewer open over the screen they came from, which stays mounted. A project's session lives for the life of the app, and a project re-entered (or reopened after a restart) is shown from the device's cache at once while it syncs. |
| Trying again | A question left without an answer (the turn failed, was stopped, or the app closed) is answered again in place: only the new answer is written, as the desktop's *Try again* reuses the stored question. |
| Retrying an answered turn, editing a question | Continue in a **branch**: a new chat holding a copy of the conversation up to that point, then the turn. A journal cannot supersede a row (chats_export.md §4.2), so the answer already shared with the desktop stays; the action says so. The desktop's own *Branch from here* and *edit an earlier message* work the same way. |
| Message options | Each message's ⋯ menu: Copy, Try again in a new chat, Edit and send (questions), Branch from here. |
| External agents' conversations | Claude Code and Antigravity CLI sessions the desktop copied into `.opalabotcli/session/external/` (chats_export.md §7; off on the desktop by default) are listed with the agent's name and opened **read-only**: the user's messages, the answers and the tool lines under each answer, no input box, because the phone cannot drive a CLI on the computer. Their ⋯ menu offers Copy and *Continue from here*; the footer offers *Continue in a new chat*. Both branch into a phone chat holding a copy (tool lines folded into the text) answered by the phone's model; nothing reaches the CLI. A newer format or an unreadable file is reported, never guessed at. |
| Tablets | At 720 px and wider, the first screen and a project show their list beside the open chat or file; below that, screens stack as on a phone. The list is locked while a turn runs, as the full-screen chat is on a phone. Sheets become centred dialogs from 600 px, and conversations, settings and the project list keep a readable column width. Ctrl/⌘+Enter sends from a hardware keyboard. |
| Stack | React 18 + Vite + Capacitor 8, JavaScript like `gui_src/`, the same Markdown/KaTeX libraries and versions. |
| Location | `mobile/` in this repository, with its own CI workflow and `mobile-v*` tags. |

## Chats without a project

Until 0.4.0 the app showed nothing before Google Drive was connected, and at
each start asked Google for a token first, so a connected phone without network
was sent back to the sign-in screen. Since 0.5.0 the app opens on its own chats.

- They are kept only on the phone (`project/local.js`, key `journal:local`, in
  the journal's format) and are never uploaded: not to Drive, not to the
  desktop. Disconnecting Drive does not touch them.
- Nobody else reads that journal, so unlike a project's it may lose rows: a chat
  can be renamed and deleted. Deleting asks once, since there is no other copy.
- The agent has `web_search` and `fetch_page` only, and is told that a task on a
  project's files belongs in a chat opened inside that project.
- The model is chosen as in a project; the last pick starts the next chat.
- Not offered: moving such a chat into a project.

Drive is asked for the first time when the Projects tab is shown, never at
start-up, because the request can open Google's consent screen.

## Why a JavaScript agent and not agenticblocks

agenticblocks is Python. Embedding a Python runtime in an APK (Chaquopy) for
litellm and pydantic's native dependencies is heavy and fragile, for a loop the
phone can express in a few hundred lines. The app therefore has its own
provider adapters — OpenAI-compatible (OpenAI, OpenRouter, Gemini's OpenAI
endpoint, Ollama, DeepSeek, Groq, Mistral, xAI, custom) and Anthropic — and its
own bounded tool loop. The CLAUDE.md rule "go through agenticblocks" governs the
Python code; it does not reach into this app. The one change to agenticblocks
is general: `MemGPTAgentBlock.append_external_messages`.

The loop keeps the desktop's contracts: an unknown tool or bad arguments are
reported to the model, never rewritten into another call; a step limit (16) and
a repeated-failure breaker (3) end runaway turns. At the step limit the model is
first asked once more, with tool calls off (`tool_choice: none`) and a `system`
message saying the budget is spent, to answer from what it already found — the
desktop's `on_max_iterations="return_last"` with a `final_answer_prompt`. Before
that, a model that kept searching to the limit (DeepSeek V4.1 Flash, reported
2026-12-14) lost the whole turn. Only if that last answer is no answer (a tool
call, a text call, nothing) does the turn fail with the step-limit diagnostic.

## Web search: the desktop's, as far as a phone can run it

The desktop's search (`web_search_config.do_search`) is a metasearch through
`ddgs`, falling back to an LLM + RAG engine (`llm_web_search.py`) when the
engines fail. The phone keeps that shape (`agent/builtinSearch.js`):

- **Metasearch**: DuckDuckGo's Lite page, Bing and Wikipedia's API, asked at
  once through the native transport (no CORS), merged by URL (the longer
  snippet kept) and ranked with `ddgs`' SimpleFilterRanker. Requests carry the
  app's own User-Agent. `ddgs` reaches its other engines by impersonating a
  browser's TLS fingerprint, which an Android HTTP client cannot do; measured
  on 2026-12-08 with a plain client, DuckDuckGo's HTML page and Startpage
  answered a captcha, Mojeek a captcha, Brave HTTP 429 and Yahoo HTTP 500, so
  they are not asked. DuckDuckGo Lite answered 10 results, then HTTP 202 (its
  block) after repeated probes from one address; Bing and Wikipedia answered
  every query.
- **Fallback**: when every engine fails or comes back empty — a blocked
  engine and an empty one look alike, as on the desktop — the chat's own model
  becomes the search engine: it starts from the desktop's bundled seed portals
  (`opalabotcli/web_rag_seeds.json`, imported at build time), adds authoritative
  sites it knows, reads pages with a fetch limited to 5 pages and one visit
  per URL, and answers a JSON list of results. When it gives no usable JSON,
  the pages it read are the results, else the seeds, as on the desktop. The
  result says the engines found nothing and the LLM search answered, so the
  fallback is never mistaken for the engines' results. Without a model the
  engines' failures are reported instead.
- **What the phone does not have**: the desktop's ChromaDB index of every
  page it has fetched. There is no embedding model on the phone; seeds are
  ranked by the query's words, and fetched pages are not kept.
- **Pace**: searches run one at a time, at least 2 s apart; one that would
  wait more than 15 s is refused with that reason; a search ends after 180 s.
  The same numbers as the desktop's.

**The LLM search on its own** (`llmSearch`, provider `llm` in Settings, added
2026-12-14): as the desktop offers `llm_rag` beside its metasearch, the phone
offers the same engine as a choice, not only as the fallback. The fallback runs
only when the engines return *nothing*, and a degraded engine returns results
that are not empty (see *Open items*), so the engine never ran exactly when it
was needed. Chosen, it asks no search engine; it needs the chat's model and says
so without one, and keeps the 180 s limit. It costs model calls (up to 5 pages
and 5 more steps per search) and depends on the model knowing where to look.

A search API with a key (Brave Search, Tavily, Ollama web search) remains a
choice in Settings; once chosen, it is the only service asked.

## Why every model gets the same tools

The desktop's per-model features (`prompt_features`) answer a question the
phone does not have: away from the computer the useful set is small and the
same for every model — conversation, the project's files (with approved
edits), and the web. One fixed set keeps the prompt and the tools in step
without a per-model screen on a phone.

## Provider fixes carried over from the desktop

The desktop met these failures first, with real providers; the phone applies
the same answers (`agent/loop.js`, `agent/textCalls.js`, `agent/providers.js`,
`agent/errors.js`):

| Failure | What the phone does |
| --- | --- |
| OpenCode Go refuses a request without `x-opencode-session` ("cannot be routed efficiently") | Every request to an OpenCode gateway — the OpenCode connection, or any address on `opencode.ai` — carries `ses_opalabot_` + the first 32 hex digits of SHA-256(project folder id, NUL, chat id): one id per chat, stable across turns and restarts, naming neither. Never sent to another host. `config.is_opencode_endpoint` / `resolve_conversation_session_id`. |
| The model answers with nothing | The silent turn is dropped and a `system` message asks for an answer, twice at most; then the turn fails with that reason instead of storing an empty answer. |
| The model writes a tool call as text (JSON with `name` + `arguments`, `<tool_call>`/`<function=…>` markup, or the bare arguments of a tool) outside a code block | Nothing executes it, the streamed text is withdrawn from the screen, and a `system` message tells the model to make the call natively, twice at most; then the turn fails saying nothing was executed. |
| Ollama refuses the model's tool call as invalid JSON (`error parsing tool call`, and the other wordings) | The desktop's alert asks for the call again with valid JSON, twice at most. |
| A native tool call arrives with arguments that are not valid JSON — typically cut off at the output-token limit (`finish_reason` `length`, Anthropic `max_tokens`) while writing a long argument | It is not run and not kept in the history as a call (a strict endpoint refuses every later request that replays it: "function arguments must contain valid JSON"); valid calls of the same response run as usual, and the desktop's `system` alert follows their results, telling the model to split the work when the cause was the limit. The same call refused three times ends the turn, like any repeated failure. |
| "System message must be at the beginning" | Explained: the model's template takes one system message, and the app needed a second to correct it. The desktop has a per-model flag that merges them; the phone has no per-model settings yet. |
| "prompt is too long: N tokens > M maximum" | Explained as the server's own budget, below the model's advertised window. |

Not carried over yet: the desktop sends Ollama models through Ollama's native
`/api/chat` (`ollama_chat/`), where tool calls and reasoning are separate
fields; the phone still uses the OpenAI-compatible `/v1` endpoint, where the
desktop saw models print tool calls as text (now corrected as above). Also
per-model capabilities (thinking, reasoning effort, the single-system-message
flag, generation parameters from the model catalog): the phone has no model
catalog and reads only `temperature`, `top_p` and `max_tokens` from the
project's `model_params`.

## Why model traffic goes through native HTTP

A web view's `fetch` is bound by CORS, and not every provider allows browser
origins. The plugin's `streamRequest` performs the request natively and streams
the body back through a Capacitor callback, decoding UTF-8 across buffer
boundaries. Drive calls stay on `fetch`: Google's APIs allow cross-origin
requests with a bearer token.

Native requests identify themselves as `OpalaBot-Mobile/<version> (Android
<release>)`. `HttpURLConnection` would otherwise send the platform default,
`Dalvik/2.1.0 (…)`, and ollama.com's edge refuses that with a 403 page before
the API key is checked (measured: every Dalvik agent → 403; any other agent,
including this one → the API's own 401 for a bad key). A refusal page in place
of an API error is reported as such rather than as its HTML.

Cleartext HTTP is not enabled. A LAN Ollama at `http://192.168…` is refused by
Android's default network security policy, with that error surfaced in the
chat. Enabling it is a security trade-off left to an explicit decision;
`https://ollama.com/v1` with an API key works.

## Why the agent borrows rather than shares the desktop's context

The phone reads, per chat, the desktop orchestrator's `recursive_summary`, the
project's or chat's core memory (per `use_shared_memory`), the project
description and main file, and the newest visible turns under a 40,000-character
budget. It does not replay `internal_history`: those tool calls name tools the
phone does not have. It never writes `agent_state`.

The other direction is the desktop's job: turns made on the phone are queued
for the orchestrator (`external_turns`, [chats_export.md §5](chats_export.md)).

## Google authorization

| Question | Decision |
| --- | --- |
| API | Google Identity Services `AuthorizationClient` (`play-services-auth` 22.0.0), scope `drive.file` only. |
| Client id in code | None. Android OAuth clients are matched by package name (`com.opalacoder.opalabotcli`) and signing-certificate SHA-1. |
| Which Cloud project | **The same one as the desktop's bundled client.** `drive.file` grants access per application, and Google identifies the application by Cloud project number (the Picker's `setAppId` is "the Cloud project number"). A client in another project would see an empty `OpalaBot` folder. |
| Tokens | One hour; kept in memory for 50 minutes; a 401 clears the cached token and authorizes again silently. |
| Refresh tokens | None on the device, as Google recommends. |
| Sign out | `revokeAccess` for the account of the last authorization; the app's local session is dropped either way. |

## Offline behaviour

The project list, each project's file index, the files that were opened (by
md5), and the conversation documents are cached in IndexedDB. A file never
opened on the phone is not cached; the agent's own reads (`read_file`,
`search_files`) cache what they read.

**Available offline** (a per-project switch at the top of the Files tab)
downloads every file the phone can show: text files up to 2 MB, PDFs and
images up to 50 MB each. Internal OpalaBot files are cached separately, and
other formats or larger files stay online and are counted on the card. It runs
when switched on and after every successful sync, downloading only files whose
md5 changed and dropping saved copies of files that left the project. It stops
at the first failure that is not about one file (the network went away) rather
than failing file after file, and continues on the next sync. Switching it off
frees the space, waiting for the file in flight first; the conversations stay.
A manifest of saved files (`cached:<root>`) answers "what is saved" without
reading bodies back out of IndexedDB. The app asks the web view for persistent
storage when it is switched on, where that is supported. Without Drive the last index and cached files are shown,
labelled offline. The journal is saved locally before every upload; sync runs on
open, on return to the foreground, when the network returns, every minute while
visible, and after each turn — one at a time: a request for a sync while one
runs is answered by the one running.

## Keeping the file index current

The first index of a project lists its folders, eight at a time (a project
measured with 169 folders took 169 listings in a row before). After that,
Drive's change list (`changes.list`, from a token saved with the index, so it
survives a restart) says what changed in the account since the last sync;
usually that is one request and nothing in this project. A changed file's new
checksum and a new file in a known folder are applied to the index directly
(`drive/changes.js`); anything else that touches the project — a removal,
trash, rename, move or new folder — walks it again, since the index keeps one
file per path and only a walk knows which same-named file takes a removed
one's place. A token Drive no longer accepts is replaced by a walk.

The sync line says what it is doing: checking for changes, listing (folders
and files so far), or downloading a conversation document (MB of MB). A long
project's `chats.json` is tens of megabytes (12.3 MB measured) and is
downloaded again whenever a desktop rewrites it; the format has no delta.

## Edits from the phone

`edit_file` replaces one exact, unique passage; `create_file` refuses an existing
path. The approval sheet shows the exact before/after. Before writing, the app
re-reads the file's md5 from Drive and refuses when it changed since it was read
(and, for a create, when a file with that name appeared). Drive v3 has no
conditional write, so this narrows the window to one round trip; a desktop that
edits in that window still loses nothing, because its sync engine sees both
sides changed and keeps a conflict copy. Nothing under `.opalabotcli/` is writable.

## Open items

0. **0.5.0 has not run on a device**: the Back button, the status bar colours and
   `OpalaNative.setNightMode` are native and outside the browser check, which
   drives Back through Escape.

1. **Verify on a device**: register the Android OAuth client in the desktop's
   Cloud project (debug SHA-1 for development, release SHA-1 for releases) and
   confirm the project list shows folders the desktop created. Everything else
   depends on this.
2. Background sync while the app is closed (WorkManager) is not implemented;
   the offline copy is refreshed while the app is open.
3. Attachments (images, PDFs) in chat messages are not sent.
4. **Search quality of the keyless engines** (measured 2026-12-14 from a
   desktop with the app's User-Agent): DuckDuckGo Lite answered HTTP 202 (its
   block) at once; Bing answered every query but, for a client like this one,
   often with results that match one word of the query (*quem ganhou a copa do
   mundo de 2022* → dictionary pages for *ganhou*; *who won the 2022 world cup*
   → a clothing shop named *Won*; *previsão do tempo Fortaleza amanhã* →
   another city's forecast) — the same with `Accept-Language`, session cookies
   or the RSS output. Such results are not empty, so the LLM fallback does not
   run, and a model keeps searching. `ddgs` itself ships its Bing engine
   disabled. Brave's HTML search gave relevant results for six queries in a
   row, then HTTP 429; its result links are opaque `/go/v1/…` redirects, also
   in the desktop's `ddgs` today. The LLM search can now be chosen on its own
   (above); what to do with the engines themselves is not yet decided.
5. The browser check runs with web security off; CORS of each provider from the
   web view is not tested because the device does not use it.
