# AI Agent — LlamaIndex + NVIDIA Nemotron (with Local RAG)

A local chat agent built with **LlamaIndex `FunctionAgent`**, powered by **NVIDIA Nemotron 3.5** via NVIDIA's OpenAI-compatible API (no OpenAI LLM). It includes a **Streamlit** web UI and a **local RAG** knowledge base (ChromaDB + local embeddings).

The agent can answer from its own knowledge, use tools for real-time information, and search a local vector database for answers grounded in your documents.

---

## Features

- **LlamaIndex FunctionAgent** with tool calling
- **NVIDIA Nemotron LLM** (OpenAI-compatible endpoint, no OpenAI)
- **Local RAG** over documents in `data/` using ChromaDB
- **Local embeddings** (HuggingFace `sentence-transformers/all-MiniLM-L6-v2`, runs in the venv)
- **Streamlit chat UI** that shows when the agent is thinking and which tools were used (args + results)
- **Workflows & automations** — the agent designs multi-step pipelines (langgraph) that you can run, schedule and manage from a sidebar tab
- **Local Firecrawl** for web scrape/crawl/map with no API key
- **MCP Google Docs** — 16 tools (read/write/append docs, sheets, drive)

---

## Project structure

```text
Agent/
├── .env                    # NVIDIA_API_KEY            (git-ignored)
├── .env.example            # template for .env — committed
├── client_secret.json      # Google OAuth client       (git-ignored)
├── agent.py                # LLM + FunctionAgent + tool wiring
├── app.py                  # Streamlit chat UI + sidebar navigation
├── ui_common.py            # Shared activity-panel HTML/CSS
├── ingest.py               # Build/rebuild the local vector DB from data/
├── requirements.txt        # Python dependencies (pip)
├── package.json            # Node dependencies (MCP Google server, npm)
├── README.md / PRESENTATION.md / MCP_SETUP_GUIDE.md
├── data/                   # Documents to ingest for RAG (txt/md/pdf/etc.)
├── vectordb/               # Local ChromaDB store          (git-ignored, rebuild with ingest.py)
├── workflow_defs/          # Saved workflow JSON           (created/edited at runtime)
├── flowkit/                # Workflow engine (spec, langgraph runner, scheduler, UI)
│   ├── spec.py             #   schema + validation (+ Mermaid export)
│   ├── canvas.py           #   our own node-card canvas (drag/zoom/live status)
│   ├── runner.py           #   compiles a spec into a langgraph StateGraph
│   ├── store.py            #   JSON persistence
│   ├── scheduler.py        #   background automations
│   └── ui.py               #   the Workflows page
├── tools/                  # One tool per file (search, weather, RAG, Firecrawl, workflow…)
├── mcp_tools.py            # MCP client (16 Google Docs tools from node_modules/)
├── firecrawl/              # Local Firecrawl source      (git-ignored, clone + build)
├── .toolchain/             # MinGW toolchain             (git-ignored, setup_mingw.ps1)
└── build_firecrawl_local.bat / setup_mingw.ps1
```

---

## Tools

| Tool | File | What it does | Data source |
|------|------|--------------|-------------|
| `get_current_time(timezone)` | `tools/time_tool.py` | Returns current date/time for an IANA timezone (default UTC) | Python `zoneinfo` |
| `get_current_location()` | `tools/location.py` | Returns current city/region/country/timezone/coordinates (IP-based) | `ip-api.com` |
| `get_current_weather(city)` | `tools/weather.py` | Returns live weather (temp, feels-like, humidity, wind, condition) | Open-Meteo (geocoding + forecast) |
| `google_search(query)` | `tools/search.py` | Fetches fresh web/news results for real-time info | Google News RSS |
| `knowledge_base_search(query)` | `tools/knowledge.py` | Retrieves relevant chunks from the local vector DB (RAG) | Local ChromaDB (`vectordb/`) |

The agent selects tools automatically based on the user's question. The UI shows each tool call with its arguments and result.

---

## RAG (Retrieval-Augmented Generation)

RAG lets the agent answer using your local documents instead of guessing.

### How it works

1. **Add documents** to `data/` (e.g. `.md`, `.txt`, `.pdf`).
2. **Ingest** with `ingest.py`:
   - loads documents from `data/` using LlamaIndex `SimpleDirectoryReader`
   - splits documents into chunks (node parsing)
   - creates embeddings for each chunk using a local HuggingFace embedding model
   - stores vectors + text in a persistent **ChromaDB** collection
3. **Query time** (when you chat):
   - the agent calls `knowledge_base_search(query)` when the question may be answered by local docs
   - the retriever embeds the query with the **same embedding model** and fetches the top matching chunks (`similarity_top_k=4`)
   - the agent uses those retrieved chunks as context to generate the final answer

### Embedding model

- **Model:** `sentence-transformers/all-MiniLM-L6-v2`
- **Provider:** HuggingFace (via `llama-index-embeddings-huggingface`)
- **Runs locally** in your venv (CPU). No embedding API key required.
- The same embedding model is used for both **ingestion** and **retrieval** (important for correct similarity search).

### Vector database

- **DB:** ChromaDB (persistent local store)
- **Location:** `vectordb/`
- **Collection:** `agent_knowledge`
- `ingest.py` rebuilds the collection (clean re-ingest) so the DB reflects the current contents of `data/`.

### Chunking mechanism

- Documents are parsed/chunked by LlamaIndex's default node parser (**`SentenceSplitter`**) during indexing (`VectorStoreIndex.from_documents(...)`).
- Default splitter settings in this environment: **`chunk_size=1024`, `chunk_overlap=200`** (characters/tokens as configured by the splitter).
- This produces overlapping chunks so relevant context is preserved across boundaries, improving retrieval quality.

> To customize chunking, set `Settings.text_splitter = SentenceSplitter(chunk_size=..., chunk_overlap=...)` in `ingest.py` (and keep retrieval consistent by using the same indexed DB).

---

## Prerequisites

| | Needed for | Version tested |
|---|---|---|
| **Python** | the agent itself | 3.12 (3.10+ should work) |
| **NVIDIA API key** | the LLM — **required** | from [build.nvidia.com](https://build.nvidia.com/) |
| **Node.js** | the Google MCP server (`npm install`) | v20.10.0 (optional feature) |
| **Rust + MinGW** | building local Firecrawl (`setup_mingw.ps1`) | optional feature |
| Internet | the LLM and live tools (weather/search/location) | RAG retrieval is local after ingest |

---

## Install (from a fresh clone)

Everything the app needs is declared in two dependency files — nothing is
committed as binaries or secrets:

| File | Installs |
|------|----------|
| `requirements.txt` | all Python deps: LlamaIndex, ChromaDB, Streamlit, langgraph, MCP client, … |
| `package.json` (+ `package-lock.json`) | the Google Docs MCP server (`mcp-google-docs`) into `node_modules/` |

Git-ignored and **rebuilt locally**: `.env`, `client_secret.json`, `.venv/`,
`node_modules/`, `vectordb/`, `firecrawl/`, `.toolchain/`.

```powershell
cd Nemo_Agent

# 1. Python environment (required)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Node environment — Google MCP server (required only for the 16 Google tools)
npm install

# 3. Configuration (required) — copy the template, then edit `.env`
Copy-Item .env.example .env
notepad .env            # set NVIDIA_API_KEY=nvapi-...
#    Optionally also put your Google OAuth client at .\client_secret.json
#    (see MCP_SETUP_GUIDE.md) — only needed for the Google tools.

# 4. Local RAG database (required for the knowledge_base_search tool)
python ingest.py        # rebuilds vectordb/ from data/  (~90 MB embedding model
                        #  downloads to the HF cache on first run)

# 5. Optional: local Firecrawl for web scrape/crawl/map (no API key)
#    .\setup_mingw.ps1              # one-time MinGW toolchain
#    .\build_firecrawl_local.bat    # builds firecrawl-local.exe
```

**Checklist after install** — each line tells you if it worked:

| Step | Verify | Expected |
|------|--------|----------|
| 1 | `python -c "import streamlit, chromadb, langgraph, mcp; print('ok')"` | `ok` |
| 2 | `Test-Path node_modules\mcp-google-docs\dist\index.js` | `True` |
| 3 | `python -c "from dotenv import load_dotenv; import os; load_dotenv(); print(bool(os.getenv('NVIDIA_API_KEY')))"` | `True` |
| 4 | `Test-Path vectordb\chroma.sqlite3` | `True` |

---

## Configure

```powershell
Copy-Item .env.example .env     # then edit .env
```

`.env.example` documents every variable the code reads:

| Variable | Required | Used for |
|----------|----------|----------|
| `NVIDIA_API_KEY` | **yes** | the LLM — without it the first message fails with `OpenAIError: Missing credentials` |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | no | Google MCP auth (alternative to `client_secret.json`) |
| `GOOGLE_CLIENT_SECRET_JSON` | no | path to the Google OAuth JSON (default `./client_secret.json`) |
| `FIRECRAWL_BIN` | no | override the path to `firecrawl-local.exe` |

The agent uses:
- **LLM:** `nvidia/nemotron-3.5-lightning-30b-a3b`
- **Endpoint:** `https://integrate.api.nvidia.com/v1`
- **Client:** `llama_index.llms.openai_like.OpenAILike` (OpenAI-compatible)

To change the model, edit the `model=` value in `agent.py`.

---

## Build the knowledge base (RAG ingest)

1. Put your documents in `data/`.
2. Run ingestion:

```powershell
.\.venv\Scripts\python.exe ingest.py
```

This creates/updates the local ChromaDB in `vectordb/`.

Re-run `ingest.py` whenever you add, remove, or change files in `data/`.

---

## Run

```powershell
.\.venv\Scripts\activate
.\.venv\Scripts\streamlit run app.py --server.headless true
```

Then open **http://localhost:8501** (the terminal prints `Local URL:` too).

| | |
|---|---|
| **First start** | takes ~10–20 s: loads the LLM wiring, starts the MCP server and (on first ever run) downloads the `all-MiniLM-L6-v2` embedding model. |
| **Health check** | `Invoke-WebRequest http://localhost:8501/_stcore/health` → `200`. |
| **Confirm it works** | sidebar shows `nvidia/nemotron-3.5-lightning-30b-a3b`, type `Hi` → an answer with no tool calls. |
| **Stop** | `Ctrl+C` in that terminal, or `Get-Process streamlit \| Stop-Process -Force`. |
| **Other port** | `streamlit run app.py --server.port 8502` |
| **Code changes** | Streamlit caches imported modules — **restart the server** after editing `.py` files. |
| **Not running?** | If nothing answers on 8501, the command above isn't running in another terminal. Only one instance can hold the port. |

### Sidebar

| Button | What it does |
|--------|--------------|
| `💬 Chat` / `🔄 Workflows` | switch pages (only the active page runs) |
| `🗑 Clear chat` | clears the visible transcript |
| `🧠 Reset memory` | clears the agent's conversational memory (see below) |
| `🔌 Connect/Reconnect MCP` | (re)starts the Google MCP server and loads its 16 tools |

### Workflows tab

Ask the agent in **Chat** to build one, e.g.
`Build a workflow that takes a topic, looks for it online to gather resources, then writes an essay on it.`
It writes a JSON spec that `flowkit/` compiles into a langgraph graph; the
**Workflows** tab draws it on an interactive canvas of node cards — each card
says what kind of step it is, what it calls, why it exists (the agent writes a
one-line `description`), and how the last run went (status pill + duration).
Cards can be dragged, the view panned/zoomed, and while a run is in progress
the cards light up one by one as each step finishes. You can also run it with
live per-node progress, schedule it (interval or daily, with stored default
inputs), and delete it. Nodes needing tools this agent doesn't have are kept
in the design, marked `⚠️ unavailable` (dashed card), and skip with a message
at run time.

---

## What works if you skip a step

Every failure mode below was tested — **nothing crashes the app**, you just lose that feature:

| You skipped | Result |
|-------------|--------|
| `.env` / `NVIDIA_API_KEY` | App starts, chat input works, **first message fails** with `OpenAIError: Missing credentials`. |
| `npm install` | App runs with the 28 local tools; sidebar shows `🔌 Connect Google MCP` and an error caption. |
| `client_secret.json` (or Google env vars) | MCP connect fails with *“Set GOOGLE_CLIENT_ID/GOOGLE_CLIENT_SECRET or GOOGLE_CLIENT_SECRET_JSON.”* — everything else works. |
| `python ingest.py` | App runs; `knowledge_base_search` replies *“Knowledge base is empty. Add documents to the data/ folder and run: python ingest.py”*. |
| Firecrawl build | App runs; `firecrawl_scrape/crawl/map` return *“Firecrawl Local binary not found. Build it once with 'build_firecrawl_local.bat' …”*. |
| Internet (besides the LLM) | Weather/search/location tools error; chat and RAG still work. |

---

## Where your data lives

**Memory is local only — nothing is written to the cloud by us, and nothing is persisted to disk.**

| What | Where | Survives a restart? |
|------|-------|---------------------|
| **Conversational memory** | RAM — `ChatMemoryBuffer(token_limit=12000)` in `agent.py`; oldest messages are evicted past 12k tokens | ❌ lost on restart (use `🧠 Reset memory` to clear it on demand) |
| **Visible transcript** | Streamlit `st.session_state` (browser session) | ❌ lost on refresh/restart |
| **RAG documents & vectors** | `vectordb/` (ChromaDB, collection `agent_knowledge`) | ✅ until you delete it; rebuild with `ingest.py` |
| **Saved workflows + last run** | `workflow_defs/*.json` | ✅ |
| **Google OAuth token** | `~/.mcp-google-docs/token.json` (your home dir) | ✅ |
| **Embedding model cache** | HuggingFace cache (`~/.cache/huggingface`) | ✅ |

Data that *does* leave the machine, and to whom:

- **Conversation text → NVIDIA API** (`integrate.api.nvidia.com`) for inference. That's the LLM; we don't store the response anywhere.
- **Google MCP writes → your Google Drive/Docs/Sheets** — only when you connect it and the agent calls a write tool (`gdocs_append`, `gsheets_update`, …).
- **Live tools → public APIs**: ip-api.com, Open-Meteo, Google News RSS, and the pages Firecrawl fetches.

---

## Google MCP — what it does

`mcp_tools.py` runs the **`mcp-google-docs`** Node server over stdio (from
`node_modules/`) and wraps each of its 16 tools as a LlamaIndex tool, so the
agent can read and edit your Google documents from chat:

| Group | Tools |
|-------|-------|
| Auth | `auth_login`, `auth_status` |
| Drive | `gdrive_list`, `gdrive_search`, `gdrive_info` |
| Docs | `gdocs_read`, `gdocs_insert`, `gdocs_append`, `gdocs_replace` |
| Sheets | `gsheets_info`, `gsheets_read`, `gsheets_update`, `gsheets_batch_update`, `gsheets_append_row`, `gsheets_append_rows`, `gsheets_insert_rows` |

Setup is in **`MCP_SETUP_GUIDE.md`**: `npm install`, put `client_secret.json`
in the project root, click **Connect Google MCP**, complete the one-time
browser OAuth flow (the token is then cached in `~/.mcp-google-docs/token.json`).
It is optional — without it the agent still runs with its 28 local tools.

---

## Example prompts

- `Hi` (direct answer, no tools)
- `What time is it in Tokyo?` (uses `get_current_time`)
- `Where am I?` (uses `get_current_location`)
- `What is the weather in London today?` (uses `get_current_weather`)
- `What is the weather today?` (uses location + weather)
- `Petrol price in Delhi today` (uses `google_search`)
- `What does the ingested project doc say about ...?` (uses `knowledge_base_search` / RAG)
- `Build a workflow that takes a topic, looks for it online to gather resources, then writes an essay on it.` (designs a workflow in the 🔄 Workflows tab)
- `Summarize this page: <url>` (uses `firecrawl_scrape`, if built)
- `Create a Google Doc titled "Meeting notes" and append "action items"` (uses MCP, if connected)

---

## Notes

- The first ingestion/run may download the embedding model (`all-MiniLM-L6-v2`) locally; after that it is cached.
- If the agent can't find an answer in local docs, it will say so (and you can add more docs to `data/` then re-ingest).
- The `vectordb/` folder is generated content; you can delete it and rebuild with `ingest.py`.
- Live tools depend on third-party services being reachable (ip-api.com, Open-Meteo, Google News RSS). 

---

## Quick troubleshooting

- **`OpenAIError: Missing credentials`** on the first message: `.env` is missing or `NVIDIA_API_KEY` is empty. Copy `.env.example .env` and set the key, then restart Streamlit.
- **`ValueError` / model not found**: confirm the model name is available on NVIDIA API Catalog and set correctly in `agent.py`.
- **Sidebar shows `Connect Google MCP` instead of `16 Google tools connected`**: run `npm install`, make sure `client_secret.json` exists, then click the button. See `MCP_SETUP_GUIDE.md`.
- **`Knowledge base is empty`**: put docs in `data/` and run `python ingest.py`.
- **`Firecrawl Local binary not found`**: run `.\setup_mingw.ps1` then `.\build_firecrawl_local.bat` (needs Rust), or set `FIRECRAWL_BIN` in `.env`.
- **Tool errors for weather/location/search**: check internet access and service availability.
- **Port already in use**: `streamlit run app.py --server.port 8502`, or stop the old process with `Get-Process streamlit | Stop-Process -Force`.
- **Changed code but nothing happened**: restart Streamlit — imported modules are cached.
- **Event loop errors in Streamlit**: the project uses `nest_asyncio.apply()` and a sync wrapper; restart the app after code changes.
