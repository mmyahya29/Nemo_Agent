# MCP Setup Guide — LlamaIndex Agent + Memory + Google Drive/Docs/Sheets

Current state: **everything on the code side is installed and working.**
The agent exposes **25 tools** = 9 local tools + 16 Google MCP tools.

Only a one-time step in the Google Cloud Console remains (see **Section 3**).

---

## 1. Memory (Implemented ✅)

`agent.py` uses `ChatMemoryBuffer` (6000 token limit). The agent remembers earlier
parts of the conversation within a session.

**UI controls** (top of the app):
- `🧠 Memory: N message(s) stored this session` — current memory count
- `Reset memory` — fresh conversation (clears agent memory)
- `Clear chat UI` — clears visible chat history only

```python
memory = ChatMemoryBuffer.from_defaults(token_limit=6000)
workflow = FunctionAgent(tools=[...], llm=llm, memory=mem, ...)
```

---

## 2. MCP — What Is Installed (Done ✅)

| Piece | Status |
|-------|--------|
| Python client `mcp` (v2.3.0) | ✅ `pip install mcp` |
| MCP server `mcp-google-docs` (v1.0.2) | ✅ installed locally in `node_modules/` |
| Node.js runtime | ✅ v20.10.0 |
| `mcp_tools.py` — stdio client → LlamaIndex `FunctionTool` | ✅ |
| `agent.py` — `*mcp_tools` merged into `FunctionAgent` | ✅ |
| `app.py` — Connect/Reconnect MCP buttons + status line | ✅ |

The server is launched directly with `node node_modules/mcp-google-docs/dist/index.js`
(no `npx`, so no network access is needed at runtime and no `.cmd` issues on Windows).

### The 16 Google tools

| Group | Tools |
|-------|-------|
| Auth | `auth_login`, `auth_status` |
| Drive | `gdrive_list`, `gdrive_search`, `gdrive_info` |
| Docs | `gdocs_read`, `gdocs_insert`, `gdocs_append`, `gdocs_replace` |
| Sheets | `gsheets_info`, `gsheets_read`, `gsheets_update`, `gsheets_batch_update`, `gsheets_append_row`, `gsheets_append_rows`, `gsheets_insert_rows` |

Each call opens its own short-lived connection to the server, runs the call in a
dedicated thread + event loop, then shuts the server down — so nothing leaks and
it never conflicts with Streamlit's event loop. Typical overhead: ~300-500 ms.

### OAuth client used

- Client ID: `800739081129-loolbsj4kcp218r9rdh6fvd9om0aoclh.apps.googleusercontent.com`
- Project: `eventhub-477714`
- Credentials stored in `client_secret.json`, read via `GOOGLE_CLIENT_ID` /
  `GOOGLE_CLIENT_SECRET` (set in `.env`)
- Redirect URI the server uses: **`http://localhost:3000/callback`**
- Scopes requested: `drive.readonly`, `drive.file`, `documents`, `spreadsheets`

---

## 3. ⚠️ THE ONE MANUAL STEP — Google Cloud Console

Your current OAuth client is **"Web application"** type and does **not** have
`http://localhost:3000/callback` registered, so Google rejects the login with
`redirect_uri_mismatch`. Pick **one** of the two options below.

### Option A — Add the redirect URI to your existing client (fastest)

1. Open https://console.cloud.google.com/apis/credentials?project=eventhub-477714
2. Click your **Web client** (`800739081129-...`)
3. Under **Authorized redirect URIs**, add exactly:
   ```
   http://localhost:3000/callback
   ```
4. Click **SAVE**

### Option B — Create a Desktop app client (most reliable)

1. https://console.cloud.google.com/apis/credentials?project=eventhub-477714
2. **Create Credentials → OAuth client ID**
3. Application type: **Desktop app** → Create → **Download JSON**
4. Overwrite `F:\limeox\Agent\client_secret.json` with the downloaded file
   (the code automatically reads the `installed` block)

> If Google refuses `localhost` for a Web client, use Option B.

### Also required (once, if not already done)

**Enable the APIs** — https://console.cloud.google.com/apis/library?project=eventhub-477714
- **Google Drive API** → Enable
- **Google Docs API** → Enable
- **Google Sheets API** → Enable (only if you want Sheet tools)

**OAuth consent screen** — https://console.cloud.google.com/apis/credentials/consent?project=eventhub-477714
- Publishing status: leave it in **Testing** and add **your own Google account**
  under *Test users* (simplest, fully free), **or** click *Publish app*.
- Scopes (add these under *Add scope*):
  - `.../auth/drive.readonly`
  - `.../auth/drive.file`
  - `.../auth/documents`
  - `.../auth/spreadsheets`

---

## 4. Authenticating (one time, then remembered)

Ask the agent in the chat:

> **"Connect to my Google Drive"**

The agent will call `auth_status` → `auth_login`, which **opens a browser window**.
Sign in and click **Allow**. The token is saved to
`C:\Users\Lenovo\.mcp-google-docs\token.json` and reused forever after
(expiry is auto-refreshed).

After that, try:

> "List the files in my Google Drive"
> "Search my Drive for a document called report"
> "Read the Google Doc with id 1AbC..."
> "Append 'Hello from Nemotron' to my document"
> "What macro-F1 did the RoBERTa classifier achieve?" *(local RAG, no Google needed)*

### Patch applied to the server

`node_modules/mcp-google-docs/dist/auth.js` — the consent timeout was raised from
**60 s → 300 s** so you have time to sign in and pass 2FA.
**If you ever run `npm install` again, this patch is lost.** Re-apply it by
changing `60000` → `300000` and `'Authentication timeout (60s)'` → `(300s)` in that file.

---

## 5. MCP Tool to Add Documents to Your Knowledge Base

You already have:
- `save_note_to_knowledge` — writes text into `data/`
- `list_knowledge_files` — lists `data/` + vectordb status

After saving a note, re-ingest to embed it into ChromaDB:

```powershell
.\.venv\Scripts\python.exe ingest.py
```

For pulling Google Docs *into* the local knowledge base: read with `gdocs_read`,
save with `save_note_to_knowledge`, then run `ingest.py`.

---

## 6. Google MCP vs Neo4j Aura DB

| Factor | Google MCP (chosen) | Neo4j Aura DB |
|--------|---------------------|---------------|
| **Cost** | Truly free | Free tier, very limited |
| **Purpose** | Drive/Docs/Sheets directly | Graph database |
| **Setup effort** | Done ✅ | You'd build your own Neo4j→MCP server |
| **Document storage** | Native | You'd model docs as graph nodes |

**Google MCP wins** for your "don't want to pay" + document use case. Neo4j is
overkill unless you need relationship queries across documents.

---

## 7. Files

| File | Purpose |
|------|---------|
| `agent.py` | LLM config, memory, `get_agent()`, MCP lazy loading, system prompt |
| `app.py` | Streamlit UI, neon theme, live tool monitor, MCP status/buttons |
| `mcp_tools.py` | MCP stdio client → LlamaIndex `FunctionTool`; server config |
| `tools/` | One tool per file (time, location, weather, search, webpage, browser, notes, RAG) |
| `ingest.py` | Rebuilds ChromaDB from `data/` |
| `client_secret.json` | Google OAuth credentials |
| `.env` | `NVIDIA_API_KEY`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_CLIENT_SECRET_JSON` |
| `MCP_SETUP_GUIDE.md` | This file |

---

## 8. Troubleshooting

- **`redirect_uri_mismatch`** → Section 3 (register `http://localhost:3000/callback`).
- **`403 ... has not been used in project ... or access is restricted`** → Enable the
  Drive/Docs/Sheets APIs in Google Cloud (Section 3).
- **`Not authenticated. Please run auth_login first.`** → Ask the agent to connect
  to Google Drive; approve the browser prompt.
- **`insufficient authentication scopes`** → The consent screen is missing scopes;
  delete `C:\Users\Lenovo\.mcp-google-docs\token.json` and re-login after adding them.
- **`access_denied / You can't sign in to this app`** → Your account isn't a *Test user*
  on the consent screen (or the app isn't published).
- **Agent doesn't use Google tools** → Restart Streamlit after editing `agent.py`:
  ```powershell
  .\.venv\Scripts\streamlit run app.py --server.headless true
  ```
- **MCP shows 0 tools** → Click **Connect MCP Servers** in the sidebar; check the
  error caption it shows. `node_modules` may be missing (`npm install mcp-google-docs`).
