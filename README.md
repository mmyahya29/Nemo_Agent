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
│   ├── spec.py             #   schema + validation + Mermaid rendering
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

- Python 3.10+ (tested with Python 3.12)
- A NVIDIA API key (for the LLM) from NVIDIA API Catalog
- Internet access for the LLM and live tools (weather/search/location). RAG retrieval itself is local after ingestion.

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
cd F:\limeox\Agent

# 1. Python environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Node environment (MCP Google Docs server)
npm install

# 3. Secrets — copy these in by hand (they are not in the repo)
#    .env                 -> NVIDIA_API_KEY=...
#    client_secret.json   -> Google OAuth client (see MCP_SETUP_GUIDE.md)

# 4. Local RAG database (rebuilds vectordb/ from data/)
python ingest.py

# 5. Optional: local Firecrawl for web crawl/scrape (no API key)
#    .\setup_mingw.ps1              # one-time MinGW toolchain
#    .\build_firecrawl_local.bat    # builds firecrawl-local.exe
```

---

## Configure

Create/update `.env` in the project root:

```env
NVIDIA_API_KEY=your_nvidia_api_key_here
```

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

## Run the web UI

```powershell
.\.venv\Scripts\streamlit run app.py --server.headless true
```

Open the URL shown in the terminal (usually `http://localhost:8501`).

---

## Example prompts

- `Hi` (direct answer, no tools)
- `What time is it in Tokyo?` (uses `get_current_time`)
- `Where am I?` (uses `get_current_location`)
- `What is the weather in London today?` (uses `get_current_weather`)
- `What is the weather today?` (uses location + weather)
- `Petrol price in Delhi today` (uses `google_search`)
- `What does the ingested project doc say about ...?` (uses `knowledge_base_search` / RAG)

---

## Notes

- The first ingestion/run may download the embedding model (`all-MiniLM-L6-v2`) locally; after that it is cached.
- If the agent can't find an answer in local docs, it will say so (and you can add more docs to `data/` then re-ingest).
- The `vectordb/` folder is generated content; you can delete it and rebuild with `ingest.py`.
- Live tools depend on third-party services being reachable (ip-api.com, Open-Meteo, Google News RSS). 

---

## Quick troubleshooting

- **`ValueError` / model not found**: confirm the model name is available on NVIDIA API Catalog and set correctly in `agent.py`.
- **Tool errors for weather/location/search**: check internet access and service availability.
- **RAG returns nothing relevant**: ensure docs are in `data/`, re-run `ingest.py`, and ask a question that matches the document content.
- **Event loop errors in Streamlit**: the project uses `nest_asyncio.apply()` and a sync wrapper; restart the app after code changes.
