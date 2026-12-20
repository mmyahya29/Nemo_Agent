"""Background scheduler for workflow automations.

A single daemon thread runs ``schedule`` jobs; each job executes one workflow in
its own thread and records the result back into the workflow's JSON file, so the
UI can show "last ran 12:30, ok" without any shared mutable state.

The thread is a process-wide singleton -- Streamlit reruns its script constantly,
so starting it must be idempotent.
"""

from __future__ import annotations

import threading
import time
import traceback
from typing import Any

import schedule

from .spec import now_iso
from .store import list_workflows, record_run
from .sync import run_in_fresh_loop

_lock = threading.Lock()
_thread: threading.Thread | None = None
_started = False

# How often the scheduler thread wakes up to look for due jobs.
TICK_SECONDS = 20


def _execute(wf: dict) -> None:
    """Run one workflow off the scheduler thread and persist the result."""
    from .runner import run_workflow_async  # noqa: PLC0415

    inputs = dict(wf.get("default_inputs") or {})
    started = time.perf_counter()
    try:
        run = run_in_fresh_loop(run_workflow_async(wf, inputs))
    except Exception as exc:  # noqa: BLE001
        run = {
            "ok": False,
            "error": f"{exc}",
            "trace": [],
            "outputs": {},
            "text": "",
            "ms": int((time.perf_counter() - started) * 1000),
            "finished_at": now_iso(),
            "source": "automation",
            "traceback": traceback.format_exc(limit=3),
        }
    run["source"] = "automation"
    run["triggered_at"] = now_iso()
    try:
        record_run(str(wf.get("id")), run)
    except Exception:  # noqa: BLE001 -- never let persistence kill the scheduler
        pass


def _job_for(wf: dict):
    auto = wf.get("automation") or {}
    kind = auto.get("kind", "interval")

    def fire():
        # Re-read so edits take effect without a restart.
        from .store import get_workflow  # noqa: PLC0415

        fresh = get_workflow(str(wf.get("id")))
        if fresh and (fresh.get("automation") or {}).get("enabled"):
            threading.Thread(target=_execute, args=(fresh,), daemon=True).start()

    if kind == "daily":
        at = str(auto.get("at") or "09:00")
        return schedule.every().day.at(at).do(fire)
    mins = int(auto.get("every_minutes") or 60)
    return schedule.every(mins).minutes.do(fire)


def sync_jobs() -> int:
    """Rebuild the job list from stored workflows. Returns jobs scheduled."""
    schedule.clear()
    count = 0
    for wf in list_workflows():
        auto = wf.get("automation") or {}
        if auto.get("enabled"):
            try:
                _job_for(wf)
                count += 1
            except Exception:  # noqa: BLE001 -- a bad schedule must not break the rest
                traceback.print_exc()
    return count


def _loop() -> None:
    while True:
        try:
            schedule.run_pending()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(TICK_SECONDS)


def start() -> bool:
    """Start the scheduler thread once per process."""
    global _thread, _started
    with _lock:
        if _started and _thread is not None and _thread.is_alive():
            return True
        sync_jobs()
        _thread = threading.Thread(target=_loop, name="workflow-scheduler", daemon=True)
        _thread.start()
        _started = True
        return True


def status() -> dict[str, Any]:
    jobs = [str(j) for j in schedule.get_jobs()]
    return {
        "running": bool(_thread is not None and _thread.is_alive()),
        "jobs": len(jobs),
        "next_run": min((str(j.next_run) for j in schedule.get_jobs()), default=None),
    }
