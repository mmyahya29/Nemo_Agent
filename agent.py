import os
import time
import asyncio
import nest_asyncio
from dotenv import load_dotenv

load_dotenv()
nest_asyncio.apply()

from llama_index.core.agent.workflow import (
    FunctionAgent,
    AgentInput,
    AgentStream,
    ToolCall,
    ToolCallResult,
)
from llama_index.core.memory import ChatMemoryBuffer
from llama_index.llms.openai_like import OpenAILike
from llama_index.core.tools import FunctionTool

from tools import (
    get_current_time,
    get_current_location,
    get_current_weather,
    google_search,
    knowledge_base_search,
    fetch_webpage,
    open_url_in_browser,
    save_note_to_knowledge,
    list_knowledge_files,
    firecrawl_scrape,
    firecrawl_crawl,
    firecrawl_map,
    design_workflow,
    run_workflow,
    manage_workflow,
)
from tools.registry import clear_history, get_history, get_events

# MCP tools (Google Drive / Google Docs) — NOT loaded at import time.
# Load on demand via load_mcp_agent_tools() after user configures them.
from mcp_tools import load_mcp_tools, EXAMPLE_MCP_CONFIGS, MCP_AVAILABLE

_mcp_tools: list = []
_mcp_loaded = False
_mcp_error: str | None = None


def load_mcp_agent_tools() -> tuple[list, str | None]:
    """Load MCP tools on demand. Returns (tools, error_message)."""
    global _mcp_tools, _mcp_loaded, _mcp_error
    if _mcp_loaded:
        return _mcp_tools, _mcp_error
    if not MCP_AVAILABLE:
        _mcp_error = "'mcp' package not installed. Run: pip install mcp"
        _mcp_tools = []
        _mcp_loaded = True
        return _mcp_tools, _mcp_error
    try:
        _mcp_tools = load_mcp_tools(EXAMPLE_MCP_CONFIGS)
    except Exception as exc:  # noqa: BLE001
        _mcp_error = str(exc)
        _mcp_tools = []
    _mcp_loaded = True
    return _mcp_tools, _mcp_error


def get_mcp_status() -> dict:
    """Return MCP status dict for UI display."""
    return {
        "available": MCP_AVAILABLE,
        "loaded": _mcp_loaded,
        "tool_count": len(_mcp_tools),
        "error": _mcp_error,
        "tool_names": [t.metadata.name if hasattr(t, 'metadata') else str(t) for t in _mcp_tools],
    }

MODEL_NAME = "nvidia/nemotron-3.5-lightning-30b-a3b"

# ---------------------------------------------------------------------------
# Tool inventory
# ---------------------------------------------------------------------------
# One canonical list, used for three things: building the agent, answering
# "what can I actually call?" (workflow design needs this so it can mark nodes
# unavailable instead of inventing tools), and building the name -> tool index
# the workflow runner executes against.

LOCAL_TOOLS = [
    get_current_time,
    get_current_location,
    get_current_weather,
    google_search,
    knowledge_base_search,
    fetch_webpage,
    open_url_in_browser,
    save_note_to_knowledge,
    list_knowledge_files,
    firecrawl_scrape,
    firecrawl_crawl,
    firecrawl_map,
]

# A workflow that called design_workflow would recurse, so these are kept out
# of known_tool_names() even though the agent can call them.
WORKFLOW_TOOL_NAMES = ("design_workflow", "run_workflow", "manage_workflow")

WORKFLOW_TOOLS = [design_workflow, run_workflow, manage_workflow]

# The mcp-google-docs tool set, used only when MCP has not been loaded yet, so
# a workflow can still be designed (and correctly marked) before first use.
MCP_TOOL_NAMES_FALLBACK = [
    "auth_login", "auth_status",
    "gdrive_list", "gdrive_search", "gdrive_info",
    "gdocs_read", "gdocs_insert", "gdocs_append", "gdocs_replace",
    "gsheets_info", "gsheets_read", "gsheets_update", "gsheets_batch_update",
    "gsheets_append_row", "gsheets_append_rows", "gsheets_insert_rows",
]


def known_tool_names() -> list[str]:
    """Names of every tool the agent could call right now, minus the workflow tools."""
    names = [fn.__name__ for fn in LOCAL_TOOLS]
    tools, _ = load_mcp_agent_tools()
    if tools:
        names += [t.metadata.name for t in tools]
    else:
        names += MCP_TOOL_NAMES_FALLBACK
    return [n for n in names if n not in WORKFLOW_TOOL_NAMES]


_tool_index_cache: dict | None = None


def get_tool_index() -> dict:
    """Cached ``{name: FunctionTool}`` for every tool, used by the workflow runner."""
    global _tool_index_cache
    if _tool_index_cache is None:
        built = get_agent(memory)
        _tool_index_cache = {t.metadata.name: t for t in built.tools}
    return _tool_index_cache


llm = OpenAILike(
    model=MODEL_NAME,
    api_base="https://integrate.api.nvidia.com/v1",
    api_key=os.getenv("NVIDIA_API_KEY"),
    is_chat_model=True,
    is_function_calling_model=True,
    temperature=0.7,
    reuse_client=False,
    timeout=60.0,
)

# ---------------------------------------------------------------------------
# Memory — persists across turns within a session
# ---------------------------------------------------------------------------
# 12k tokens: a single tool-heavy turn (e.g. a Firecrawl crawl) can add several
# thousand tokens of tool output, and ChatMemoryBuffer.get() evicts the OLDEST
# messages first when over budget — at 6k the whole prior conversation was
# dropped after one crawl.
memory = ChatMemoryBuffer.from_defaults(token_limit=12000)


def get_agent(memory_instance=None):
    """Build a FunctionAgent with memory and all tools.

    Args:
        memory_instance: Optional ChatMemoryBuffer. If None, uses the module-level one.
    """
    mem = memory_instance or memory

    # Load MCP tools on demand (only when agent is first built)
    mcp_tools, _ = load_mcp_agent_tools()

    workflow = FunctionAgent(
        tools=[
            *LOCAL_TOOLS,
            *WORKFLOW_TOOLS,
            *mcp_tools,
        ],
        llm=llm,
        memory=mem,
        system_prompt=(
            "You are a helpful AI agent powered by NVIDIA Nemotron 3.5 "
            "(nvidia/nemotron-3.5-lightning-30b-a3b).\n"
            "You have tools for time, location, weather, web search, webpage reading,\n"
            "browser open, local notes, local RAG knowledge base, Google Drive/Docs (via MCP),\n"
            "and a self-hosted Firecrawl engine for unlimited web scraping and crawling.\n"
            "You can also DESIGN AND RUN multi-step workflows and automations yourself.\n\n"
            "MEMORY: You can remember earlier parts of this conversation. Use that\n"
            "context when the user refers to something discussed before.\n\n"
            "INSTRUCTIONS:\n"
            "- If you already know the answer from your own knowledge, answer directly WITHOUT using tools.\n"
            "- Use tools when needed:\n"
            "  * Local docs / ingested knowledge / project questions -> knowledge_base_search FIRST.\n"
            "  * Google Drive files -> gdrive_list / gdrive_search / gdrive_info.\n"
            "  * Google Docs content -> gdocs_read (read), gdocs_append / gdocs_insert / gdocs_replace (write).\n"
            "  * Google Sheets -> gsheets_read / gsheets_update / gsheets_append_row, etc.\n"
            "  * Time/date -> get_current_time.\n"
            "  * Where am I / my location -> get_current_location.\n"
            "  * Current weather -> get_current_weather (if city missing, get location then weather).\n"
            "  * Fresh news/prices/current events -> google_search.\n"
            "  * Read a web page's content -> firecrawl_scrape FIRST: it handles JavaScript,\n"
            "    anti-bot pages, and strips menus/ads to leave just the main content.\n"
            "  * Gather several pages of the SAME site at once -> firecrawl_crawl.\n"
            "  * Find out which URLs a site has -> firecrawl_map, then scrape the one you need.\n"
            "  * fetch_webpage is only a lighter fallback when firecrawl_scrape fails.\n"
            "  * If a scrape comes back empty or obviously cut off, retry it with render_js=true.\n"
            "  * Open a site for the user in their browser -> open_url_in_browser.\n"
            "  * Save a note into knowledge data folder -> save_note_to_knowledge.\n"
            "  * List known local data/DB files -> list_knowledge_files.\n"
            "GOOGLE AUTH: If a Google tool says 'Not authenticated', call auth_status to confirm,\n"
            "then call auth_login exactly once and tell the user a browser window opened and they\n"
            "must approve it. After that, retry the original Google tool.\n"
            "NEVER invent file IDs or document IDs - always find them with gdrive_search or gdrive_list first.\n"
            "WORKFLOWS AND AUTOMATIONS:\n"
            "- When the user asks you to build a workflow, pipeline, recipe, runbook or\n"
            "  automation, design it yourself with design_workflow(). Split the task into\n"
            "  single-step nodes: a 'tool' node calls exactly one tool you actually have,\n"
            "  an 'llm' node writes text from a prompt template, and an 'output' node marks\n"
            "  the final result. Connect them with edges. Save it, then tell the user it is\n"
            "  ready and where to run it (Workflows tab, or just ask you).\n"
            "- Every node is drawn as a card on the Workflows canvas, so give each one\n"
            "  a \"description\": one line saying WHY it exists and what it produces\n"
            "  (e.g. \"Finds fresh sources on the topic from the live web\"). The card\n"
            "  prints it, which is how a reader understands your graph at a glance.\n"
            "  Optional \"color\" restyles a card: '#0ea5e9' or a palette name\n"
            "  (input/tool/llm/output/note).\n"
            "- Do NOT wait for every tool to exist. If the design needs a capability you do\n"
            "  not have (sending email, posting to Slack, a database), still include that\n"
            "  node as kind='note' with an 'unavailable_reason' - it is marked unavailable\n"
            "  and skips with a clear message at run time. Never invent a tool name: only\n"
            "  use tools you were actually given.\n"
            "- Run a workflow with run_workflow(workflow_id, inputs_json). Inspect, list,\n"
            "  schedule or delete with manage_workflow(action=...).\n"
            "- To automate it, manage_workflow(action='set_automation', automation_json=\n"
            "  '{\"enabled\": true, \"kind\": \"interval\", \"every_minutes\": 60}') or\n"
            "  '{\"enabled\": true, \"kind\": \"daily\", \"at\": \"09:00\"}'.\n"
            "- In prompts, reference an input or an earlier node as {name}. To feed a\n"
            "  node's output into a tool argument use arg_map: {\"query\": \"$search\"}.\n"
            "- When you use a tool, wait for the result, then answer the user based on it.\n"
            "- Use as many tool calls as the task genuinely needs; there is no\n"
            "  fixed cap. But never re-run a tool that already returned a usable\n"
            "  result, and stop calling tools as soon as you can answer the\n"
            "  user's question with what you already have.\n"
            "- Always be concise and helpful."
        ),
    )
    return workflow


workflow = None
try:
    workflow = get_agent(memory)
except Exception as _wf_exc:  # noqa: BLE001
    print(f"[Agent] Could not build initial workflow: {_wf_exc}")


# 12, not 30: a runaway model can spend all 30 iterations on tool calls
# and then return an empty string. 12 keeps multi-tool turns working
# while capping the worst case.
_RUN_KWARGS = {
    "max_iterations": 12,
    "early_stopping_method": "generate",
}


def _run_workflow(user_msg: str, mem):
    """Start a workflow run and return its handler."""
    global workflow
    if workflow is None:
        workflow = get_agent(mem)
    return workflow.run(user_msg=user_msg, memory=mem, **_RUN_KWARGS)


async def run_agent(user_msg: str, memory_instance=None):
    """Run the agent and return (response_text, tool_calls)."""
    clear_history()
    mem = memory_instance or memory
    response = await _run_workflow(user_msg, mem)
    text = str(response).strip()
    calls = get_history()
    if not text:
        # Never hand the UI an empty bubble when the model runs out of steps.
        text = (
            f"I made {len(calls)} tool call(s) but ran out of steps before writing "
            "an answer. Try a narrower request — for example one specific URL, "
            "or a smaller page limit."
        )
    return text, calls


# ---------------------------------------------------------------------------
# Live activity streaming
# ---------------------------------------------------------------------------
# The UI shows what the agent is *doing* while it runs: reasoning, calling a
# tool, waiting on the network, writing the answer. FunctionAgent already
# publishes all of that to the workflow's event stream — it just was not being
# consumed anywhere.

_TOOL_VERBS = {
    "firecrawl_scrape": "🌐 scraping",
    "firecrawl_crawl": "🌐 crawling",
    "firecrawl_map": "🌐 mapping",
    "fetch_webpage": "🌐 fetching",
    "open_url_in_browser": "🌐 opening",
    "google_search": "🌐 searching",
    "get_current_time": "🕐",
    "get_current_weather": "🌤",
    "get_current_location": "📍",
    "save_note_to_knowledge": "📝 saving note",
    "list_knowledge_files": "📚 listing notes",
    "knowledge_base_search": "📚 searching notes",
}


def _tool_activity(name: str, args: dict | None) -> str:
    """One short grey line for a tool call, e.g. `🌐 scraping https://x.com`."""
    verb = _TOOL_VERBS.get(name)
    if verb is None:
        low = (name or "").lower()
        if low.startswith(("google", "drive", "doc")):
            verb = "📄 google"
        elif "search" in low:
            verb = "🌐 searching"
        elif any(k in low for k in ("scrape", "crawl", "fetch", "web")):
            verb = "🌐 fetching"
        else:
            verb = "⚙️ running"
    for key in ("url", "query", "q", "path", "file_path", "title"):
        val = (args or {}).get(key)
        if val:
            return f"{verb} {str(val)[:70]}"
    return f"{verb} `{name}`"


async def run_agent_stream(user_msg: str, memory_instance=None):
    """Run the agent, yielding live progress events as they happen.

    Event shapes:
      {"kind": "status",      "text": str}              brief grey activity line
      {"kind": "thinking",    "text": str}              model reasoning delta
      {"kind": "delta",       "text": str}              answer text delta
      {"kind": "tool_start",  "name", "args", "id"}     tool began (network/CPU)
      {"kind": "tool_end",    "name", "ms", "error", "id"}
      {"kind": "done",        "text", "tool_calls"}     authoritative final answer
    """
    clear_history()
    mem = memory_instance or memory
    handler = _run_workflow(user_msg, mem)

    pending: dict[str, float] = {}   # tool_id -> monotonic start time
    announced: set[str] = set()      # tool_ids already shown as "decided"

    async for ev in handler.stream_events():
        if isinstance(ev, AgentInput):
            yield {"kind": "status", "text": "🧠 thinking"}

        elif isinstance(ev, AgentStream):
            if ev.thinking_delta:
                yield {"kind": "thinking", "text": ev.thinking_delta}
            if ev.delta:
                yield {"kind": "delta", "text": ev.delta}
            for tc in ev.tool_calls or []:
                if tc.tool_id in announced:
                    continue
                announced.add(tc.tool_id)
                yield {"kind": "status", "text": f"🔧 decided to call `{tc.tool_name}`"}

        elif isinstance(ev, ToolCall):
            if ev.tool_id in pending:
                continue
            pending[ev.tool_id] = time.monotonic()
            yield {
                "kind": "tool_start",
                "name": ev.tool_name,
                "args": ev.tool_kwargs or {},
                "id": ev.tool_id,
            }
            yield {"kind": "status", "text": _tool_activity(ev.tool_name, ev.tool_kwargs)}

        elif isinstance(ev, ToolCallResult):
            t0 = pending.pop(ev.tool_id, None)
            ms = int((time.monotonic() - t0) * 1000) if t0 is not None else None
            err = bool(getattr(ev.tool_output, "is_error", False))
            yield {
                "kind": "tool_end",
                "name": ev.tool_name,
                "ms": ms,
                "error": err,
                "id": ev.tool_id,
            }
            done = "❌ failed" if err else "✅ done"
            tail = f" in {ms} ms" if ms is not None else ""
            yield {"kind": "status", "text": f"{done} `{ev.tool_name}`{tail}"}

    result = await handler
    text = str(result).strip()
    calls = get_history()
    if not text:
        text = (
            f"I made {len(calls)} tool call(s) but ran out of steps before writing "
            "an answer. Try a narrower request — for example one specific URL, "
            "or a smaller page limit."
        )
    yield {"kind": "done", "text": text, "tool_calls": calls}


def _get_loop():
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    if loop.is_closed():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop


def run_agent_sync(user_msg: str, memory_instance=None):
    """Synchronous wrapper for Streamlit/background thread."""
    return _get_loop().run_until_complete(run_agent(user_msg, memory_instance))


def run_agent_stream_sync(user_msg: str, memory_instance=None):
    """Synchronous, step-wise driver for `run_agent_stream`.

    Pulls exactly one event per iteration so the caller can repaint the UI
    between events instead of waiting for the whole run to finish.
    """
    loop = _get_loop()
    stream = run_agent_stream(user_msg, memory_instance).__aiter__()
    try:
        while True:
            try:
                yield loop.run_until_complete(stream.__anext__())
            except StopAsyncIteration:
                break
    finally:
        try:
            loop.run_until_complete(stream.aclose())
        except Exception:  # noqa: BLE001
            pass


def reset_memory():
    """Clear the agent memory (start a fresh conversation).

    Clears the buffer *in place* instead of rebinding the module global, so
    every module holding a reference (app.py, tests) keeps seeing the same,
    now-empty buffer.
    """
    memory.reset()
