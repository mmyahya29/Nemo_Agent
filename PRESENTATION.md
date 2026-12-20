# Nemotron Agent — Architecture & Integration Presentation

**28 tools · 1 LLM · 1 self-hosted scraper · 1 MCP bridge · no paid tool APIs**

| | |
|---|---|
| **LLM** | `nvidia/nemotron-3.5-lightning-30b-a3b` via NVIDIA API Catalog |
| **Agent framework** | LlamaIndex `FunctionAgent` (async workflow) |
| **UI** | Streamlit, default chatbot layout + live activity panel |
| **Tools** | 12 local Python + 16 MCP Google = **28** |
| **Memory** | `ChatMemoryBuffer`, 12 000-token rolling budget |
| **RAG** | ChromaDB + `all-MiniLM-L6-v2`, fully local |
| **Scraper** | Firecrawl **built from source**, runs on this machine, no API key |

---

## 1. Master architecture — how everything connects

```mermaid
flowchart TB
    USER(("👤 User"))

    subgraph UI["🖥️ Streamlit UI — app.py"]
        CHAT["Chat bubbles"]
        ACT["Live activity panel<br/>🧠 thinking · 🔧 tool · ✍️ streaming"]
        SB["Sidebar<br/>memory count · MCP status"]
    end

    subgraph CORE["🧠 Agent core — agent.py"]
        RUN["run_agent_stream_sync()<br/>one event per iteration"]
        FA["FunctionAgent<br/>LlamaIndex workflow"]
        SP["System prompt<br/>tool-routing rules"]
        MEM["ChatMemoryBuffer<br/>12 000 tokens"]
        LLM["OpenAILike client<br/>function-calling enabled"]
        REG["tools/registry.py<br/>duration + call history"]
    end

    subgraph L12["🔧 Local Python tools (9) — tools/"]
        direction LR
        A1["get_current_time<br/>get_current_location<br/>get_current_weather"]
        A2["google_search<br/>fetch_webpage"]
        A3["knowledge_base_search"]
        A4["open_url_in_browser<br/>save_note_to_knowledge<br/>list_knowledge_files"]
    end

    subgraph FC["🔥 Self-hosted Firecrawl (3)"]
        direction LR
        A5["firecrawl_scrape"]
        A6["firecrawl_crawl"]
        A7["firecrawl_map"]
        BIN["firecrawl-local.exe<br/>21.5 MB · v0.1.1"]
        CHROME["headless Chrome<br/>--browser always"]
    end

    subgraph MCPB["🔌 MCP bridge — mcp_tools.py"]
        STDIO["stdio JSON-RPC<br/>fresh node process per call"]
        NODE["node dist/index.js<br/>mcp-google-docs 1.0.2"]
    end

    subgraph G16["📄 Google tools (16)"]
        direction LR
        GA["auth (2)"]
        GD["Drive (3)"]
        GO["Docs (4)"]
        GS["Sheets (7)"]
    end

    subgraph EXT["🌐 External endpoints"]
        NV["integrate.api.nvidia.com"]
        WEB["Any website"]
        GAPI["Google OAuth + APIs"]
        FREE["ip-api.com · Open-Meteo<br/>Bing · Google News RSS"]
        RAG[("ChromaDB ./vectordb")]
        HF["MiniLM-L6-v2<br/>local CPU embeddings"]
    end

    USER --> CHAT
    CHAT --> RUN
    RUN --> FA
    FA --- SP
    FA --- MEM
    FA <-->|"AgentStream / ToolCall events"| ACT
    SB -.-> MEM

    FA -->|"tools JSON-schema"| LLM
    LLM -->|"HTTPS chat/completions"| NV

    FA --> L12
    FA --> MCPB
    FA --> A5
    FA --> A6
    FA --> A7
    FA --> REG

    A1 --> FREE
    A2 --> FREE
    A3 --> RAG
    RAG --- HF
    A4 -.->|"opens"| USER

    A5 --> BIN
    A6 --> BIN
    A7 --> BIN
    BIN --> CHROME
    BIN --> WEB

    MCPB --> NODE
    NODE --> GA
    NODE --> GD
    NODE --> GO
    NODE --> GS
    GA --> GAPI
    GD --> GAPI
    GO --> GAPI
    GS --> GAPI

    classDef local fill:#e8f4ff,stroke:#2b6cb0
    classDef fc fill:#fff4e5,stroke:#c05621
    classDef mcp fill:#f0e8ff,stroke:#6b46c1
    classDef ext fill:#f7f7f7,stroke:#718096
    class A1,A2,A3,A4 local
    class A5,A6,A7,BIN,CHROME fc
    class GA,GD,GO,GS,NODE,STDIO mcp
    class NV,WEB,GAPI,FREE,RAG,HF ext
```

---

## 2. How the LLM connects to each tool

**The model never executes anything.** It only emits JSON naming a function and its arguments. Python executes it.

### 2.1 The schema path (tool → model)

```
Python def firecrawl_scrape(url, full_page=False, render_js=False)
        │
        ▼  FunctionTool.from_defaults(fn=..., name=..., description=...)
LlamaIndex FunctionTool  ── exposes metadata.fn_schema (pydantic model)
        │
        ▼  LlamaIndex serialises every tool's schema
JSON Schema array  ──  sent as the `tools` parameter of the request
        │
        ▼  HTTPS POST
integrate.api.nvidia.com/v1/chat/completions
        │
        ▼  model picks a function
{ "tool_calls": [ { "function": { "name": "firecrawl_scrape",
                                  "arguments": "{\"url\":\"https://…\"}" } } ] }
        │
        ▼  llm.get_tool_calls_from_response()  →  ToolSelection
FunctionAgent dispatches  →  tool.acall(**kwargs)  →  returns ToolOutput (str)
        │
        ▼  result appended to memory, loop repeats
```

Every tool therefore needs exactly three things to be visible to the model:

1. **`name`** — the identifier the model writes back
2. **`description`** — *the real routing signal*. Written in second person, telling the model **when** to use it and **when not to**
3. **`fn_schema`** — types + defaults, so the model fills arguments correctly

> Example — `google_search`'s description explicitly says *"Do NOT use this for general knowledge the model already knows."* That single sentence is what stops the agent from burning a network call on "what is Python?".

### 2.2 One turn, end to end

```mermaid
sequenceDiagram
    participant U as 👤 User
    participant A as app.py
    participant F as FunctionAgent
    participant M as Memory
    participant L as NVIDIA Nemotron
    participant T as Tool
    participant X as Backend

    U->>A: "Scrape https://example.com"
    A->>F: user_msg
    F->>M: read rolling history
    F->>L: system prompt + history + 28 tool schemas
    L-->>F: thinking_delta… (streamed to UI)
    L-->>F: tool_call: firecrawl_scrape(url)
    F->>T: acall(url="https://example.com")
    T->>X: subprocess / HTTP / node
    X-->>T: result
    T-->>F: ToolOutput (clipped to 4 000 chars)
    F->>M: append tool result
    F->>L: history + tool result
    L-->>F: final answer (streamed token by token)
    F-->>A: StopEvent
    A-->>U: answer + activity trail
```

Loop bound: **`max_iterations = 12`** with `early_stopping_method="generate"` — if the model spends all 12 steps on tools, LlamaIndex forces a final generation, so the user always gets an answer, never an empty bubble.

### 2.3 The live activity stream

`FunctionAgent` already publishes everything to the workflow's event stream — it just wasn't being consumed. `run_agent_stream()` now reads it:

| Event | Payload | What the UI shows |
|---|---|---|
| `AgentInput` | — | `🧠 thinking` |
| `AgentStream` | `thinking_delta` | `🧠 …reasoning tail (170 chars)` |
| `AgentStream` | `delta` | answer text, token by token |
| `AgentStream` | `tool_calls` | `🔧 decided to call \`firecrawl_scrape\`` |
| `ToolCall` | name, kwargs | `🌐 scraping https://…` |
| `ToolCallResult` | output | `✅ done \`firecrawl_scrape\` in 688 ms` |
| `StopEvent` | final text | authoritative answer replaces the stream |

```mermaid
flowchart LR
    E["Workflow events"] --> S["run_agent_stream()"]
    S --> D["run_agent_stream_sync()<br/>pulls ONE event"]
    D --> P["_run_turn() in app.py<br/>repaints between events"]
    P --> P1["activity_slot — grey panel"]
    P --> P2["answer_slot — streamed text"]
    P1 --> H["stored in message.activity<br/>replayed for history"]
```

---

## 3. Complete tool inventory — all 28

### 3.1 Local Python tools (9 + 3 Firecrawl)

| # | Tool | File | Backend / how it works |
|---|---|---|---|
| 1 | `get_current_time` | `time_tool.py` | Python `zoneinfo`, IANA tz. **No network.** |
| 2 | `get_current_location` | `location.py` | `GET http://ip-api.com/json/` — city/region/country/tz/coords |
| 3 | `get_current_weather` | `weather.py` | Open-Meteo **geocoding** → **forecast**. Both free, no key |
| 4 | `google_search` | `search.py` | Google News RSS + Bing HTML scraping. **No Search API key** |
| 5 | `knowledge_base_search` | `knowledge.py` | ChromaDB query + `MiniLM-L6-v2` embeddings, local |
| 6 | `fetch_webpage` | `webpage.py` | `requests` + `BeautifulSoup` — plain HTTP, **no JS** |
| 7 | `open_url_in_browser` | `browser.py` | Python `webbrowser` → the user's default browser |
| 8 | `save_note_to_knowledge` | `tasks.py` | Writes a file into `./data/` for later `ingest.py` |
| 9 | `list_knowledge_files` | `tasks.py` | Lists `./data/` + `./vectordb/` status |
| 10 | `firecrawl_scrape` | `firecrawl_scrape.py` | `firecrawl-local.exe scrape <url> --markdown` |
| 11 | `firecrawl_crawl` | `firecrawl_crawl.py` | `firecrawl-local.exe crawl <url> --limit N --max-depth D` |
| 12 | `firecrawl_map` | `firecrawl_map.py` | `firecrawl-local.exe map <url> [--search s]` |

**Routing priority** (from the system prompt):

```
knowledge_base_search  → local docs / project questions
firecrawl_scrape       → read one web page  (preferred)
firecrawl_crawl        → several pages of the SAME site
firecrawl_map          → discover URLs first, then scrape
fetch_webpage          → lighter fallback when scrape fails
google_search          → fresh news / prices / current events
```

### 3.2 Google tools via MCP (16)

| Group | Count | Tools |
|---|---|---|
| **Auth** | 2 | `auth_login`, `auth_status` |
| **Drive** | 3 | `gdrive_list`, `gdrive_search`, `gdrive_info` |
| **Docs** | 4 | `gdocs_read`, `gdocs_insert`, `gdocs_append`, `gdocs_replace` |
| **Sheets** | 7 | `gsheets_info`, `gsheets_read`, `gsheets_update`, `gsheets_batch_update`, `gsheets_append_row`, `gsheets_append_rows`, `gsheets_insert_rows` |
| | **16** | |

**Never invent IDs** — the prompt forces `gdrive_search` / `gdrive_list` first. If a Google tool returns *"Not authenticated"*, the agent calls `auth_status` → `auth_login` **once** → tells the user a browser window opened → retries.

---

## 4. How the MCP Google bridge works

```mermaid
sequenceDiagram
    participant F as FunctionAgent
    participant P as _make_tool wrapper
    participant T as new thread + asyncio.run
    participant N as node dist/index.js
    participant G as Google APIs

    F->>P: gdocs_read(documentId, ...)
    P->>P: log_tool_start("mcp:gdocs_read")
    P->>T: spawn thread, fresh event loop
    T->>N: spawn node process (stdio)
    N->>T: initialize handshake
    T->>N: tools/call {name, arguments}
    N->>G: OAuth bearer token
    G-->>N: document content
    N-->>T: JSON-RPC result (text content)
    T-->>P: string
    P->>P: log_tool_end → duration + preview
    P-->>F: ToolOutput
    Note over N: process exits<br/>no leaked node processes
```

**Design choices that matter:**

| Choice | Why |
|---|---|
| **Fresh process per call** | Self-healing, no leaked `node` processes, no shared event loop to fight with Streamlit. Cost: ~300–500 ms node startup |
| **Own thread + own `asyncio.run`** | Isolated from Streamlit's script thread *and* from the agent's `nest_asyncio`-patched loop |
| **JSON Schema → pydantic** | `_build_fn_schema()` converts MCP's `inputSchema` into a pydantic model so LlamaIndex can validate and advertise it |
| **`auth_login` timeout 320 s** | It waits for the human to click through Google's consent screen |
| **Lazy load** | MCP tools are **not** loaded at import time — only when the agent is first built, so the app starts fast |

**Credentials:** `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` from `.env`, falling back to `client_secret.json`. Token persists at `~/.mcp-google-docs/token.json`.

---

## 5. Making Firecrawl work locally (no API key, no cloud)

### 5.1 The problem chain

```mermaid
flowchart TB
    P1["Goal: unlimited crawl + scrape<br/>❌ no Firecrawl API key<br/>❌ no cloud URL"] --> P2["Firecrawl ships a Rust CLI<br/>at apps/local → firecrawl-local"]
    P2 --> P3{"Windows default target<br/>x86_64-pc-windows-msvc"}
    P3 --> P4["❌ needs link.exe<br/>+ Windows SDK<br/>+ vcvarsall.bat"]
    P4 --> P5{"Can we install them?"}
    P5 -->|"no Windows SDK,<br/>session NOT elevated"| P6["✅ Switch to<br/>x86_64-pc-windows-gnu<br/>+ portable MinGW-w64 GCC"]
    P6 --> P7{"Cargo build scripts &<br/>proc-macros compile for<br/>the HOST triple"}
    P7 --> P8["❌ an MSVC host still needs link.exe"]
    P8 --> P9["✅ Install the GNU toolchain too:<br/>rustup toolchain install<br/>stable-x86_64-pc-windows-gnu"]
    P9 --> P10["cargo +stable-x86_64-pc-windows-gnu<br/>build --release --target x86_64-pc-windows-gnu"]
    P10 --> P11["✅ firecrawl-local.exe<br/>21.5 MB · v0.1.1<br/>build time 10 m 51 s"]

    classDef ok fill:#e6ffed,stroke:#2f855a
    classDef bad fill:#fff5f5,stroke:#c53030
    class P4,P8 bad
    class P6,P9,P10,P11 ok
```

**No installers, no admin rights, no Windows SDK** — MinGW is extracted as a plain archive into the project:

```
.toolchain/mingw64/bin/gcc.exe      ← 106 MB, SHA256-verified
winlibs-x86_64-posix-seh-gcc-16.2.0-mingw-w64ucrt-14.0.0-r3
```

`build_firecrawl_local.bat` wires it together:

```bat
set "PATH=%MINGW%;%USERPROFILE%\.cargo\bin;%PATH%"
set "CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc"
cargo +stable-x86_64-pc-windows-gnu build --release --target x86_64-pc-windows-gnu
```

> **Excluded subcommands:** `search`, `find-tools`, `data` — they call Firecrawl **Cloud** and would need an API key. Only `scrape`, `crawl`, `map` are exposed to the agent.

### 5.2 The CLI contract the tools rely on

```bash
firecrawl-local scrape <url> --markdown [--full-page]
firecrawl-local crawl  <url> --limit N --max-depth D [--entire-domain]
firecrawl-local map    <url> [--search s]

# global flag, placed BEFORE the subcommand:
firecrawl-local --browser auto|never|always scrape <url>
```

JSON on stdout: `{"success":true,"data":[…]}` for scrape/crawl, `{"success":true,"links":[…]}` for map, with `errors[]` alongside.

### 5.3 The Python wrapper — `tools/_firecrawl.py`

| Helper | Purpose |
|---|---|
| `find_binary()` | `FIRECRAWL_BIN` env → 2 candidate paths → `PATH`. Cached after first lookup |
| `run_firecrawl()` | `subprocess.run` with capture + 180 s timeout. Maps failures to exit codes `124` (timeout), `126` (can't run), `127` (not built) |
| `parse_json()` | Tolerant parser — falls back to the outermost `{…}` if stdout has stray noise |
| `probe_reachable()` | Pre-flight reachability check (see bug #1 below) |
| `clip()` | Output caps so tool output can't blow the memory budget |

**Output caps** — chosen to protect the 12 000-token memory budget:

| Tool | Cap |
|---|---|
| `firecrawl_scrape` | 4 000 chars |
| `firecrawl_crawl` | 6 000 chars |
| `firecrawl_map` | 3 000 chars |

### 5.4 Four real bugs the test suite caught

```mermaid
flowchart LR
    B1["1 · Dead host reported as<br/>'No URLs found'<br/>map exits 0 with links:[]"] --> F1["probe_reachable()<br/>verify before claiming emptiness"]
    B2["2 · Crawl's DNS error discarded<br/>sits in errors[] of a<br/>SUCCESSFUL payload"] --> F2["Surface it:<br/>Crawl failed for url: err"]
    B3["3 · One crawl wiped the whole<br/>conversation<br/>9000+4000+8000+8000 ≈ 7 250 tokens<br/>vs 6 000 budget → get_all=14, get=1"] --> F3["Caps 8000→4000, 9000→6000,<br/>4000→3000<br/>token_limit 6 000 → 12 000"]
    B4["4 · Runaway loop<br/>29 tool calls, ~300 s,<br/>EMPTY answer"] --> F4["max_iterations 30 → 12<br/>+ empty-answer fallback<br/>+ prompt: never re-run a working tool"]

    classDef bug fill:#fff5f5,stroke:#c53030
    classDef fix fill:#e6ffed,stroke:#2f855a
    class B1,B2,B3,B4 bug
    class F1,F2,F3,F4 fix
```

---

## 6. Memory & context management

```mermaid
flowchart LR
    subgraph TURN["One turn"]
        IN["user msg"] --> BUF
        subgraph BUF["ChatMemoryBuffer — 12 000 tokens"]
            direction TB
            M1["user"]
            M2["assistant (tool_call)"]
            M3["tool result ← clipped to 4/6/3 k"]
            M4["assistant (final)"]
        end
        BUF --> GET["memory.get()<br/>oldest-first eviction"]
        GET --> LLM["NVIDIA Nemotron"]
        LLM --> OUT["answer"]
        OUT --> BUF
    end

    OVER["⚠️ over budget"] -.->|"evicts OLDEST first"| GET
```

**Why 12 000, not 6 000:** a single tool-heavy turn can add ≈7 250 tokens of tool output. At a 6 000 budget, `ChatMemoryBuffer.get()` evicted *everything* down to the last message — **the agent forgot the entire prior conversation** after one crawl. Fixed on both sides: tighter output caps *and* a doubled budget. Verified: `get_all=8, get=8` after the same sequence.

---

## 7. Core libraries

### Python runtime

| Layer | Library | Role |
|---|---|---|
| **Agent framework** | `llama-index-core` | `FunctionAgent`, workflow steps, tool dispatch, event stream |
| **LLM client** | `llama-index-llms-openai-like` | OpenAI-compatible client → NVIDIA endpoint, function calling |
| **Embeddings** | `llama-index-embeddings-huggingface` | `sentence-transformers/all-MiniLM-L6-v2`, CPU, free |
| **Vector store** | `chromadb` + `llama-index-vector-stores-chroma` | local RAG at `./vectordb`, collection `agent_knowledge` |
| **UI** | `streamlit` | chat UI, `st.empty()` placeholders for live streaming |
| **MCP client** | `mcp` | stdio `ClientSession`, `list_tools`, `call_tool` |
| **HTTP** | `requests` | weather, location, search, reachability probe |
| **HTML parsing** | `beautifulsoup4` | `fetch_webpage` text extraction |
| **Async glue** | `nest-asyncio` | lets the sync Streamlit thread drive the async workflow |
| **Env** | `python-dotenv` | `NVIDIA_API_KEY`, Google creds, `FIRECRAWL_BIN` |
| **Schema** | `pydantic` | MCP JSON Schema → tool argument models |

### Build toolchain (Firecrawl)

| Tool | Version | Why |
|---|---|---|
| **Rust / cargo** | 1.100.1 | compiles `firecrawl-local` |
| **rustup target** | `x86_64-pc-windows-gnu` | avoids the missing Windows SDK |
| **rustup toolchain** | `stable-x86_64-pc-windows-gnu` | build scripts & proc-macros must link as GNU too |
| **MinGW-w64 GCC** | 16.2.0 (winlibs, UCRT, SEH) | portable linker, SHA256-verified, no installer |

### Node

| Package | Version | Role |
|---|---|---|
| **mcp-google-docs** | 1.0.2 (in `node_modules/`) | one MCP server exposing Drive + Docs + Sheets |

---

## 8. File map

```
F:\limeox\Agent\
├── app.py                    Streamlit UI + live activity panel
├── agent.py                  LLM, FunctionAgent, memory, event streaming
├── mcp_tools.py              MCP stdio bridge → 16 FunctionTools
├── ingest.py                 ./data → ChromaDB ./vectordb
├── tools/
│   ├── registry.py           duration + call history (not a tool)
│   ├── _firecrawl.py         shared Firecrawl helper (not a tool)
│   ├── time_tool.py  location.py  weather.py  search.py
│   ├── knowledge.py webpage.py  browser.py  tasks.py
│   └── firecrawl_scrape.py  firecrawl_crawl.py  firecrawl_map.py
├── build_firecrawl_local.bat cargo build wrapper
├── setup_mingw.ps1           portable MinGW installer
├── firecrawl/                cloned source
│   └── apps/local/target/x86_64-pc-windows-gnu/release/firecrawl-local.exe
├── .toolchain/mingw64/       GCC 16.2.0
└── node_modules/mcp-google-docs/
```

---

## 9. Verified state

| Check | Result |
|---|---|
| Dev test suites (files since removed in cleanup) | **22 / 22** tool-level · **18 / 18** agent-level |
| Live UI, scrape + crawl + 7-tool turn | ✅ |
| Memory after tool-heavy turn | `get_all = 8, get = 8` (was `14 / 1`) |
| Console errors | **0** |
| Firecrawl binary | `firecrawl-local 0.1.1` |
| Tool backends needing a paid API key | **0** (only the LLM is a cloud API — NVIDIA API Catalog, free credits) |
