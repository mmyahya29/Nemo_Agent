"""Workflow & automation schema: validation, availability, Mermaid rendering.

A *workflow* is a small directed graph the agent (or the user) designs as JSON:

    {
      "id": "wf_ab12cd34ef",
      "name": "Essay researcher",
      "description": "Research a topic, then write an essay about it.",
      "inputs": ["topic"],
      "entry": "search",
      "nodes": [
        {"id": "search", "kind": "tool", "tool": "google_search",
         "label": "Search the web", "arg_map": {"query": "$topic"}},
        {"id": "write",  "kind": "llm",
         "label": "Write the essay",
         "prompt": "Write a 300-word essay on {topic} using this research:\\n{search}"},
        {"id": "result", "kind": "output", "label": "Essay", "from": "write"}
      ],
      "edges": [{"from": "search", "to": "write"}, {"from": "write", "to": "result"}],
      "automation": {"enabled": false, "kind": "interval", "every_minutes": 60}
    }

Node kinds
----------
``input``   Declares an argument the run must supply (optional; ``inputs`` also works)
``tool``    Calls one of the agent's tools. ``arg_map`` maps tool arg -> ``$state_key``
``llm``     Runs a prompt template through the NVIDIA model
``output``  Marks which node's value is the workflow's result
``note``    A placeholder for a capability we do not have yet -- always "unavailable"

State keys are the declared ``inputs`` plus every node id, so a template can
reference ``{topic}`` (an input) or ``{search}`` (another node's output).
"""

from __future__ import annotations

import re
import time
import uuid
from typing import Any

NODE_KINDS = ("input", "tool", "llm", "output", "note")
EDGE_OPS = ("eq", "ne", "contains", "not_contains", "gt", "lt", "exists", "truthy", "falsy")
AUTOMATION_KINDS = ("interval", "daily")

# Keys the runner owns; a node may not shadow them.
RESERVED_KEYS = ("__trace__", "__last__", "__skipped__")

_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_SAFE_ID = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_HEX_COLOR = re.compile(r"^#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def valid_color(value: Any) -> bool:
    """A node colour: a hex triplet/quad, or a canvas palette name."""
    if not isinstance(value, str):
        return False
    v = value.strip().lower()
    return bool(_HEX_COLOR.match(v)) or v in ("input", "tool", "llm", "output", "note")


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def new_id(prefix: str = "wf") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def get_entry(spec: dict) -> str:
    """Entry node id -- explicit, else the first node."""
    entry = spec.get("entry")
    nodes = spec.get("nodes") or []
    if entry and any(n.get("id") == entry for n in nodes):
        return entry
    return nodes[0].get("id") if nodes else ""


def placeholders(text: str) -> set[str]:
    """Every ``{name}`` token in a template."""
    return set(_PLACEHOLDER.findall(text or ""))


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_spec(spec: Any) -> list[str]:
    """Return a list of problems. Empty list == valid."""
    errs: list[str] = []
    if not isinstance(spec, dict):
        return ["spec must be a JSON object"]

    name = spec.get("name")
    if not isinstance(name, str) or not name.strip():
        errs.append("'name' is required and must be a non-empty string")

    nodes = spec.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        errs.append("'nodes' must be a non-empty array")
        return errs

    ids: list[str] = []
    for i, node in enumerate(nodes):
        where = f"nodes[{i}]"
        if not isinstance(node, dict):
            errs.append(f"{where} must be an object")
            continue
        nid = node.get("id")
        if not isinstance(nid, str) or not _SAFE_ID.match(nid):
            errs.append(f"{where}.id must be a simple identifier (letters/digits/_)")
            continue
        if nid in ids:
            errs.append(f"{where}.id '{nid}' is duplicated")
        if nid in RESERVED_KEYS:
            errs.append(f"{where}.id '{nid}' is reserved")
        ids.append(nid)

        kind = node.get("kind")
        if kind not in NODE_KINDS:
            errs.append(f"{where}.kind must be one of {', '.join(NODE_KINDS)}")
            continue

        if kind == "tool" and not str(node.get("tool") or "").strip():
            errs.append(f"{where} ({nid}) is a tool node but has no 'tool' name")
        if kind == "llm" and not str(node.get("prompt") or "").strip():
            errs.append(f"{where} ({nid}) is an llm node but has no 'prompt'")

        for key in ("args", "arg_map"):
            val = node.get(key)
            if val is not None and not isinstance(val, dict):
                errs.append(f"{where}.{key} must be an object")

        # Self-explaining metadata the canvas renders on the card.
        if node.get("description") is not None and not isinstance(node.get("description"), str):
            errs.append(f"{where}.description must be a string")
        if node.get("color") is not None and not valid_color(node.get("color")):
            errs.append(
                f"{where}.color must be a hex colour like '#0ea5e9' or a palette "
                "name (input/tool/llm/output/note)"
            )

    inputs = spec.get("inputs") or []
    if not isinstance(inputs, list) or not all(isinstance(x, str) for x in inputs):
        errs.append("'inputs' must be an array of strings")
        inputs = []
    for inp in inputs:
        if not _SAFE_ID.match(inp):
            errs.append(f"input '{inp}' must be a simple identifier")
        if inp in ids:
            errs.append(f"input '{inp}' collides with a node id")

    known = set(inputs) | set(ids)

    # Edges
    edges = spec.get("edges")
    if edges is None:
        edges = [{"from": ids[i], "to": ids[i + 1]} for i in range(len(ids) - 1)]
        spec["edges"] = edges
    if not isinstance(edges, list):
        errs.append("'edges' must be an array")
        edges = []
    for i, edge in enumerate(edges):
        where = f"edges[{i}]"
        if not isinstance(edge, dict):
            errs.append(f"{where} must be an object")
            continue
        for end in ("from", "to"):
            if edge.get(end) not in ids:
                errs.append(f"{where}.{end} '{edge.get(end)}' is not a node id")
        when = edge.get("when")
        if when is not None:
            errs.extend(_validate_condition(when, known, where))

    # Reachability from the entry node
    entry = get_entry(spec)
    if entry and ids:
        adj: dict[str, list[str]] = {}
        for e in edges:
            if isinstance(e, dict) and e.get("from") in ids and e.get("to") in ids:
                adj.setdefault(e["from"], []).append(e["to"])
        seen, stack = {entry}, [entry]
        while stack:
            for nxt in adj.get(stack.pop(), []):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        unreachable = [i for i in ids if i not in seen]
        if unreachable:
            errs.append(
                "unreachable node(s) from entry '" + entry + "': " + ", ".join(unreachable)
            )

    # Templates may only reference known state keys
    for node in nodes:
        if not isinstance(node, dict):
            continue
        for field in ("prompt",):
            for ph in placeholders(str(node.get(field) or "")):
                if ph not in known:
                    errs.append(
                        f"node '{node.get('id')}' references {{{ph}}} but no such "
                        "input or node exists"
                    )
        arg_map = node.get("arg_map") or {}
        if isinstance(arg_map, dict):
            for arg, ref in arg_map.items():
                if isinstance(ref, str) and ref.startswith("$"):
                    key = ref[1:]
                    if key not in known:
                        errs.append(
                            f"node '{node.get('id')}' arg_map.{arg} references "
                            "'${key}' but no such input or node exists"
                        )

    auto = spec.get("automation")
    if auto is not None:
        errs.extend(_validate_automation(auto))

    return errs


def _validate_condition(when: Any, known: set[str], where: str) -> list[str]:
    errs: list[str] = []
    if not isinstance(when, dict):
        return [f"{where}.when must be an object"]
    field = when.get("field")
    if not isinstance(field, str) or field.lstrip("$") not in known:
        errs.append(f"{where}.when.field '{field}' is not a known state key")
    op = when.get("op", "truthy")
    if op not in EDGE_OPS:
        errs.append(f"{where}.when.op must be one of {', '.join(EDGE_OPS)}")
    if op in ("eq", "ne", "contains", "not_contains", "gt", "lt") and "value" not in when:
        errs.append(f"{where}.when.op '{op}' requires a 'value'")
    return errs


def _validate_automation(auto: Any) -> list[str]:
    if not isinstance(auto, dict):
        return ["'automation' must be an object"]
    errs: list[str] = []
    kind = auto.get("kind", "interval")
    if kind not in AUTOMATION_KINDS:
        errs.append(f"automation.kind must be one of {', '.join(AUTOMATION_KINDS)}")
    if kind == "interval":
        mins = auto.get("every_minutes")
        if not isinstance(mins, int) or mins < 1:
            errs.append("automation.every_minutes must be an integer >= 1")
    if kind == "daily":
        at = str(auto.get("at") or "")
        if not re.match(r"^\d{1,2}:\d{2}$", at):
            errs.append("automation.at must look like '09:30'")
    return errs


# ---------------------------------------------------------------------------
# Availability -- does this machine actually have the tool a node needs?
# ---------------------------------------------------------------------------

def known_tool_names() -> set[str]:
    """Every tool name the agent could call right now (lazy: avoids import cycles)."""
    import agent  # noqa: PLC0415  (agent imports tools, so import here)

    return set(agent.known_tool_names())


def annotate_availability(spec: dict, known: set[str] | None = None) -> dict:
    """Copy of *spec* with ``available`` / ``unavailable_reason`` on every node.

    Nodes that do not depend on a missing capability stay available, so a
    workflow can still be designed, saved and partially run even when one
    tool is absent.
    """
    known = known if known is not None else _safe_known_names()
    out = dict(spec)
    out["nodes"] = [dict(n) for n in spec.get("nodes", [])]

    missing: list[str] = []
    for node in out["nodes"]:
        kind = node.get("kind")
        if kind == "tool":
            tool = str(node.get("tool") or "")
            if tool in known:
                node["available"] = True
                node["unavailable_reason"] = None
            else:
                node["available"] = False
                node["unavailable_reason"] = f"tool '{tool}' is not available"
                missing.append(tool)
        elif kind == "note":
            node["available"] = False
            node["unavailable_reason"] = str(
                node.get("unavailable_reason") or "placeholder for a capability we do not have"
            )
            missing.append(str(node.get("tool") or node.get("label") or node.get("id")))
        else:
            node["available"] = True
            node["unavailable_reason"] = None

    out["missing"] = sorted(set(missing))
    out["complete"] = not out["missing"]
    return out


def _safe_known_names() -> set[str]:
    try:
        return known_tool_names()
    except Exception:  # noqa: BLE001 -- never let availability checking crash a save
        return set()


# ---------------------------------------------------------------------------
# Execution helpers
# ---------------------------------------------------------------------------

def resolve_template(text: str, state: dict) -> str:
    """Substitute ``{key}`` from *state*; unknown keys are left untouched."""

    def sub(m: re.Match) -> str:
        key = m.group(1)
        if key in state and state[key] is not None:
            return str(state[key])
        return m.group(0)

    return _PLACEHOLDER.sub(sub, text or "")


def resolve_args(node: dict, state: dict) -> dict:
    """Static ``args`` plus ``arg_map`` entries pointing at ``$state_key``."""
    args: dict[str, Any] = dict(node.get("args") or {})
    for arg, ref in (node.get("arg_map") or {}).items():
        if isinstance(ref, str) and ref.startswith("$"):
            key = ref[1:]
            if key in state:
                args[arg] = state[key]
        else:
            args[arg] = ref
    return args


def eval_condition(when: dict, state: dict) -> bool:
    """Evaluate one edge ``when`` against the current state."""
    field = str(when.get("field", "")).lstrip("$")
    op = when.get("op", "truthy")
    val = state.get(field)
    target = when.get("value")

    try:
        if op == "exists":
            return val is not None and val != ""
        if op == "truthy":
            return bool(val)
        if op == "falsy":
            return not val
        if op == "eq":
            return str(val) == str(target)
        if op == "ne":
            return str(val) != str(target)
        if op == "contains":
            return str(target) in str(val or "")
        if op == "not_contains":
            return str(target) not in str(val or "")
        if op == "gt":
            return float(val) > float(target)
        if op == "lt":
            return float(val) < float(target)
    except (TypeError, ValueError):
        return False
    return False


def clip(text: str, limit: int) -> str:
    text = str(text)
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


# ---------------------------------------------------------------------------
# Mermaid rendering
# ---------------------------------------------------------------------------

def _esc(text: str) -> str:
    # Escape markup characters: workflow labels can come from the LLM, and the
    # diagram is embedded in a same-origin iframe. & first so existing entities
    # are not double-processed, then < > so they can never open a tag. <br/> is
    # inserted afterwards on purpose -- mermaid decodes it back to a line break.
    s = str(text)
    s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return s.replace('"', "'").replace("\n", "<br/>")


def _mid(value) -> str:
    """A mermaid-safe node id. Ids are validated on save; this is belt & braces
    because the diagram is rendered in a same-origin iframe."""
    return re.sub(r"[^A-Za-z0-9_]", "", str(value or "")) or "node"


def to_mermaid(spec: dict) -> str:
    """Render the workflow as a Mermaid ``flowchart LR`` diagram."""
    nodes = spec.get("nodes") or []
    if not nodes:
        return "flowchart LR\n    empty[\"no nodes\"]"

    annotated = annotate_availability(spec)
    id_map = {str(n.get("id")): _mid(n.get("id")) for n in annotated["nodes"]}
    entry = id_map.get(str(get_entry(spec)), "")

    lines = ["flowchart LR"]
    for n in annotated["nodes"]:
        nid = id_map[str(n.get("id"))]
        label = _esc(n.get("label") or n.get("id") or nid)
        kind = n.get("kind")
        if not n.get("available", True):
            body = f"{label}<br/>⚠️ unavailable"
            shape = f'{nid}["{body}"]'
        elif kind == "tool":
            shape = f'{nid}["{label}<br/>🔧 {_esc(n.get("tool") or "")}"]'
        elif kind == "llm":
            shape = f'{nid}("🧠 {label}")'
        elif kind == "output":
            shape = f'{nid}(["✅ {label}"])'
        elif kind == "input":
            shape = f'{nid}(["📥 {label}"])'
        else:
            shape = f'{nid}["{label}"]'
        lines.append(f"    {shape}")

    lines.append(f"    start((\"start\")) --> {entry}" if entry else "")

    for e in spec.get("edges") or []:
        src = id_map.get(str(e.get("from")))
        dst = id_map.get(str(e.get("to")))
        if not src or not dst:
            continue
        when = e.get("when")
        if when:
            op = when.get("op", "truthy")
            txt = _esc(f'{when.get("field")} {op} {when.get("value", "")}'.strip())
            lines.append(f"    {src} -->|{txt}| {dst}")
        else:
            lines.append(f"    {src} --> {dst}")

    lines.append("    classDef bad fill:#fff5f5,stroke:#c53030,color:#9b2c2c")
    bad = [_mid(n.get("id")) for n in annotated["nodes"] if not n.get("available", True)]
    if bad:
        lines.append(f"    class {','.join(bad)} bad")
    return "\n".join(line for line in lines if line)
