"""Automated local task tools (notes/files)."""

import os
import time
from pathlib import Path

from .registry import log_tool_start, log_tool_end

WORKSPACE = Path(__file__).resolve().parents[1]
DATA_DIR = WORKSPACE / "data"
DB_DIR = WORKSPACE / "vectordb"


def save_note_to_knowledge(filename: str, content: str) -> str:
    """Save a text note into the local RAG data folder (data/).

    Use this when the user asks to save/store a note for later or add it to the knowledge base.
    After saving, the user can run `ingest.py` to embed it into the vector DB.

    Args:
        filename: File name to save (e.g. "my-note.txt" or "meeting.md"). Only the name is used.
        content: The text content to save.

    Returns:
        Confirmation with the saved path.
    """
    args = {"filename": filename, "content_len": len(content)}
    event = log_tool_start("save_note_to_knowledge", args)
    event["_start_perf"] = time.perf_counter()
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        safe_name = Path(filename).name
        if not safe_name:
            safe_name = "note.txt"
        if not any(safe_name.lower().endswith(ext) for ext in (".txt", ".md")):
            safe_name += ".txt"
        path = DATA_DIR / safe_name
        path.write_text(content, encoding="utf-8")
        result = f"Saved note to {path}. Run `python ingest.py` to add it to the vector knowledge base."
    except Exception as exc:  # noqa: BLE001
        result = f"Failed to save note: {exc}"
    log_tool_end(event, result)
    return result


def list_knowledge_files() -> str:
    """List files in the local knowledge data folder and vector DB status.

    Use this when the user asks what documents are in the knowledge base / data folder
    or whether the vector DB exists.

    Returns:
        A listing of data files and vectordb status.
    """
    args = {}
    event = log_tool_start("list_knowledge_files", args)
    event["_start_perf"] = time.perf_counter()
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        files = sorted(DATA_DIR.glob("*"))
        file_lines = []
        for p in files:
            if p.is_file():
                file_lines.append(f"- {p.name} ({p.stat().st_size} bytes)")
        db_exists = DB_DIR.exists() and any(DB_DIR.iterdir())
        result = (
            f"Data folder: {DATA_DIR}\n"
            f"Files ({len(file_lines)}):\n" + ("\n".join(file_lines) if file_lines else "- (none)") +
            f"\n\nVector DB folder: {DB_DIR}\n"
            f"Vector DB present: {'yes' if db_exists else 'no'}\n"
            f"Tip: run `python ingest.py` after adding/changing data files."
        )
    except Exception as exc:  # noqa: BLE001
        result = f"Failed to list knowledge files: {exc}"
    log_tool_end(event, result)
    return result
