"""JSON persistence for workflows and automations.

Each workflow lives in its own file under ``./workflow_defs/`` so the folder is
browsable, diffable and easy to back up. Run history is capped so files never
grow without bound.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

from .spec import new_id, now_iso, validate_spec

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STORE_DIR = PROJECT_ROOT / "workflow_defs"

_lock = threading.Lock()
MAX_RUNS = 10


def _ensure_dir() -> None:
    STORE_DIR.mkdir(parents=True, exist_ok=True)


def _path(wf_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]", "", str(wf_id))
    if not safe:
        raise ValueError("invalid workflow id")
    return STORE_DIR / f"{safe}.json"


def _read(path: Path) -> dict | None:
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _write(path: Path, data: dict) -> None:
    _ensure_dir()
    tmp = path.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    tmp.replace(path)  # atomic-ish: never leave a half-written workflow


def list_workflows() -> list[dict]:
    """Every stored workflow, newest first, with availability annotated."""
    _ensure_dir()
    out: list[dict] = []
    with _lock:
        for path in sorted(STORE_DIR.glob("*.json")):
            data = _read(path)
            if data:
                out.append(data)
    out.sort(key=lambda w: str(w.get("updated_at") or ""), reverse=True)
    return out


def get_workflow(wf_id: str) -> dict | None:
    with _lock:
        return _read(_path(wf_id))


def find_by_name(name: str) -> dict | None:
    want = (name or "").strip().lower()
    if not want:
        return None
    for wf in list_workflows():
        if str(wf.get("name", "")).strip().lower() == want:
            return wf
    return None


def save_workflow(spec: dict) -> dict:
    """Validate and persist. Raises ``ValueError`` with the problem list."""
    errs = validate_spec(spec)
    if errs:
        raise ValueError("; ".join(errs))

    spec = dict(spec)
    spec.setdefault("id", new_id())
    spec["inputs"] = list(spec.get("inputs") or [])
    spec.setdefault("automation", {"enabled": False, "kind": "interval", "every_minutes": 60})
    spec.setdefault("runs", [])

    existing = get_workflow(spec["id"])
    spec["created_at"] = (existing or {}).get("created_at") or now_iso()
    spec["updated_at"] = now_iso()
    spec["version"] = int((existing or {}).get("version") or 0) + 1

    with _lock:
        _write(_path(spec["id"]), spec)
    return spec


def delete_workflow(wf_id: str) -> bool:
    path = _path(wf_id)
    with _lock:
        if path.exists():
            path.unlink()
            return True
    return False


def record_run(wf_id: str, run: dict) -> dict | None:
    """Append a run record, trimming to ``MAX_RUNS``."""
    with _lock:
        wf = _read(_path(wf_id))
        if wf is None:
            return None
        runs = list(wf.get("runs") or [])
        runs.append(run)
        wf["runs"] = runs[-MAX_RUNS:]
        wf["last_run"] = run
        _write(_path(wf_id), wf)
    return wf


def set_automation(
    wf_id: str,
    enabled: bool,
    kind: str = "interval",
    every_minutes: int = 60,
    at: str = "09:00",
    default_inputs: dict | None = None,
) -> dict | None:
    """Enable/disable a schedule, and optionally store the input values a
    scheduled run should use (the UI's "default inputs")."""
    with _lock:
        wf = _read(_path(wf_id))
        if wf is None:
            return None
        wf["automation"] = {
            "enabled": bool(enabled),
            "kind": kind,
            "every_minutes": int(every_minutes),
            "at": at,
            "updated_at": now_iso(),
        }
        if default_inputs is not None:
            wf["default_inputs"] = {str(k): str(v) for k, v in default_inputs.items()}
        wf["updated_at"] = now_iso()
        _write(_path(wf_id), wf)
    return wf
