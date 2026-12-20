"""Shared helpers for the workflow tools -- not a tool itself.

The workflow engine lives in ``flowkit/``; these wrappers give the agent
friendly, JSON-in/JSON-out entry points and route every call through
``tools/registry`` so the live activity panel shows workflow work like any other
tool call.

(The package is deliberately NOT called ``workflows``: llama-index ships its own
top-level ``workflows`` package and a same-named local folder shadows it, which
breaks ``import agent`` entirely.)
"""

from __future__ import annotations

import json
from typing import Any

from .registry import log_tool_end, log_tool_start


def _engine():
    """Import the engine lazily -- it imports ``agent`` internally."""
    import flowkit  # noqa: PLC0415

    return flowkit


def loads(text: Any, what: str) -> Any:
    """Parse a JSON string the model handed us; tolerate it passing a dict."""
    if text is None or text == "":
        return {}
    if isinstance(text, (dict, list)):
        return text
    try:
        return json.loads(str(text))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{what} is not valid JSON: {exc}") from exc


def start(name: str, args: dict) -> dict:
    return log_tool_start(name, args)


def finish(event: dict, result: str) -> str:
    log_tool_end(event, result)
    return result


def error(event: dict, message: str) -> str:
    """Record a failed call so the activity panel shows it as ❌."""
    return finish(event, f"❌ {message}")


def summarise(spec: dict, engine=None) -> str:
    """Short human/LLM-readable summary of a workflow, incl. availability gaps."""
    engine = engine or _engine()
    annotated = engine.annotate_availability(spec)
    nodes = annotated.get("nodes") or []
    lines = [
        f"id: {annotated.get('id')}",
        f"name: {annotated.get('name')}",
        f"description: {annotated.get('description') or '(none)'}",
        f"inputs: {', '.join(annotated.get('inputs') or []) or '(none)'}",
        f"nodes ({len(nodes)}):",
    ]
    for n in nodes:
        mark = "✅" if n.get("available", True) else "⚠️"
        detail = n.get("tool") or n.get("label") or n.get("kind")
        note = "" if n.get("available", True) else f"  <- {n.get('unavailable_reason')}"
        lines.append(f"  {mark} {n.get('id')} [{n.get('kind')}] {detail}{note}")

    missing = annotated.get("missing") or []
    if missing:
        lines.append(
            "UNAVAILABLE (workflow can still be designed and run; these nodes skip): "
            + ", ".join(missing)
        )
    else:
        lines.append("All nodes available.")
    return "\n".join(lines)


def format_run(run: dict, limit: int = 3000) -> str:
    """Turn a run record into something the model/user can read."""
    lines = []
    if run.get("ok"):
        lines.append(f"✅ Workflow finished in {run.get('ms', 0)} ms")
    else:
        lines.append(f"❌ Workflow finished with errors in {run.get('ms', 0)} ms")
        if run.get("error"):
            lines.append(f"error: {run['error']}")

    for t in run.get("trace") or []:
        icon = {"ok": "•", "error": "✗", "unavailable": "⚠"}.get(t.get("status"), "•")
        ms = f" ({t['ms']} ms)" if t.get("ms") else ""
        lines.append(f"  {icon} {t.get('node')} [{t.get('kind')}]{ms}")
        preview = str(t.get("preview") or "").replace("\n", " ")[:160]
        if preview:
            lines.append(f"      {preview}")

    if run.get("skipped"):
        lines.append("skipped (unavailable): " + ", ".join(run["skipped"]))

    text = str(run.get("text") or "")
    if text:
        lines.append("\nRESULT:\n" + text)

    out = "\n".join(lines)
    if len(out) > limit:
        out = out[: limit - 1] + "…"
    return out
