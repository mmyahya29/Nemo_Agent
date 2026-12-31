"""The "Workflows" tab: browse, run, schedule and create workflows.

Rendered by ``app.py`` when the sidebar nav is set to Workflows. The agent is
the primary author of workflows (via ``design_workflow``); this page gives the
user the same powers by hand.
"""

from __future__ import annotations

import json

import streamlit as st

from ui_common import activity_html

from . import (
    annotate_availability,
    delete_workflow,
    get_workflow,
    list_workflows,
    record_run,
    run_workflow_sync,
    save_workflow,
    scheduler_sync,
    scheduler_status,
    set_automation,
    start_scheduler,
    validate_spec,
)
from .canvas import build_statuses, canvas_height, canvas_html

_ICONS = {"ok": "✅", "error": "❌", "unavailable": "⚠️"}

_TEMPLATE = {
    "name": "My workflow",
    "description": "What this workflow does.",
    "inputs": ["topic"],
    "nodes": [
        {"id": "research", "kind": "tool", "tool": "google_search",
         "label": "Research",
         "description": "Finds fresh sources on the topic from the live web.",
         "arg_map": {"query": "$topic"}},
        {"id": "summarise", "kind": "llm", "label": "Summarise",
         "description": "Turns the raw results into five readable bullets.",
         "prompt": "Summarise this research in 5 bullets about {topic}:\n{research}"},
        {"id": "result", "kind": "output", "label": "Summary", "from": "summarise",
         "description": "Returns the bullets as the workflow's result."},
    ],
    "edges": [
        {"from": "research", "to": "summarise"},
        {"from": "summarise", "to": "result"},
    ],
}


# ---------------------------------------------------------------------------
# Canvas -- our own node cards (flowkit/canvas.py), not Mermaid
# ---------------------------------------------------------------------------

def _painter(wf: dict):
    """Return ``paint(statuses)`` plus the slot it draws into.

    ``statuses`` is ``None`` for a design view, ``{}`` when a run starts, and a
    growing node-id -> trace-entry map while nodes finish -- so the cards light
    up one by one.
    """
    height = canvas_height(wf)
    slot = st.empty()

    def paint(statuses: dict | None) -> None:
        # st.iframe: our own HTML/JS (no CDN). Positions and zoom live in
        # localStorage, so re-painting during a run keeps the user's view.
        slot.iframe(canvas_html(wf, statuses=statuses), height=height)

    return paint


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------

def _node_table(spec: dict) -> None:
    ann = annotate_availability(spec)
    rows = []
    for n in ann["nodes"]:
        rows.append(
            {
                "id": n.get("id"),
                "kind": n.get("kind"),
                "label": n.get("label") or "",
                "does": n.get("tool") or (n.get("prompt") or "")[:60] or "",
                "why": (n.get("description") or "")[:70],
                "status": "✅ ready" if n.get("available", True)
                else f"⚠️ {n.get('unavailable_reason')}",
            }
        )
    st.table(rows)

    missing = ann.get("missing") or []
    if missing:
        st.warning(
            "Unavailable in this agent (the node is kept in the design and skips "
            "with a message at run time): " + ", ".join(missing)
        )


def _run_section(wf: dict, paint) -> None:
    inputs = wf.get("inputs") or []
    st.markdown("#### ▶ Run")

    with st.form(key=f"run_{wf['id']}"):
        values = {}
        for name in inputs:
            values[name] = st.text_input(
                name, key=f"in_{wf['id']}_{name}",
                placeholder=f"value for {name}",
            )
        can_run = st.form_submit_button("Run workflow", use_container_width=True)

    if not can_run:
        return

    missing = [k for k in inputs if not str(values.get(k, "")).strip()]
    if missing:
        st.error("Missing input(s): " + ", ".join(missing))
        return

    slot = st.empty()
    lines: list[str] = []
    trace: list[dict] = []

    def on_node(node_id: str, update: dict) -> None:
        entries = update.get("__trace__") or []
        if not entries:
            return
        entry = entries[-1]
        trace.append(entry)
        icon = _ICONS.get(str(entry.get("status")), "•")
        ms = entry.get("ms")
        tail = f" ({ms} ms)" if ms else ""
        lines.append(f"{icon} {entry.get('node')} — {entry.get('label') or node_id}{tail}")
        # repaint the canvas: finished cards turn green, the next one pulses
        paint(build_statuses(trace))
        slot.markdown(
            activity_html(lines, live="⏳ running…", animate=True, keep=10),
            unsafe_allow_html=True,
        )

    paint({})  # run started: entry pulses, the rest queue
    slot.markdown(
        activity_html(["⏳ starting…"], live="⏳ running…", animate=True),
        unsafe_allow_html=True,
    )

    try:
        run = run_workflow_sync(wf, values, on_node=on_node)
    except Exception as exc:  # noqa: BLE001
        paint(build_statuses(trace))
        slot.markdown(activity_html(lines + [f"❌ {exc}"]), unsafe_allow_html=True)
        st.error(str(exc))
        return

    run["source"] = "ui"
    record_run(str(wf["id"]), run)

    final_statuses = build_statuses(run.get("trace") or trace)
    paint(final_statuses)

    trail = lines + [
        f"{'✅' if run.get('ok') else '❌'} finished in {run.get('ms', 0)} ms"
    ]
    slot.markdown(activity_html(trail, keep=12), unsafe_allow_html=True)

    if run.get("error"):
        st.error(run["error"])

    trace = run.get("trace") or []
    if trace:
        with st.expander(f"Step-by-step ({len(trace)})"):
            st.table(
                [
                    {
                        "node": t.get("node"),
                        "kind": t.get("kind"),
                        "status": t.get("status"),
                        "ms": t.get("ms"),
                        "preview": str(t.get("preview") or "")[:120],
                    }
                    for t in trace
                ]
            )

    text = str(run.get("text") or "").strip()
    if text:
        st.markdown("##### Result")
        st.markdown(text)
        st.download_button(
            "⬇️ Download result",
            data=text,
            file_name=f"{wf.get('name', 'workflow')}.md",
            mime="text/markdown",
            use_container_width=True,
        )
    elif run.get("ok"):
        st.info("The workflow finished but produced no text output.")


def _automation_section(wf: dict) -> None:
    auto = wf.get("automation") or {}
    st.markdown("#### ⏰ Automation")

    with st.form(key=f"auto_{wf['id']}"):
        enabled = st.checkbox(
            "Run this automatically", value=bool(auto.get("enabled", False))
        )
        kind = st.radio(
            "Repeat",
            ["interval", "daily"],
            index=0 if auto.get("kind", "interval") == "interval" else 1,
            horizontal=True,
            format_func=lambda k: "Every N minutes" if k == "interval" else "Once a day",
        )
        every = st.number_input(
            "Every (minutes)", min_value=1, max_value=10080,
            value=int(auto.get("every_minutes") or 60), disabled=(kind != "interval"),
        )
        at = st.text_input(
            "At (HH:MM)", value=str(auto.get("at") or "09:00"),
            disabled=(kind != "daily"),
        )
        # A scheduled run has no chat message to take inputs from, so it uses
        # these stored values (otherwise it starts with empty inputs).
        defaults = dict(wf.get("default_inputs") or {})
        for name in wf.get("inputs") or []:
            defaults[name] = st.text_input(
                f"Default value for `{name}`",
                value=str(defaults.get(name, "")),
                key=f"def_{wf['id']}_{name}",
                placeholder="used by scheduled runs",
            )
        saved = st.form_submit_button("Save schedule", use_container_width=True)

    if saved:
        try:
            filled = {k: v for k, v in defaults.items() if str(v).strip()}
            save_automation(wf, enabled, kind, int(every), at, filled)
            st.success("Schedule saved.")
            st.rerun()
        except Exception as exc:  # noqa: BLE001
            st.error(str(exc))

    status = scheduler_status()
    stored = wf.get("default_inputs") or {}
    if auto.get("enabled"):
        when = (
            f"daily at {auto.get('at')}"
            if auto.get("kind") == "daily"
            else f"every {auto.get('every_minutes')} min"
        )
        state = "active" if status["running"] else "stopped"
        st.caption(f"🔁 Scheduled — {when}  ·  scheduler {state}")
        if stored:
            pairs = ", ".join(f"{k} = {v}" for k, v in stored.items())
            st.caption(f"📦 Scheduled runs use: {pairs}")
        else:
            st.caption("⚠️ No default inputs stored — scheduled runs start empty.")


def save_automation(
    wf: dict, enabled: bool, kind: str, every: int, at: str, defaults: dict | None = None
) -> None:
    set_automation(
        str(wf["id"]), enabled, kind=kind, every_minutes=every, at=at,
        default_inputs=defaults,
    )
    scheduler_sync()


def _delete_section(wf: dict) -> None:
    flag = f"del_confirm_{wf['id']}"
    if st.session_state.get(flag):
        c1, c2 = st.columns(2)
        if c1.button("Confirm delete", type="primary", use_container_width=True,
                     key=f"del_yes_{wf['id']}"):
            delete_workflow(str(wf["id"]))
            st.session_state.pop(flag, None)
            st.session_state.pop("wf_pick", None)
            st.rerun()
        if c2.button("Cancel", use_container_width=True, key=f"del_no_{wf['id']}"):
            st.session_state.pop(flag, None)
            st.rerun()
    elif st.button("🗑 Delete this workflow", use_container_width=True,
                   key=f"del_ask_{wf['id']}"):
        st.session_state[flag] = True
        st.rerun()


def _new_workflow() -> None:
    with st.expander("➕ New / import a workflow by hand"):
        st.caption(
            "Easiest path: just ask the agent in the Chat tab — "
            "*“build a workflow that takes a topic, researches it online, then "
            "writes an essay”*. This form is for editing the JSON directly."
        )
        text = st.text_area(
            "Workflow JSON",
            value=json.dumps(_TEMPLATE, indent=2),
            height=340,
            key="wf_json",
        )
        if st.button("Save workflow", use_container_width=True, key="wf_save"):
            try:
                spec = json.loads(text)
            except json.JSONDecodeError as exc:
                st.error(f"Invalid JSON: {exc}")
                return
            errs = validate_spec(spec)
            if errs:
                st.error("\n\n".join(f"• {e}" for e in errs))
                return
            try:
                saved = save_workflow(spec)
            except ValueError as exc:
                st.error(str(exc))
                return
            st.success(f"Saved {saved['id']} — {saved['name']}")
            st.rerun()


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------

def render_workflows() -> None:
    st.title("🔄 Workflows & Automations")
    st.caption(
        "Multi-step pipelines built from the agent's own tools. "
        "Ask the agent in the Chat tab to design one, or create it below."
    )

    try:
        start_scheduler()
    except Exception as exc:  # noqa: BLE001
        st.caption(f"⚠️ scheduler: {exc}")

    items = list_workflows()
    if not items:
        st.info(
            "No workflows yet.\n\n"
            "Try this in Chat:\n\n"
            "> Build a workflow that takes a topic, looks it up online to gather "
            "resources, then writes an essay on it.\n\n"
            "The agent will design the graph, mark any tool it does not have as "
            "unavailable, and save it here."
        )
        _new_workflow()
        return

    labels = [f"{w.get('name')}  ·  {w.get('id')}" for w in items]
    picked = st.selectbox("Workflow", labels, key="wf_pick")
    wf = items[labels.index(picked)]
    wf = get_workflow(str(wf.get("id"))) or wf

    # ---- header
    auto = wf.get("automation") or {}
    badge = "⏰ scheduled" if auto.get("enabled") else "⏸ not scheduled"
    st.markdown(f"### {wf.get('name')}  `{wf.get('id')}`")
    st.caption(f"{wf.get('description') or 'No description'}  ·  {badge}")
    if wf.get("last_run"):
        last = wf["last_run"]
        st.caption(
            f"Last run: {'✅' if last.get('ok') else '❌'} {last.get('finished_at')} "
            f"({last.get('ms')} ms, {last.get('source', '?')})"
        )

    # ---- canvas: our own node cards. It opens showing the last run's
    # statuses (green/red pills), or the plain design view if never run.
    paint = _painter(wf)
    last_trace = (wf.get("last_run") or {}).get("trace") or []
    paint(build_statuses(last_trace) if last_trace else None)

    hint_left, hint_right = st.columns([1, 1])
    hint_left.caption(
        f"Inputs: {', '.join(wf.get('inputs') or []) or 'none'}"
    )
    hint_right.caption(
        "drag cards to rearrange · hover for a summary · click for full detail · "
        "⌖ fits the view"
    )
    with st.expander("Nodes (table)"):
        _node_table(wf)

    st.divider()
    _run_section(wf, paint)
    st.divider()
    _automation_section(wf)
    st.divider()
    _delete_section(wf)
    st.divider()
    _new_workflow()
