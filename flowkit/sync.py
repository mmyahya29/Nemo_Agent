"""Run a coroutine from a synchronous context (Streamlit thread, scheduler thread).

``nest_asyncio`` is applied globally by ``agent.py`` so the async workflow can be
driven from Streamlit's sync script thread. This helper picks the loop for us:

* reuse the thread's current loop when it exists and is idle (the common case
  inside Streamlit, where ``agent`` already installed one),
* otherwise create and install a fresh one (scheduler/background threads).
"""

from __future__ import annotations

import asyncio
from typing import Any, Coroutine


def get_or_create_loop() -> asyncio.AbstractEventLoop:
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = None
    if loop is None or loop.is_closed():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop


def run_in_fresh_loop(coro: Coroutine[Any, Any, Any]) -> Any:
    loop = get_or_create_loop()
    if loop.is_running():
        # Should not happen (we are called from sync code); fall back to a
        # dedicated loop rather than deadlocking the caller.
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(coro)
        finally:
            loop.close()
    return loop.run_until_complete(coro)
