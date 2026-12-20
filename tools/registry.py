"""Shared registry for logging tool calls so the UI can display them live."""

from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime
from threading import Lock
from typing import Any
import time

_lock = Lock()
_tool_events: list[dict[str, Any]] = []
_tool_call_history: list[dict[str, Any]] = []


def _now_ms() -> str:
    # Local time with milliseconds
    return datetime.now().strftime("%H:%M:%S.%f")[:-3]


def clear_history():
    with _lock:
        _tool_events.clear()
        _tool_call_history.clear()


def log_tool_start(tool_name: str, args: dict) -> dict:
    event = {
        "id": f"{tool_name}-{time.time_ns()}",
        "tool": tool_name,
        "args": args,
        "status": "running",
        "started_at": _now_ms(),
        "ended_at": None,
        "duration_ms": None,
        "result_preview": "",
    }
    with _lock:
        _tool_events.append(event)
    return event


def log_tool_end(event: dict, result: str):
    end = time.perf_counter()
    start_perf = event.get("_start_perf")
    duration_ms = int((end - start_perf) * 1000) if start_perf is not None else None
    preview = str(result)
    if len(preview) > 300:
        preview = preview[:300] + "..."
    with _lock:
        event["status"] = "done"
        event["ended_at"] = _now_ms()
        event["duration_ms"] = duration_ms
        event["result_preview"] = preview
        # keep history for sidebar/expanders
        _tool_call_history.append(
            {
                "tool": event["tool"],
                "args": event["args"],
                "result": str(result),
                "started_at": event["started_at"],
                "ended_at": event["ended_at"],
                "duration_ms": duration_ms,
            }
        )


def log_tool_call(tool_name: str, args: dict, result: str):
    """Backward-compatible helper (immediate log)."""
    event = log_tool_start(tool_name, args)
    event["_start_perf"] = time.perf_counter()
    log_tool_end(event, result)


def get_events():
    with _lock:
        # return shallow copies without internal perf counter
        out = []
        for e in _tool_events:
            c = dict(e)
            c.pop("_start_perf", None)
            out.append(c)
        return out


def get_history():
    with _lock:
        return list(_tool_call_history)
