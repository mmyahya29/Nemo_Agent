"""Our own workflow canvas: n8n-style, self-explaining node cards.

Why not Mermaid: Mermaid draws an abstract flowchart -- every node is the same
shape, there is no status, no timing, no output, and nothing is interactive.
This module draws the workflow instead as **node cards**:

* each card says what kind of step it is (icon + kind word + accent colour),
* what it calls (tool name / model / prompt preview),
* why it exists -- the agent writes a one-line ``description`` per node,
* how the last run went (status pill with duration, output preview on hover),
* unavailable steps are dashed and labelled, so the design still explains
  itself.

The canvas is dynamic: cards fade in, a running card pulses, edges light up as
they complete, cards can be dragged, and the view can be panned/zoomed.
Everything is one self-contained HTML document (no CDN, no dependencies)
rendered by ``st.iframe``.
"""

from __future__ import annotations

import json
from typing import Any

from .spec import annotate_availability, get_entry, valid_color

# --- layout constants (CSS px inside the iframe) ---------------------------
NODE_W = 236
NODE_H = 142
GAP_X = 96
GAP_Y = 34
PAD = 30

# --- palette ---------------------------------------------------------------
# Kind accents (n8n-ish, one colour per step type); a node may override with
# its own "color".
KIND_STYLE: dict[str, dict[str, str]] = {
    "input":  {"icon": "📥", "word": "INPUT",  "accent": "#3b82f6"},
    "tool":   {"icon": "🔧", "word": "TOOL",   "accent": "#14b8a6"},
    "llm":    {"icon": "🧠", "word": "MODEL",  "accent": "#8b5cf6"},
    "output": {"icon": "✅", "word": "OUTPUT", "accent": "#22c55e"},
    "note":   {"icon": "📝", "word": "NOTE",   "accent": "#f59e0b"},
}

def accent_for(node: dict) -> str:
    """Accent colour for a node: its own ``color`` if valid, else its kind's."""
    color = node.get("color")
    if valid_color(color):
        v = str(color).strip().lower()
        if v in KIND_STYLE:
            return KIND_STYLE[v]["accent"]
        return v
    return KIND_STYLE.get(str(node.get("kind")), KIND_STYLE["note"])["accent"]


# ---------------------------------------------------------------------------
# Layout -- layered (longest-path) left-to-right, one column per rank
# ---------------------------------------------------------------------------

def _ranks(nodes: list[dict], edges: list[dict]) -> dict[str, int]:
    """Rank of every node = longest path from the entry.

    Relaxed for at most ``len(nodes)`` passes, so an accidental cycle settles
    instead of looping forever.
    """
    ids = [str(n.get("id")) for n in nodes]
    rank = {i: 0 for i in ids}
    known = set(ids)
    pairs = [
        (str(e.get("from")), str(e.get("to")))
        for e in edges
        if isinstance(e, dict) and str(e.get("from")) in known and str(e.get("to")) in known
    ]
    for _ in range(max(len(ids), 1)):
        changed = False
        for src, dst in pairs:
            if rank[dst] < rank[src] + 1:
                rank[dst] = rank[src] + 1
                changed = True
        if not changed:
            break
    return rank


def layout(spec: dict) -> dict:
    """Compute card positions and the world size for *spec*.

    Returns ``{"nodes": [...], "edges": [...], "w": int, "h": int}`` where each
    node carries ``x``/``y`` (top-left, world coordinates).
    """
    annotated = annotate_availability(spec)
    nodes = [dict(n) for n in annotated.get("nodes") or []]
    edges = [dict(e) for e in spec.get("edges") or [] if isinstance(e, dict)]
    if not nodes:
        return {"nodes": [], "edges": [], "w": 2 * PAD, "h": 2 * PAD}

    ids = [str(n.get("id")) for n in nodes]
    index = {nid: i for i, nid in enumerate(ids)}
    rank = _ranks(nodes, edges)

    # Column membership, then one barycentre pass so branches fan out in the
    # order their parents appear (fewer crossing edges).
    columns: dict[int, list[dict]] = {}
    for n in nodes:
        columns.setdefault(rank[str(n.get("id"))], []).append(n)

    preds: dict[str, list[str]] = {i: [] for i in ids}
    for e in edges:
        src, dst = str(e.get("from")), str(e.get("to"))
        if src in index and dst in index and src != dst:
            preds[dst].append(src)

    for r in sorted(columns):
        if r == 0:
            continue

        def key(n: dict, _p=preds, _i=index):
            ps = _p.get(str(n.get("id"))) or []
            vals = [_i[p] for p in ps if p in _i]
            return sum(vals) / len(vals) if vals else _i[str(n.get("id"))]

        columns[r].sort(key=key)

    max_rank = max(rank.values()) if rank else 0
    rows = max(len(v) for v in columns.values())
    world_h = 2 * PAD + rows * NODE_H + (rows - 1) * GAP_Y
    world_w = 2 * PAD + (max_rank + 1) * NODE_W + max_rank * GAP_X

    for r, col in columns.items():
        col_h = len(col) * NODE_H + (len(col) - 1) * GAP_Y
        y0 = (world_h - col_h) / 2
        x = PAD + r * (NODE_W + GAP_X)
        for i, n in enumerate(col):
            n["x"] = round(x)
            n["y"] = round(y0 + i * (NODE_H + GAP_Y))

    out_nodes = [n for r in sorted(columns) for n in columns[r]]
    return {"nodes": out_nodes, "edges": edges, "w": world_w, "h": world_h}


# ---------------------------------------------------------------------------
# Run status
# ---------------------------------------------------------------------------

def build_statuses(trace: list[dict]) -> dict[str, dict]:
    """Trace entries (newest wins) keyed by node id -- what the canvas paints."""
    out: dict[str, dict] = {}
    for entry in trace or []:
        if not isinstance(entry, dict):
            continue
        nid = str(entry.get("node") or "")
        if nid:
            out[nid] = entry
    return out


def _node_status(node: dict, statuses: dict[str, dict] | None, preds: list[str]) -> str:
    """Status a card should show.

    ``statuses is None`` -> design view (everything "ready"). Once a run starts
    (``{}``) we cannot see *which* node has started -- the runner only streams
    completions -- so a node whose parents are all done is painted "running".
    """
    nid = str(node.get("id"))
    if statuses is None:
        return "ready" if node.get("available", True) else "unavailable"
    entry = statuses.get(nid)
    if entry:
        return str(entry.get("status") or "ok")
    if not node.get("available", True):
        return "unavailable"
    if all(p in statuses for p in preds):
        return "running"
    return "pending"


# ---------------------------------------------------------------------------
# Model -> JSON
# ---------------------------------------------------------------------------

def build_model(spec: dict, statuses: dict[str, dict] | None = None) -> dict:
    """Everything the canvas needs, as plain JSON-serialisable data."""
    placed = layout(spec)
    nodes, edges = placed["nodes"], placed["edges"]
    ids = {str(n.get("id")) for n in nodes}

    preds: dict[str, list[str]] = {i: [] for i in ids}
    succs: dict[str, list[str]] = {i: [] for i in ids}
    for e in edges:
        src, dst = str(e.get("from")), str(e.get("to"))
        if src in ids and dst in ids:
            succs[src].append(dst)
            preds[dst].append(src)

    cards = []
    for n in nodes:
        nid = str(n.get("id"))
        kind = str(n.get("kind") or "note")
        style = KIND_STYLE.get(kind, KIND_STYLE["note"])
        status = _node_status(n, statuses, preds.get(nid, []))
        entry = (statuses or {}).get(nid) or {}
        ms = entry.get("ms")
        cards.append(
            {
                "id": nid,
                "kind": kind,
                "icon": style["icon"],
                "word": style["word"],
                "accent": accent_for(n),
                "label": str(n.get("label") or nid),
                "tool": str(n.get("tool") or ""),
                "description": str(n.get("description") or ""),
                "available": bool(n.get("available", True)),
                "reason": str(n.get("unavailable_reason") or ""),
                "x": n.get("x", PAD),
                "y": n.get("y", PAD),
                "status": status,
                "ms": ms,
                "error": str(entry.get("error") or ""),
                "preview": str(entry.get("preview") or ""),
                "detail": _detail(n),
            }
        )

    link_rows = []
    for e in edges:
        src, dst = str(e.get("from")), str(e.get("to"))
        if src not in ids or dst not in ids:
            continue
        when = e.get("when") if isinstance(e.get("when"), dict) else None
        src_status = next((c["status"] for c in cards if c["id"] == src), "pending")
        if src_status in ("ok", "unavailable"):
            edge_state = "done"
        elif src_status == "running":
            edge_state = "active"
        else:
            edge_state = "pending"
        label = ""
        if when:
            label = str(
                when.get("field", "").lstrip("$") + " " + str(when.get("op", "truthy"))
                + (" " + str(when.get("value", "")) if "value" in when else "")
            ).strip()
        link_rows.append(
            {"from": src, "to": dst, "label": label, "state": edge_state}
        )

    entry_id = str(get_entry(spec) or "")
    return {
        "wf_id": str(spec.get("id") or "adhoc"),
        "name": str(spec.get("name") or ""),
        "entry": entry_id,
        "nodes": cards,
        "edges": link_rows,
        "w": placed["w"],
        "h": placed["h"],
        "nw": NODE_W,
        "nh": NODE_H,
        "running": statuses is not None,
        "done_count": len(statuses or {}),
        "total": len(cards),
    }


def _detail(node: dict) -> dict:
    """The hover/click payload: everything that explains this step."""
    kind = str(node.get("kind") or "")
    detail: dict[str, Any] = {"kind": kind}
    if kind == "tool":
        detail["tool"] = str(node.get("tool") or "")
        detail["args"] = node.get("args") or {}
        detail["arg_map"] = node.get("arg_map") or {}
    elif kind == "llm":
        detail["prompt"] = str(node.get("prompt") or "")
    elif kind in ("output", "input"):
        detail["from"] = str(node.get("from") or "")
    if node.get("unavailable_reason"):
        detail["reason"] = str(node.get("unavailable_reason"))
    return detail


# ---------------------------------------------------------------------------
# HTML document
# ---------------------------------------------------------------------------

def canvas_html(
    spec: dict,
    statuses: dict[str, dict] | None = None,
    *,
    height: int | None = None,
) -> str:
    """A full HTML document for ``st.iframe`` that draws the workflow."""
    model = build_model(spec, statuses)
    payload = json.dumps(model, ensure_ascii=False, separators=(",", ":"))
    # Workflow text is authored by the LLM: stop a "</script>" in a label from
    # breaking out of the payload. JS escapes again on every insert.
    payload = payload.replace("</", "<\\/")
    html = _DOCUMENT.replace("/*__PAYLOAD__*/null", payload)
    return html


def canvas_height(spec: dict) -> int:
    """Iframe height that fits the layout without scrolling."""
    h = layout(spec)["h"]
    return int(max(340, min(640, h + 48)))


_DOCUMENT = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  :root {
    /* defaults; overwritten at boot from the host Streamlit theme */
    --bg:#f4f5f8; --card:#ffffff; --panel:#ffffff; --ink:#1f2430; --muted:#6b7280;
    --line:#e3e6ec; --dot:#d5d9e0;
    --ok:#15803d; --warn:#b45309; --bad:#b91c1c;
  }
  * { box-sizing: border-box; }
  html, body { margin:0; padding:0; height:100%; overflow:hidden; }
  body {
    font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
    color: var(--ink); background: var(--bg);
    -webkit-font-smoothing: antialiased;
  }
  #canvas {
    position:relative; width:100%; height:100%; overflow:hidden;
    background-color: var(--bg);
    background-image: radial-gradient(circle at 1px 1px, var(--dot) 1.1px, transparent 0);
    background-size: 22px 22px;
    cursor: grab;
  }
  #canvas.grabbing { cursor: grabbing; }
  #world { position:absolute; left:0; top:0; transform-origin:0 0; }
  #edges { position:absolute; left:0; top:0; overflow:visible; pointer-events:none; }

  /* ---- edges ---- */
  .edge { fill:none; stroke:#b9c0cc; stroke-width:2; }
  .edge.done { stroke:#22c55e; stroke-width:2.2; }
  .edge.pending { stroke:#c9cfda; }
  .edge.active { stroke:#f59e0b; stroke-width:2.4; stroke-dasharray:9 7;
                 animation: dash .75s linear infinite; }
  @keyframes dash { to { stroke-dashoffset:-32; } }
  .elabel { font-size:10.5px; fill:var(--muted); font-weight:600; letter-spacing:.02em;
            paint-order:stroke; stroke:var(--bg); stroke-width:3px; stroke-linejoin:round; }

  /* ---- node cards ---- */
  .node {
    position:absolute; width:236px; height:142px; background:var(--card);
    border:1px solid var(--line); border-left:4px solid var(--accent,#14b8a6);
    border-radius:12px; padding:9px 11px 8px; overflow:hidden;
    box-shadow:0 1px 2px rgba(16,24,40,.06), 0 8px 18px -12px rgba(16,24,40,.35);
    cursor: grab; user-select:none; touch-action:none;
    animation: pop .34s cubic-bezier(.2,.8,.3,1.08) both;
    transition: box-shadow .15s ease, border-color .15s ease;
  }
  @keyframes pop { from { opacity:0; transform: translateY(9px) scale(.96); }
                   to   { opacity:1; transform:none; } }
  .node:active { cursor:grabbing; }
  .node:hover { box-shadow:0 2px 4px rgba(16,24,40,.08), 0 16px 30px -14px rgba(16,24,40,.45); z-index:6; }
  .node.selected { outline:2px solid var(--accent); outline-offset:1px; z-index:7; }
  .node.dragging { z-index:9; box-shadow:0 10px 26px -8px rgba(16,24,40,.45); }

  .node.status-unavailable { border-style:dashed; border-left-style:solid;
                             background:color-mix(in srgb, var(--ink) 3%, var(--card)); }
  .node.status-error { border-left-color:#dc2626; }
  .node.status-running::after {
    content:''; position:absolute; inset:0; border-radius:9px; pointer-events:none;
    box-shadow: inset 0 0 0 2px #f59e0b; animation: glow 1.3s ease-in-out infinite;
  }
  @keyframes glow { 0%,100% { opacity:.3 } 50% { opacity:1 } }
  .node.status-pending { opacity:.62; }

  .n-head { display:flex; align-items:center; gap:6px; margin-bottom:5px; }
  .n-icon { font-size:13px; line-height:1; }
  .n-kind { font-size:9.5px; font-weight:800; letter-spacing:.09em;
            color:var(--accent); background:color-mix(in srgb, var(--accent) 15%, var(--card));
            padding:2.5px 6px; border-radius:5px; }
  .n-pill { margin-left:auto; font-size:10px; font-weight:700; padding:2.5px 7px;
            border-radius:999px; background:color-mix(in srgb, var(--ink) 7%, var(--card));
            color:var(--muted); white-space:nowrap; }
  .n-pill.ok { background:color-mix(in srgb, #22c55e 20%, var(--card)); color:var(--ok); }
  .n-pill.error { background:color-mix(in srgb, #dc2626 20%, var(--card)); color:var(--bad); }
  .n-pill.running { background:color-mix(in srgb, #f59e0b 22%, var(--card)); color:var(--warn); }
  .n-pill.unavailable { background:color-mix(in srgb, #f59e0b 22%, var(--card)); color:var(--warn); }
  .n-title { font-size:13.5px; font-weight:700; line-height:1.25; margin-bottom:3px;
             white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .n-sub { font-size:11px; font-family: ui-monospace, "Cascadia Mono", Consolas, monospace;
           color:color-mix(in srgb, var(--accent) 74%, var(--ink));
           white-space:nowrap; overflow:hidden; text-overflow:ellipsis;
           margin-bottom:4px; }
  .n-sub.model { font-family:inherit; font-weight:600; }
  .n-desc { font-size:11px; line-height:1.35; color:var(--muted);
            display:-webkit-box; -webkit-line-clamp:3; -webkit-box-orient:vertical;
            overflow:hidden; }
  .n-desc.empty { opacity:.65; font-style:italic; }

  .port { position:absolute; width:10px; height:10px; border-radius:50%;
          background:#fff; border:2.5px solid var(--accent,#14b8a6); top:50%;
          transform:translateY(-50%); }
  .port.in { left:-6px; } .port.out { right:-6px; }

  /* ---- controls, legend, tooltip, detail ---- */
  .ctl { position:absolute; top:10px; right:10px; display:flex; gap:6px; z-index:12; }
  .ctl button { width:29px; height:29px; border-radius:8px; border:1px solid var(--line);
                background:var(--card); color:var(--muted); font-size:14px; line-height:1;
                cursor:pointer; box-shadow:0 1px 2px rgba(0,0,0,.14); }
  .ctl button:hover { background:color-mix(in srgb, var(--ink) 7%, var(--card)); color:var(--ink); }
  .legend { position:absolute; left:10px; bottom:9px; display:flex; gap:10px;
            background:var(--panel); border:1px solid var(--line);
            border-radius:9px; padding:5px 9px; font-size:10px; color:var(--muted);
            z-index:11; }
  .legend span { display:flex; align-items:center; gap:4px; font-weight:600; }
  .legend i { width:8px; height:8px; border-radius:3px; display:inline-block; }
  .counter { position:absolute; right:10px; bottom:9px; font-size:10.5px; font-weight:700;
             color:var(--muted); background:var(--panel); border:1px solid var(--line);
             border-radius:999px; padding:4px 10px; z-index:11; }

  #tip { position:absolute; z-index:30; max-width:330px; background:#111827;
         color:#e5e7eb; padding:9px 11px; border-radius:9px; font-size:11.5px;
         line-height:1.45; box-shadow:0 12px 26px -10px rgba(0,0,0,.55);
         pointer-events:none; opacity:0; transition: opacity .12s ease; }
  #tip.show { opacity:1; }
  #tip b { color:#fff; }
  #tip .t-meta { color:#9ca3af; font-size:10.5px; margin-top:4px; }
  #tip .t-ok { color:#4ade80; } #tip .t-bad { color:#f87171; }

  #detail { position:absolute; left:10px; top:10px; width:340px; max-height:calc(100% - 60px);
            background:var(--card); border:1px solid var(--line); border-radius:12px;
            box-shadow:0 18px 40px -18px rgba(0,0,0,.55); z-index:25; overflow:hidden;
            display:none; }
  #detail.show { display:block; animation: pop .2s ease both; }
  .d-head { display:flex; align-items:center; gap:7px; padding:9px 11px;
            border-bottom:1px solid var(--line);
            background:color-mix(in srgb, var(--ink) 4%, var(--card)); }
  .d-head .d-title { font-size:13px; font-weight:700; flex:1; overflow:hidden;
                     text-overflow:ellipsis; white-space:nowrap; }
  .d-close { border:0; background:transparent; font-size:16px; cursor:pointer;
             color:var(--muted); line-height:1; padding:0 2px; }
  .d-body { padding:10px 12px 12px; overflow:auto; max-height:340px; font-size:11.5px;
            line-height:1.5; color:var(--ink); }
  .d-body .k { font-size:9.5px; font-weight:800; letter-spacing:.08em; color:var(--muted);
               margin:9px 0 3px; }
  .d-body .k:first-child { margin-top:0; }
  .d-body pre { margin:0; white-space:pre-wrap; word-break:break-word;
                background:color-mix(in srgb, var(--ink) 6%, var(--card));
                border:1px solid var(--line); border-radius:7px; padding:7px 8px;
                font-size:10.5px; font-family: ui-monospace, Consolas, monospace;
                max-height:130px; overflow:auto; }
  .d-body .chip { display:inline-block;
                  background:color-mix(in srgb, #6366f1 22%, var(--card));
                  color:color-mix(in srgb, #6366f1 65%, var(--ink));
                  border-radius:5px; padding:1.5px 6px; font-size:10.5px;
                  font-family:ui-monospace, Consolas, monospace; margin:0 4px 4px 0; }
  .d-body .muted { color:var(--muted); font-style:italic; }
  .d-body .err { color:var(--bad); }

  @media (prefers-reduced-motion: reduce) {
    .node, .edge.active, .node.status-running::after { animation:none !important; }
  }
</style>
</head>
<body>
<div id="canvas">
  <div id="world">
    <svg id="edges" xmlns="http://www.w3.org/2000/svg">
      <defs>
        <marker id="ah" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7"
                markerHeight="7" orient="auto-start-reverse">
          <path d="M0,1 L9,5 L0,9 z" fill="#b9c0cc"></path>
        </marker>
        <marker id="ah-done" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7"
                markerHeight="7" orient="auto-start-reverse">
          <path d="M0,1 L9,5 L0,9 z" fill="#22c55e"></path>
        </marker>
        <marker id="ah-active" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7"
                markerHeight="7" orient="auto-start-reverse">
          <path d="M0,1 L9,5 L0,9 z" fill="#f59e0b"></path>
        </marker>
      </defs>
      <g id="edges-g"></g>
    </svg>
    <div id="nodes"></div>
  </div>

  <div class="ctl">
    <button id="zout" title="Zoom out">−</button>
    <button id="zin" title="Zoom in">＋</button>
    <button id="zfit" title="Fit to view">⌖</button>
    <button id="zreset" title="Reset node positions">↺</button>
  </div>
  <div class="legend">
    <span><i style="background:#3b82f6"></i>input</span>
    <span><i style="background:#14b8a6"></i>tool</span>
    <span><i style="background:#8b5cf6"></i>model</span>
    <span><i style="background:#22c55e"></i>output</span>
    <span><i style="background:#f59e0b"></i>note</span>
  </div>
  <div class="counter" id="counter"></div>
  <div id="tip"></div>
  <div id="detail">
    <div class="d-head">
      <span class="d-title" id="d-title"></span>
      <button class="d-close" id="d-close" title="Close">✕</button>
    </div>
    <div class="d-body" id="d-body"></div>
  </div>
</div>

<script>
const D = /*__PAYLOAD__*/null;
const NW = D.nw, NH = D.nh;
const canvas = document.getElementById('canvas');
const world = document.getElementById('world');
const nodesEl = document.getElementById('nodes');
const edgesG = document.getElementById('edges-g');
const tip = document.getElementById('tip');
const detail = document.getElementById('detail');
const byId = {};
D.nodes.forEach(n => { byId[n.id] = n; });

const view = { tx: 24, ty: 24, k: 1 };
const storeKey = 'wfcanvas:' + D.wf_id;

function esc(s) {
  return String(s === null || s === undefined ? '' : s)
    .replace(/[&<>"']/g, c => ({ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }[c]));
}
function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
function fmtMs(ms) {
  if (ms === null || ms === undefined) return '';
  return ms >= 1000 ? (ms / 1000).toFixed(1) + 's' : ms + 'ms';
}

/* ---------- persistence: drag positions + view survive Streamlit reruns --- */
let saved = null;
try { saved = JSON.parse(localStorage.getItem(storeKey) || 'null'); } catch (e) { saved = null; }
if (saved && saved.pos) {
  D.nodes.forEach(n => { const p = saved.pos[n.id]; if (p) { n.x = p.x; n.y = p.y; } });
}
function save() {
  try {
    const pos = {};
    D.nodes.forEach(n => { pos[n.id] = { x: Math.round(n.x), y: Math.round(n.y) }; });
    localStorage.setItem(storeKey, JSON.stringify({ pos: pos, tx: view.tx, ty: view.ty, k: view.k }));
  } catch (e) { /* private mode: positions just don't persist */ }
}

/* ---------- painting ---------- */
function pill(n) {
  const s = n.status;
  if (s === 'ok') return '<span class="n-pill ok">✅ ' + esc(fmtMs(n.ms)) + '</span>';
  if (s === 'error') return '<span class="n-pill error">❌ failed</span>';
  if (s === 'unavailable') return '<span class="n-pill unavailable">⚠️ skipped</span>';
  if (s === 'running') return '<span class="n-pill running">● running</span>';
  if (s === 'pending') return '<span class="n-pill">queued</span>';
  return '<span class="n-pill">ready</span>';
}
function subLine(n) {
  if (n.kind === 'tool') return '<div class="n-sub">' + esc(n.tool || 'tool') + '</div>';
  if (n.kind === 'llm') return '<div class="n-sub model">🧠 Nemotron · prompt</div>';
  if (n.kind === 'output') return '<div class="n-sub">returns final result</div>';
  if (n.kind === 'input') return '<div class="n-sub">run input</div>';
  return '<div class="n-sub">' + esc(n.reason || 'capability we do not have') + '</div>';
}
function descLine(n) {
  const text = n.description || (n.kind === 'llm' && n.detail.prompt
      ? n.detail.prompt.split('\n')[0]
      : '');
  if (!text) return '<div class="n-desc empty">no description</div>';
  return '<div class="n-desc">' + esc(text) + '</div>';
}
function nodeHTML(n, i) {
  return '<div class="node status-' + esc(n.status) + '" data-id="' + esc(n.id) + '"' +
    ' style="left:' + n.x + 'px;top:' + n.y + 'px;--accent:' + n.accent +
    ';animation-delay:' + (i * 45) + 'ms">' +
    '<div class="port in"></div><div class="port out"></div>' +
    '<div class="n-head"><span class="n-icon">' + n.icon + '</span>' +
      '<span class="n-kind">' + n.word + '</span>' + pill(n) + '</div>' +
    '<div class="n-title" title="' + esc(n.label) + '">' + esc(n.label) + '</div>' +
    subLine(n) + descLine(n) +
  '</div>';
}
function edgePath(a, b) {
  const x1 = a.x + NW, y1 = a.y + NH / 2, x2 = b.x, y2 = b.y + NH / 2;
  const dx = Math.max(42, Math.abs(x2 - x1) * 0.5);
  return 'M' + x1 + ',' + y1 + ' C' + (x1 + dx) + ',' + y1 + ' ' +
         (x2 - dx) + ',' + y2 + ' ' + x2 + ',' + y2;
}
function drawEdges() {
  let out = '';
  D.edges.forEach(e => {
    const a = byId[e.from], b = byId[e.to];
    if (!a || !b) return;
    const marker = e.state === 'done' ? 'ah-done' : (e.state === 'active' ? 'ah-active' : 'ah');
    out += '<path class="edge ' + e.state + '" d="' + edgePath(a, b) +
           '" marker-end="url(#' + marker + ')"></path>';
    if (e.label) {
      const mx = (a.x + NW + b.x) / 2, my = (a.y + NH / 2 + b.y + NH / 2) / 2 - 7;
      out += '<text class="elabel" x="' + mx + '" y="' + my +
             '" text-anchor="middle">' + esc(e.label) + '</text>';
    }
  });
  edgesG.innerHTML = out;
}
function paint() {
  nodesEl.innerHTML = D.nodes.map(nodeHTML).join('');
  drawEdges();
  const counter = document.getElementById('counter');
  if (D.running) {
    counter.textContent = D.done_count + ' / ' + D.total + ' steps';
    counter.style.display = 'block';
  } else {
    counter.style.display = 'none';
  }
}

/* ---------- view transform ---------- */
function apply() {
  world.style.transform = 'translate(' + view.tx + 'px,' + view.ty + 'px) scale(' + view.k + ')';
}
function bbox() {
  if (!D.nodes.length) return { x: 0, y: 0, w: 400, h: 300 };
  let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
  D.nodes.forEach(n => {
    x0 = Math.min(x0, n.x); y0 = Math.min(y0, n.y);
    x1 = Math.max(x1, n.x + NW); y1 = Math.max(y1, n.y + NH);
  });
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}
function fit(minK) {
  const b = bbox(), cw = canvas.clientWidth, ch = canvas.clientHeight;
  const lo = (minK === undefined) ? 0.55 : minK;   // readable by default
  const k = clamp(Math.min((cw - 70) / b.w, (ch - 70) / b.h), lo, 1.3);
  view.k = k;
  const sw = b.w * k, sh = b.h * k;
  // Centre when it fits; anchor to the entry side when it does not, so the
  // start of the flow is always on screen.
  view.tx = sw <= cw - 70 ? (cw - sw) / 2 - b.x * k : 35 - b.x * k;
  view.ty = (ch - sh) / 2 - b.y * k;
  apply(); save();
}
function zoomAt(factor, cx, cy) {
  const nk = clamp(view.k * factor, 0.3, 2.4);
  view.tx = cx - (cx - view.tx) * (nk / view.k);
  view.ty = cy - (cy - view.ty) * (nk / view.k);
  view.k = nk;
  apply(); save();
}

/* ---------- interaction ---------- */
let drag = null, pan = null, moved = 0;
function toWorld(ev) {
  const r = canvas.getBoundingClientRect();
  return { x: (ev.clientX - r.left - view.tx) / view.k,
           y: (ev.clientY - r.top - view.ty) / view.k };
}

canvas.addEventListener('mousedown', ev => {
  const el = ev.target.closest ? ev.target.closest('.node') : null;
  moved = 0;
  if (el) {
    const n = byId[el.dataset.id];
    const w = toWorld(ev);
    drag = { el: el, n: n, dx: w.x - n.x, dy: w.y - n.y };
    el.classList.add('dragging');
  } else {
    pan = { x: ev.clientX, y: ev.clientY, tx: view.tx, ty: view.ty };
    canvas.classList.add('grabbing');
  }
  ev.preventDefault();
});
window.addEventListener('mousemove', ev => {
  if (drag) {
    const w = toWorld(ev);
    moved += Math.abs(ev.movementX || 1) + Math.abs(ev.movementY || 1);
    drag.n.x = Math.round(w.x - drag.dx);
    drag.n.y = Math.round(w.y - drag.dy);
    drag.el.style.left = drag.n.x + 'px';
    drag.el.style.top = drag.n.y + 'px';
    drawEdges();
  } else if (pan) {
    view.tx = pan.tx + (ev.clientX - pan.x);
    view.ty = pan.ty + (ev.clientY - pan.y);
    apply();
  }
});
window.addEventListener('mouseup', () => {
  if (drag) { drag.el.classList.remove('dragging'); drag = null; save(); }
  if (pan) { pan = null; canvas.classList.remove('grabbing'); save(); }
});

canvas.addEventListener('wheel', ev => {
  ev.preventDefault();
  const r = canvas.getBoundingClientRect();
  zoomAt(Math.exp(-ev.deltaY * 0.0016), ev.clientX - r.left, ev.clientY - r.top);
}, { passive: false });

function detailHTML(n) {
  const d = n.detail || {};
  let h = '';
  const st = { ok: '<span class="t-ok">✅ completed ' + esc(fmtMs(n.ms)) + '</span>',
               error: '<span class="t-bad">❌ ' + esc(n.error || 'failed') + '</span>',
               running: '<span style="color:#b45309">● running…</span>',
               unavailable: '<span style="color:#b45309">⚠️ skipped — ' +
                            esc(n.reason || 'not available') + '</span>',
               pending: '<span class="muted">queued</span>',
               ready: '<span class="muted">ready</span>' }[n.status] || '';
  h += '<div class="k">STATUS</div><div>' + st + '</div>';
  if (n.description) h += '<div class="k">WHAT IT DOES</div><div>' + esc(n.description) + '</div>';
  if (n.kind === 'tool') {
    h += '<div class="k">TOOL</div><div><span class="chip">' + esc(n.tool) + '</span></div>';
    const args = Object.assign({}, d.args || {});
    const am = d.arg_map || {};
    Object.keys(am).forEach(k => { args[k] = am[k]; });
    const keys = Object.keys(args);
    if (keys.length) {
      h += '<div class="k">ARGUMENTS</div><div>' +
        keys.map(k => '<span class="chip">' + esc(k) + ' = ' + esc(args[k]) + '</span>').join('') +
        '</div>';
    }
  } else if (n.kind === 'llm') {
    h += '<div class="k">PROMPT TEMPLATE</div><pre>' + esc(d.prompt || '') + '</pre>';
  } else if (n.kind === 'output') {
    h += '<div class="k">RESULT OF</div><div><span class="chip">' +
         esc(d.from || 'last node') + '</span></div>';
  } else if (n.kind === 'input') {
    h += '<div class="k">SUPPLIES</div><div><span class="chip">' +
         esc(d.from || n.id) + '</span></div>';
  }
  if (n.status === 'unavailable' && n.reason) {
    h += '<div class="k">WHY IT SKIPS</div><div class="err">' + esc(n.reason) + '</div>';
  }
  if (n.preview) {
    h += '<div class="k">LAST OUTPUT</div><pre>' + esc(n.preview) + '</pre>';
  } else if (n.status === 'ready' && !D.running) {
    h += '<div class="muted">Run the workflow to see this step’s output here.</div>';
  }
  return h;
}
function showDetail(n) {
  D.nodes.forEach(x => { const el = nodesEl.querySelector('[data-id="' + x.id + '"]');
                         if (el) el.classList.remove('selected'); });
  const el = nodesEl.querySelector('[data-id="' + n.id + '"]');
  if (el) el.classList.add('selected');
  document.getElementById('d-title').innerHTML =
    '<span style="color:' + n.accent + '">' + n.icon + '</span> ' + esc(n.label);
  document.getElementById('d-body').innerHTML = detailHTML(n);
  detail.classList.add('show');
}
document.getElementById('d-close').addEventListener('click', () => {
  detail.classList.remove('show');
  nodesEl.querySelectorAll('.node.selected').forEach(el => el.classList.remove('selected'));
});

/* hover tooltip */
nodesEl.addEventListener('mouseover', ev => {
  const el = ev.target.closest('.node'); if (!el) return;
  const n = byId[el.dataset.id]; if (!n) return;
  const head = '<b>' + esc(n.label) + '</b> <span class="t-meta">' + n.word + '</span>';
  const body = n.description ? esc(n.description) : '<i class="t-meta">no description</i>';
  let meta = '';
  if (n.status === 'ok') meta = '<div class="t-meta t-ok">✅ ' + esc(fmtMs(n.ms)) +
                                (n.preview ? ' · ' + esc(n.preview.slice(0, 90)) : '') + '</div>';
  else if (n.status === 'error') meta = '<div class="t-meta t-bad">❌ ' +
                                        esc(n.error || 'failed') + '</div>';
  else if (n.status === 'unavailable') meta = '<div class="t-meta">⚠️ ' +
                                              esc(n.reason || 'skipped') + '</div>';
  else if (n.status === 'running') meta = '<div class="t-meta">● running…</div>';
  tip.innerHTML = head + '<div>' + body + '</div>' + meta;
  const r = el.getBoundingClientRect(), c = canvas.getBoundingClientRect();
  let x = r.right - c.left + 12, y = r.top - c.top - 6;
  tip.style.left = '0px'; tip.style.top = '0px'; tip.classList.add('show');
  const tw = tip.offsetWidth, th = tip.offsetHeight;
  if (x + tw > c.width - 8) x = Math.max(8, r.left - c.left - tw - 12);
  if (y + th > c.height - 8) y = c.height - th - 8;
  tip.style.left = x + 'px'; tip.style.top = Math.max(8, y) + 'px';
});
nodesEl.addEventListener('mouseout', ev => {
  if (!ev.relatedTarget || !ev.relatedTarget.closest || !ev.relatedTarget.closest('.node')) {
    tip.classList.remove('show');
  }
});
nodesEl.addEventListener('click', ev => {
  const el = ev.target.closest('.node'); if (!el || moved > 6) return;
  const n = byId[el.dataset.id]; if (n) showDetail(n);
});

/* controls */
document.getElementById('zin').onclick = () => zoomAt(1.22, canvas.clientWidth / 2, canvas.clientHeight / 2);
document.getElementById('zout').onclick = () => zoomAt(1 / 1.22, canvas.clientWidth / 2, canvas.clientHeight / 2);
document.getElementById('zfit').onclick = () => fit(0.3);
document.getElementById('zreset').onclick = () => {
  try { localStorage.removeItem(storeKey); } catch (e) {}
  location.reload();
};

/* Adopt the host Streamlit theme (same-origin parent) so the canvas matches
   the app in light or dark mode. Silent fall-back to the light defaults. */
function adoptTheme() {
  try {
    const p = window.parent;
    if (!p || p === window || !p.document) return;
    const d = p.document;
    const host = d.getElementById('stApp') || d.body;
    const rgba = s => {
      const m = /rgba?\(([^)]+)\)/.exec(s || '');
      if (!m) return null;
      const p = m[1].split(/[,\s/]+/).filter(Boolean).map(parseFloat);
      if (p.length < 3) return null;
      return ((p.length > 3 ? p[3] : 1) < 0.1) ? null : [p[0], p[1], p[2]];
    };
    const bg = rgba(p.getComputedStyle(host).backgroundColor) ||
               rgba(p.getComputedStyle(d.body).backgroundColor);
    const fg = rgba(p.getComputedStyle(d.body).color);
    if (!bg || !fg) return;
    const lum = c => {
      const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92
        : Math.pow((v + 0.055) / 1.055, 2.4); };
      return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]);
    };
    const mix = (a, b, t) => a.map((v, i) => Math.round(v + (b[i] - v) * t));
    const hex = c => '#' + c.map(v => Math.max(0, Math.min(255, Math.round(v)))
      .toString(16).padStart(2, '0')).join('');
    const dark = lum(bg) < 0.4;
    const W = [255, 255, 255], B = [0, 0, 0];
    const set = (k, v) => document.documentElement.style.setProperty(k, v);
    if (dark) {
      set('--bg', hex(mix(bg, W, 0.035)));
      set('--card', hex(mix(bg, W, 0.085)));
      set('--panel', hex(mix(bg, W, 0.085)));
      set('--ok', '#4ade80'); set('--warn', '#fbbf24'); set('--bad', '#f87171');
    } else {
      set('--bg', hex(mix(bg, B, 0.045)));
      set('--card', hex(bg));
      set('--panel', hex(mix(bg, W, 0.6)));
      set('--ok', '#15803d'); set('--warn', '#b45309'); set('--bad', '#b91c1c');
    }
    set('--ink', hex(fg));
    set('--muted', hex(mix(fg, dark ? mix(bg, W, 0.085) : mix(bg, B, 0.045), 0.52)));
    set('--line', hex(mix(fg, dark ? mix(bg, W, 0.035) : mix(bg, B, 0.045), 0.8)));
    set('--dot', hex(mix(fg, dark ? mix(bg, W, 0.035) : mix(bg, B, 0.045), 0.87)));
  } catch (e) { /* keep the light defaults */ }
}

/* boot */
adoptTheme();
paint();
if (saved && typeof saved.k === 'number') {
  view.tx = saved.tx; view.ty = saved.ty; view.k = saved.k; apply();
} else {
  fit();
}
</script>
</body>
</html>
"""
