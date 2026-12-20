"""
MCP (Model Context Protocol) client tools for LlamaIndex.

Connects to MCP servers over stdio and exposes their tools as LlamaIndex
``FunctionTool`` objects that the ``FunctionAgent`` can call.

Implemented server
------------------
``mcp-google-docs`` (installed locally in ``node_modules/``) provides
Google Drive + Google Docs + Google Sheets tools in one server:

    auth_login, auth_status,
    gdrive_list, gdrive_search, gdrive_info,
    gdocs_read, gdocs_insert, gdocs_append, gdocs_replace,
    gsheets_info, gsheets_read, gsheets_update, gsheets_batch_update,
    gsheets_append_row, gsheets_append_rows, gsheets_insert_rows

How a call works
----------------
Every tool call opens a *fresh* stdio connection to the server process,
performs the call, then shuts the process down. That keeps things simple and
self-healing (no leaked node processes, no shared event loop to fight with
Streamlit) and the node startup cost is only ~300-500 ms.

Each call runs in its own thread with its own event loop, so it never
interferes with the Streamlit script thread or the agent's loop.

Auth (one time)
---------------
The server needs ``GOOGLE_CLIENT_ID`` / ``GOOGLE_CLIENT_SECRET``. They are
read from the environment, falling back to ``client_secret.json``. The first
call to ``auth_login`` opens the browser for Google consent; the token is
stored in ``~/.mcp-google-docs/token.json`` and reused afterwards.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv

load_dotenv()

try:
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client, StdioServerParameters

    MCP_AVAILABLE = True
    MCP_IMPORT_ERROR = ""
except Exception as _mcp_exc:  # noqa: BLE001
    MCP_AVAILABLE = False
    MCP_IMPORT_ERROR = str(_mcp_exc)

from llama_index.core.tools import FunctionTool
from pydantic import create_model

from tools.registry import log_tool_start, log_tool_end

PROJECT_ROOT = Path(__file__).resolve().parent
GOOGLE_SERVER_ENTRY = PROJECT_ROOT / "node_modules" / "mcp-google-docs" / "dist" / "index.js"

# Default per-call timeout; auth_login needs longer because it waits for the
# user to click through Google's consent screen in the browser (the server
# itself allows up to 300s - see the patch note in MCP_SETUP_GUIDE.md).
DEFAULT_TIMEOUT = 60.0
AUTH_TIMEOUT = 320.0


# ---------------------------------------------------------------------------
# Credentials
# ---------------------------------------------------------------------------
def get_google_credentials() -> tuple[str, str]:
    """Return (client_id, client_secret) from env or client_secret.json."""
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    if client_id and client_secret:
        return client_id, client_secret

    secret_path = Path(os.getenv("GOOGLE_CLIENT_SECRET_JSON") or PROJECT_ROOT / "client_secret.json")
    if not secret_path.exists():
        raise RuntimeError(
            f"Google OAuth credentials not found (looked at {secret_path}). "
            "Set GOOGLE_CLIENT_ID/GOOGLE_CLIENT_SECRET or GOOGLE_CLIENT_SECRET_JSON."
        )

    data = json.loads(secret_path.read_text(encoding="utf-8"))
    for key in ("web", "installed", "desktop", "android", "ios"):
        if key in data and "client_id" in data[key]:
            return data[key]["client_id"], data[key]["client_secret"]

    raise RuntimeError(f"No client_id/client_secret found inside {secret_path}")


# ---------------------------------------------------------------------------
# Server configs
# ---------------------------------------------------------------------------
def build_mcp_configs() -> list[dict]:
    """Build the list of MCP stdio servers to connect to."""
    configs: list[dict] = []

    if GOOGLE_SERVER_ENTRY.exists():
        try:
            client_id, client_secret = get_google_credentials()
            configs.append(
                {
                    "name": "google",
                    "command": "node",
                    "args": [str(GOOGLE_SERVER_ENTRY)],
                    "cwd": str(PROJECT_ROOT),
                    "env": {
                        "GOOGLE_CLIENT_ID": client_id,
                        "GOOGLE_CLIENT_SECRET": client_secret,
                    },
                    "timeout": DEFAULT_TIMEOUT,
                    "list_timeout": 30.0,
                }
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[MCP] Google server skipped: {exc}")

    return configs


# Kept for backwards compatibility with agent.py / app.py
EXAMPLE_MCP_CONFIGS: list[dict] = build_mcp_configs()


# ---------------------------------------------------------------------------
# Schema conversion (MCP JSON Schema -> pydantic model for LlamaIndex)
# ---------------------------------------------------------------------------
_PRIMITIVES = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "array": list,
    "object": dict,
}


def _field_type(spec: dict[str, Any]):
    if not isinstance(spec, dict):
        return Any  # type: ignore[return-value]

    if "enum" in spec and spec.get("type") == "string":
        values = [v for v in spec["enum"] if isinstance(v, str)]
        if len(values) == 1:
            return Literal[values[0]]  # type: ignore[valid-type]
        if len(values) > 1:
            return Literal[tuple(values)]  # type: ignore[valid-type]

    if spec.get("type") == "array":
        items = spec.get("items") or {}
        inner = _field_type(items) if isinstance(items, dict) else Any
        return list[inner]  # type: ignore[valid-type]

    return _PRIMITIVES.get(spec.get("type", ""), Any)  # type: ignore[return-value]


def _build_fn_schema(mcp_tool) -> Any:
    """Create a pydantic model matching the MCP tool's input schema."""
    # mcp 2.x names the field `input_schema` (JSON alias `inputSchema`);
    # older SDK versions used `inputSchema` directly.
    spec = getattr(mcp_tool, "input_schema", None) or getattr(mcp_tool, "inputSchema", None) or {}
    if not isinstance(spec, dict):
        spec = {}
    properties = spec.get("properties") or {}
    required = set(spec.get("required") or [])

    fields: dict[str, Any] = {}
    for name, prop in properties.items():
        typ = _field_type(prop if isinstance(prop, dict) else {})
        fields[name] = (typ, ...) if name in required else (typ, None)

    if not fields:
        return None

    return create_model(f"{mcp_tool.name}_Schema", **fields)  # type: ignore[call-overload]


# ---------------------------------------------------------------------------
# Connection / invocation
# ---------------------------------------------------------------------------
def _params_from_config(cfg: dict) -> "StdioServerParameters":
    return StdioServerParameters(
        command=cfg["command"],
        args=list(cfg.get("args", [])),
        env=dict(cfg.get("env") or {}) or None,
        cwd=cfg.get("cwd"),
    )


async def _invoke_async(cfg: dict, tool_name: str, args: dict[str, Any], timeout: float) -> str:
    params = _params_from_config(cfg)
    try:
        with anyio.fail_after(timeout):
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool(tool_name, arguments=args or None)
    except TimeoutError:
        return (
            f"MCP tool '{tool_name}' timed out after {timeout:.0f}s. "
            "For auth_login this usually means the browser consent was not completed in time."
        )

    text_parts: list[str] = []
    for content in getattr(result, "content", None) or []:
        if getattr(content, "type", None) == "text":
            text_parts.append(content.text)
    output = "\n".join(text_parts).strip() if text_parts else str(result)

    if getattr(result, "isError", False):
        return f"MCP tool '{tool_name}' returned an error: {output}"
    return output or f"MCP tool '{tool_name}' completed with no output."


def _run_in_fresh_loop(coro_factory, timeout: float) -> str:
    """Run the coroutine in a brand-new thread + event loop and return its result.

    Keeps MCP calls isolated from Streamlit's script thread and from the
    agent's (nest_asyncio patched) event loop.
    """
    box: dict[str, Any] = {}

    def _runner() -> None:
        try:
            box["result"] = asyncio.run(coro_factory())
        except BaseException as exc:  # noqa: BLE001
            box["error"] = exc

    thread = threading.Thread(target=_runner, name="mcp-tool-call", daemon=True)
    thread.start()
    thread.join(timeout + 20)

    if thread.is_alive():
        return f"MCP call abandoned: exceeded {timeout:.0f}s."

    if "error" in box:
        raise box["error"]
    return box.get("result", "")


def _make_tool(cfg: dict, mcp_tool) -> FunctionTool:
    timeout = float(cfg.get("timeout", DEFAULT_TIMEOUT))
    if mcp_tool.name in ("auth_login",):
        timeout = max(timeout, AUTH_TIMEOUT)

    fn_schema = _build_fn_schema(mcp_tool)
    description = (mcp_tool.description or f"MCP tool: {mcp_tool.name}").strip()
    if mcp_tool.name == "auth_login":
        description += (
            " Opens the user's browser for Google consent; they must approve it "
            "within ~60 seconds. Call auth_status first to check."
        )

    def _log(args: dict[str, Any]) -> dict:
        event = log_tool_start(f"mcp:{mcp_tool.name}", args)
        event["_start_perf"] = time.perf_counter()
        return event

    if fn_schema is None:
        # Tool takes no arguments (auth_login / auth_status)
        def _fn_no_args() -> str:
            event = _log({})
            try:
                output = _run_in_fresh_loop(
                    lambda: _invoke_async(cfg, mcp_tool.name, {}, timeout), timeout
                )
            except Exception as exc:  # noqa: BLE001
                output = f"MCP tool '{mcp_tool.name}' failed: {exc}"
            log_tool_end(event, output)
            return output

        return FunctionTool.from_defaults(
            fn=_fn_no_args,
            name=mcp_tool.name,
            description=description,
        )

    def _fn(**kwargs: Any) -> str:
        args = {k: v for k, v in kwargs.items() if v is not None}
        event = _log(args)
        try:
            output = _run_in_fresh_loop(
                lambda: _invoke_async(cfg, mcp_tool.name, args, timeout), timeout
            )
        except Exception as exc:  # noqa: BLE001
            output = f"MCP tool '{mcp_tool.name}' failed: {exc}"
        log_tool_end(event, output)
        return output

    return FunctionTool.from_defaults(
        fn=_fn,
        name=mcp_tool.name,
        description=description,
        fn_schema=fn_schema,
    )


async def _list_tools_for(cfg: dict, timeout: float = 30.0):
    params = _params_from_config(cfg)
    with anyio.fail_after(timeout):
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                response = await session.list_tools()
                return list(response.tools or [])


def load_mcp_tools(server_configs: list[dict] | None = None) -> list[FunctionTool]:
    """
    Connect to each configured MCP server, list its tools and wrap them as
    LlamaIndex FunctionTool objects.

    Args:
        server_configs: list of dicts:
            [{"name": "google", "command": "node", "args": [...],
              "env": {...}, "cwd": "...", "timeout": 120.0}]

    Returns:
        List of FunctionTool objects ready for FunctionAgent(tools=[...]).
    """
    if not MCP_AVAILABLE:
        raise RuntimeError(
            f"The 'mcp' package is not available ({MCP_IMPORT_ERROR}). Run: pip install mcp"
        )

    configs = server_configs if server_configs is not None else build_mcp_configs()
    if not configs:
        return []

    wrapped: list[FunctionTool] = []
    errors: list[str] = []

    for cfg in configs:
        server_name = cfg.get("name", cfg.get("command", "mcp"))
        try:
            tools = _run_in_fresh_loop(
                lambda c=cfg: _list_tools_for(c),
                timeout=float(cfg.get("list_timeout", cfg.get("timeout", 30.0))),
            )
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{server_name}: {exc}")
            print(f"[MCP] Failed to list tools from '{server_name}': {exc}")
            continue

        count = 0
        for mcp_tool in tools:
            try:
                wrapped.append(_make_tool(cfg, mcp_tool))
                count += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{server_name}/{mcp_tool.name}: {exc}")
        print(f"[MCP] '{server_name}' exposed {count} tool(s)")

    if not wrapped and errors:
        raise RuntimeError("; ".join(errors))

    return wrapped
