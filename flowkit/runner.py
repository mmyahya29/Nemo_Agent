"""Compile a workflow spec into a real **langgraph** ``StateGraph`` and run it.

Why langgraph: it owns the graph semantics -- topological scheduling, parallel
branches, conditional edges, retries and streaming -- so this module only has to
describe *what* each node does. Nodes are plain async functions that call our
existing LlamaIndex tools or the NVIDIA model, so a workflow runs on exactly the
same capabilities as the chat agent.

Every node writes its result into state under its own node id, which is what lets
a later node's prompt reference ``{search}`` or an ``arg_map`` reference
``$search``.
"""

from __future__ import annotations

import asyncio
import operator
import time
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, StateGraph

from .spec import (
    annotate_availability,
    clip,
    eval_condition,
    get_entry,
    now_iso,
    resolve_args,
    resolve_template,
    validate_spec,
)

RUN_TIMEOUT_S = 300
PREVIEW = 400

# node id -> compiled graph, invalidated whenever the spec version changes.
_compile_cache: dict[str, tuple[int, Any]] = {}


class WorkflowError(RuntimeError):
    """Raised when a spec cannot be compiled or a run cannot start."""


# ---------------------------------------------------------------------------
# Capability lookups (lazy: agent imports tools, not the other way round)
# ---------------------------------------------------------------------------

def _tool_index() -> dict:
    import agent  # noqa: PLC0415

    return agent.get_tool_index()


def _llm():
    import agent  # noqa: PLC0415

    return agent.llm


# ---------------------------------------------------------------------------
# Compilation
# ---------------------------------------------------------------------------

def _state_schema(keys: set[str]):
    # ``__trace__`` uses a reducer because a node with two outgoing edges runs
    # both children in the same superstep -- without it langgraph refuses two
    # writes to one key ("Can receive only one value per step").
    fields: dict[str, Any] = {k: Any for k in sorted(keys)}
    fields["__trace__"] = Annotated[list, operator.add]
    return TypedDict("WorkflowState", fields, total=False)


def _make_tool_node(node: dict, unavailable: dict):
    """Node fn that calls one of the agent's tools."""
    tool_name = str(node.get("tool") or "")
    nid = node["id"]

    async def fn(state):
        trace: list = []
        started = time.perf_counter()

        if tool_name in unavailable:
            reason = unavailable[tool_name]
            value = f"⚠️ SKIPPED — {reason}"
            trace.append(
                {
                    "node": nid,
                    "label": node.get("label") or nid,
                    "kind": "tool",
                    "tool": tool_name,
                    "status": "unavailable",
                    "ms": 0,
                    "preview": reason,
                }
            )
            return {nid: value, "__trace__": trace}

        try:
            tool = _tool_index().get(tool_name)
            if tool is None:
                raise KeyError(tool_name)
            args = resolve_args(node, state)
            out = await tool.acall(**args)
            value = str(getattr(out, "raw_output", out))
            status, err = "ok", None
        except Exception as exc:  # noqa: BLE001 -- a failing node must not kill the run
            value = f"❌ {tool_name} failed: {exc}"
            status, err = "error", str(exc)

        trace.append(
            {
                "node": nid,
                "label": node.get("label") or nid,
                "kind": "tool",
                "tool": tool_name,
                "status": status,
                "error": err,
                "ms": int((time.perf_counter() - started) * 1000),
                "preview": clip(value, PREVIEW),
            }
        )
        return {nid: value, "__trace__": trace}

    fn.__name__ = f"node_{nid}"
    return fn


def _make_llm_node(node: dict):
    """Node fn that runs a prompt template through the NVIDIA model."""
    nid = node["id"]
    prompt_tpl = str(node.get("prompt") or "")

    async def fn(state):
        trace: list = []
        started = time.perf_counter()
        prompt = resolve_template(prompt_tpl, state)
        try:
            resp = await _llm().acomplete(prompt)
            value = str(resp).strip() or "(the model returned an empty response)"
            status, err = "ok", None
        except Exception as exc:  # noqa: BLE001
            value = f"❌ llm node failed: {exc}"
            status, err = "error", str(exc)

        trace.append(
            {
                "node": nid,
                "label": node.get("label") or nid,
                "kind": "llm",
                "status": status,
                "error": err,
                "ms": int((time.perf_counter() - started) * 1000),
                "preview": clip(value, PREVIEW),
            }
        )
        return {nid: value, "__trace__": trace}

    fn.__name__ = f"node_{nid}"
    return fn


def _make_note_node(node: dict):
    """Node fn for a capability we do not have -- skips with a clear message."""
    nid = node["id"]
    reason = str(
        node.get("unavailable_reason")
        or f"'{node.get('label') or nid}' is not available in this agent"
    )

    async def fn(state):
        trace: list = []
        value = f"⚠️ SKIPPED — {reason}"
        trace.append(
            {
                "node": nid,
                "label": node.get("label") or nid,
                "kind": "note",
                "status": "unavailable",
                "ms": 0,
                "preview": reason,
            }
        )
        return {nid: value, "__trace__": trace}

    fn.__name__ = f"node_{nid}"
    return fn


def _make_passthrough_node(node: dict, kind: str):
    """Node fn for input / output / note nodes (no side effects)."""
    nid = node["id"]
    source = node.get("from")

    async def fn(state):
        trace: list = []
        value = state.get(source, "") if source else state.get(nid, "")
        trace.append(
            {
                "node": nid,
                "label": node.get("label") or nid,
                "kind": kind,
                "status": "ok",
                "ms": 0,
                "preview": clip(str(value), PREVIEW),
            }
        )
        return {nid: value, "__trace__": trace}

    fn.__name__ = f"node_{nid}"
    return fn


def compile_workflow(spec: dict):
    """Turn a spec into a compiled langgraph app (cached per id+version)."""
    errs = validate_spec(spec)
    if errs:
        raise WorkflowError("; ".join(errs))

    wf_id = str(spec.get("id") or "adhoc")
    version = int(spec.get("version") or 0)
    cached = _compile_cache.get(wf_id)
    if cached and cached[0] == version:
        return cached[1]

    annotated = annotate_availability(spec)
    nodes = annotated["nodes"]
    edges = spec.get("edges") or []
    entry = get_entry(spec)

    # Tools missing on this machine -> nodes that skip with an explanation.
    unavailable: dict[str, str] = {}
    for n in nodes:
        if n.get("kind") == "tool" and not n.get("available", True):
            unavailable[str(n.get("tool"))] = str(n.get("unavailable_reason") or "not available")

    inputs = set(spec.get("inputs") or [])
    keys = set(inputs) | {n["id"] for n in nodes} | {"__trace__", "__last__"}
    graph = StateGraph(_state_schema(keys))

    for n in nodes:
        kind = n.get("kind")
        if kind == "tool":
            fn = _make_tool_node(n, unavailable)
        elif kind == "llm":
            fn = _make_llm_node(n)
        elif kind == "note":
            fn = _make_note_node(n)
        else:
            fn = _make_passthrough_node(n, str(kind))
        graph.add_node(n["id"], fn)

    graph.set_entry_point(entry)

    outgoing: dict[str, list[dict]] = {}
    for e in edges:
        outgoing.setdefault(str(e.get("from")), []).append(e)

    for n in nodes:
        src = n["id"]
        outs = outgoing.get(src, [])
        cond = [e for e in outs if e.get("when")]
        plain = [e for e in outs if not e.get("when")]

        if not outs:
            graph.add_edge(src, END)
        elif not cond:
            for e in plain:
                graph.add_edge(src, str(e.get("to")))
        else:
            # Conditional edges: conditions are checked in order and the first
            # unconditional edge (if any) is the fallback.
            path_map: dict[str, str] = {}
            for i, e in enumerate(cond):
                path_map[f"c{i}"] = str(e.get("to"))
            fallback = str(plain[0].get("to")) if plain else END
            path_map["__fallback__"] = fallback

            def router(state, _cond=cond, _path=path_map):
                for i, e in enumerate(_cond):
                    if eval_condition(e.get("when") or {}, state):
                        return f"c{i}"
                return "__fallback__"

            graph.add_conditional_edges(src, router, path_map)

    app = graph.compile()
    _compile_cache[wf_id] = (version, app)
    return app


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------

def _final_text(spec: dict, state: dict) -> str:
    outputs = [n for n in spec.get("nodes", []) if n.get("kind") == "output"]
    if outputs:
        parts = [str(state.get(n["id"]) or "").strip() for n in outputs]
        parts = [p for p in parts if p]
        if parts:
            return "\n\n".join(parts)
    last = state.get("__last__")
    if last and state.get(last):
        return str(state[last])
    for n in reversed(spec.get("nodes", [])):
        val = state.get(n.get("id"))
        if val:
            return str(val)
    return ""


async def run_workflow_async(spec: dict, inputs: dict | None = None, on_node=None) -> dict:
    """Execute a workflow and return a run record.

    ``on_node(node_id, update)`` fires as each node finishes, which is how the
    UI paints live progress instead of showing one long spinner.
    """
    errs = validate_spec(spec)
    if errs:
        raise WorkflowError("; ".join(errs))

    app = compile_workflow(spec)
    seed: dict[str, Any] = {k: "" for k in (spec.get("inputs") or [])}
    for k, v in (inputs or {}).items():
        seed[k] = str(v)
    seed["__trace__"] = []

    started = time.perf_counter()
    # Accumulate the streamed updates ourselves so callers get both the live
    # per-node callbacks and the final state.
    state: dict[str, Any] = dict(seed)
    try:
        async with asyncio.timeout(RUN_TIMEOUT_S):
            async for chunk in app.astream(seed, stream_mode="updates"):
                if not isinstance(chunk, dict):
                    continue
                for node_id, update in chunk.items():
                    if not isinstance(update, dict):
                        continue
                    for key, val in update.items():
                        if key == "__trace__" and isinstance(val, list):
                            state.setdefault("__trace__", []).extend(val)
                        else:
                            state[key] = val
                    if on_node is not None:
                        try:
                            on_node(node_id, update)
                        except Exception:  # noqa: BLE001 -- a UI callback must not kill a run
                            pass
    except asyncio.TimeoutError:
        return {
            "ok": False,
            "error": f"Workflow exceeded the {RUN_TIMEOUT_S}s timeout.",
            "trace": [],
            "outputs": {},
            "text": "",
            "ms": int((time.perf_counter() - started) * 1000),
            "finished_at": now_iso(),
        }

    final_state = state
    trace = list(final_state.get("__trace__") or [])
    if trace:
        final_state["__last__"] = trace[-1]["node"]

    errors = [t for t in trace if t.get("status") == "error"]
    skipped = [t for t in trace if t.get("status") == "unavailable"]
    outputs = {
        n["id"]: str(final_state.get(n["id"]) or "")
        for n in spec.get("nodes", [])
        if n.get("kind") == "output"
    }
    if not outputs:
        last = trace[-1]["node"] if trace else None
        if last:
            outputs = {last: str(final_state.get(last) or "")}

    return {
        "ok": not errors,
        "error": ("; ".join(f"{t['node']}: {t['error']}" for t in errors) or None),
        "trace": trace,
        "outputs": outputs,
        "text": _final_text(spec, final_state),
        "skipped": [t["node"] for t in skipped],
        "ms": int((time.perf_counter() - started) * 1000),
        "finished_at": now_iso(),
    }


def run_workflow_sync(spec: dict, inputs: dict | None = None, on_node=None) -> dict:
    """Thread-safe synchronous wrapper (used by the UI and the scheduler)."""
    from .sync import run_in_fresh_loop  # noqa: PLC0415

    return run_in_fresh_loop(run_workflow_async(spec, inputs, on_node=on_node))
