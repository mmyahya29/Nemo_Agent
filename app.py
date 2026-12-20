import streamlit as st

import agent as agent_module
from agent import (
    run_agent_stream_sync,
    MODEL_NAME,
    reset_memory,
    memory,
    load_mcp_agent_tools,
    get_mcp_status,
)

st.set_page_config(page_title="Nemotron Agent", page_icon="🤖", layout="centered")


# ---------------------------------------------------------------------------
# Live activity styling — a small greyed panel that shows what the agent is
# doing right now (thinking / calling a tool / waiting on the network).
# Shared with the Workflows page via ui_common.py so both look identical.
# ---------------------------------------------------------------------------
from ui_common import activity_css as _activity_css, activity_html as _activity_html

st.markdown(_activity_css(), unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------
if "messages" not in st.session_state:
    st.session_state.messages = []

# ---------------------------------------------------------------------------
# Sidebar — controls
# ---------------------------------------------------------------------------
with st.sidebar:
    st.title("🤖 Nemotron Agent")
    st.caption(MODEL_NAME)

    # Sidebar nav. A radio rather than st.tabs: only one page's code should run
    # per rerun, and st.chat_input has to live on the active page.
    st.radio(
        "Page",
        ["💬 Chat", "🔄 Workflows"],
        label_visibility="collapsed",
        key="page",
    )

    st.divider()

    if st.button("🗑 Clear chat", use_container_width=True):
        st.session_state.messages = []
        st.rerun()

    if st.button("🧠 Reset memory", use_container_width=True, help="Start a fresh conversation"):
        reset_memory()
        st.session_state.messages = []
        st.rerun()

    st.divider()

    # MCP status
    mcp_status = get_mcp_status()
    if not mcp_status["available"]:
        st.caption("🔌 MCP: `mcp` package not installed")
    elif mcp_status["loaded"] and not mcp_status["error"]:
        st.caption(f"🔌 MCP: {mcp_status['tool_count']} Google tools connected")
        if st.button("Reconnect MCP", use_container_width=True):
            agent_module._mcp_loaded = False
            agent_module._mcp_tools = []
            agent_module._mcp_error = None
            agent_module.workflow = None
            load_mcp_agent_tools()
            st.rerun()
    else:
        if st.button("🔌 Connect Google MCP", use_container_width=True):
            with st.spinner("Starting MCP server..."):
                _, err = load_mcp_agent_tools()
            if err:
                st.error(err)
            else:
                agent_module.workflow = None
                st.rerun()
        if mcp_status["error"]:
            st.caption(f"⚠️ {mcp_status['error']}")

    st.divider()
    memory_slot = st.empty()
    memory_slot.caption(f"🧠 Memory: {len(memory.get() or [])} message(s)")

# ---------------------------------------------------------------------------
# Page switch — everything below this point is the Chat page.
# ---------------------------------------------------------------------------
if st.session_state.get("page") == "🔄 Workflows":
    from flowkit.ui import render_workflows  # deferred: pulls in langgraph

    render_workflows()
    st.stop()

# ---------------------------------------------------------------------------
# Chat history
# ---------------------------------------------------------------------------
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        if message.get("activity"):
            st.markdown(_activity_html(message["activity"], keep=3), unsafe_allow_html=True)
        st.markdown(message["content"])
        if message["role"] == "assistant" and message.get("tool_calls"):
            with st.expander(f"🔧 Tool calls ({len(message['tool_calls'])})"):
                for call in message["tool_calls"]:
                    st.write(
                        f"`{call['tool']}` — {call.get('duration_ms', '?')} ms"
                    )
                    st.code(str(call.get("args", {})), language="python")

# ---------------------------------------------------------------------------
# Chat input
# ---------------------------------------------------------------------------
def _run_turn(prompt: str, activity_slot, answer_slot):
    """Stream one assistant turn, painting activity + answer as events arrive.

    Returns (response_text, tool_calls, activity_trail).
    """
    trail: list[str] = []     # finished, already-reported steps
    live = ""                 # the one line that is happening right now
    thinking = ""             # reasoning accumulated for the current step
    parts: list[str] = []     # streamed answer tokens

    def set_live(text: str) -> None:
        """Start a new status line, pushing the previous one into the trail."""
        nonlocal live
        if text == live:
            return
        if live:
            trail.append(live)
        live = text

    def paint(animate: bool = True) -> None:
        activity_slot.markdown(
            _activity_html(trail, live, animate=animate), unsafe_allow_html=True
        )

    set_live("🧠 thinking")
    paint()

    response, tool_calls = "", []
    try:
        for event in run_agent_stream_sync(prompt):
            kind = event["kind"]

            if kind == "status":
                thinking = ""
                set_live(event["text"])
                paint()

            elif kind == "thinking":
                # Brief: keep only the tail of the current reasoning step.
                # The "…" marks the cut so the line never starts mid-word.
                thinking = (thinking + event["text"])[-400:]
                flat = " ".join(thinking.split())
                shown = flat if len(flat) <= 170 else "…" + flat[-170:]
                live = "🧠 " + shown
                paint()

            elif kind == "delta":
                if not parts:
                    set_live("✍️ writing the answer")
                    paint()
                parts.append(event["text"])
                answer_slot.markdown("".join(parts))

            elif kind == "done":
                response, tool_calls = event["text"], event["tool_calls"]
                answer_slot.markdown(response)

    except Exception as exc:  # noqa: BLE001
        response = f"Error: {exc}"
        answer_slot.markdown(response)

    # Retire the live line so the finished trail keeps it — including when the
    # turn failed, where losing the last status would hide what it was doing.
    if live:
        trail.append(live)
        live = ""
    activity = trail[-5:]
    activity_slot.markdown(_activity_html(activity), unsafe_allow_html=True)
    return response, tool_calls, activity


if prompt := st.chat_input("Ask me anything..."):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        activity_slot = st.empty()
        answer_slot = st.empty()
        response, tool_calls, activity = _run_turn(prompt, activity_slot, answer_slot)

        if tool_calls:
            with st.expander(f"🔧 Tool calls ({len(tool_calls)})"):
                for call in tool_calls:
                    st.write(f"`{call['tool']}` — {call.get('duration_ms', '?')} ms")
                    st.code(str(call.get("args", {})), language="python")

    st.session_state.messages.append(
        {
            "role": "assistant",
            "content": response,
            "tool_calls": tool_calls,
            "activity": activity,
        }
    )
    memory_slot.caption(f"🧠 Memory: {len(memory.get() or [])} message(s)")
