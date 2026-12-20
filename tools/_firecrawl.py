"""Shared helper for the Firecrawl Local tools — not a tool itself.

Firecrawl Local is built from source (see ``build_firecrawl_local.bat``) and
gives us unlimited, key-free web scraping and crawling on this machine. These
helpers locate the binary and run it; each tool lives in its own module.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Where `cargo build --release --target x86_64-pc-windows-gnu` puts the binary.
_BINARY_CANDIDATES = [
    _PROJECT_ROOT
    / "firecrawl" / "apps" / "local" / "target"
    / "x86_64-pc-windows-gnu" / "release" / "firecrawl-local.exe",
    _PROJECT_ROOT / "firecrawl" / "apps" / "local" / "target" / "release" / "firecrawl-local.exe",
]

_MISSING_HINT = (
    "Firecrawl Local binary not found. Build it once with "
    "'build_firecrawl_local.bat' (or set FIRECRAWL_BIN in .env to its path)."
)

_resolved: str | None | bool = False  # False = not looked up yet, None = missing


def find_binary() -> str | None:
    """Return the path to firecrawl-local.exe, or None if it is not built."""
    global _resolved
    if _resolved is not False:
        return _resolved

    env = os.environ.get("FIRECRAWL_BIN")
    if env and Path(env).exists():
        _resolved = env
        return _resolved
    for candidate in _BINARY_CANDIDATES:
        if candidate.exists():
            _resolved = str(candidate)
            return _resolved
    on_path = shutil.which("firecrawl-local")
    _resolved = on_path  # None when absent
    return _resolved


def run_firecrawl(args: list[str], timeout: int = 180) -> tuple[int, str, str]:
    """Run the binary with ``args`` and return (returncode, stdout, stderr)."""
    exe = find_binary()
    if not exe:
        return 127, "", _MISSING_HINT

    try:
        proc = subprocess.run(
            [exe, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return 124, "", f"Firecrawl timed out after {timeout}s: {' '.join(args)}"
    except OSError as exc:  # noqa: BLE001
        return 126, "", f"Could not run Firecrawl: {exc}"

    return proc.returncode, proc.stdout or "", proc.stderr or ""


def parse_json(text: str) -> dict | list | None:
    """Parse the JSON Firecrawl prints on stdout (tolerates extra noise)."""
    text = text.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Fall back to the outermost JSON object/array in the stream.
        for opener, closer in (("{", "}"), ("[", "]")):
            start, end = text.find(opener), text.rfind(closer)
            if start != -1 and end > start:
                try:
                    return json.loads(text[start : end + 1])
                except json.JSONDecodeError:
                    continue
    return None


def probe_reachable(url: str, timeout: float = 8.0) -> str | None:
    """Return an error string when the host cannot be reached, else None.

    Firecrawl's ``map`` exits 0 with an empty link list when the hostname does
    not resolve, so an empty result is ambiguous on its own. We verify
    reachability ourselves before telling the agent a site has no pages.
    """
    try:
        import requests
    except ImportError:  # pragma: no cover - requests is a hard project dep
        return None

    try:
        resp = requests.get(
            url,
            timeout=timeout,
            stream=True,
            headers={"User-Agent": "Mozilla/5.0 (compatible; FirecrawlAgent/1.0)"},
        )
        resp.close()
        return None
    except Exception as exc:  # noqa: BLE001
        return (str(exc).strip() or type(exc).__name__).split("\n")[0]


def clip(text: str, limit: int) -> str:
    """Trim tool output so it fits comfortably in the model's context.

    The marker is counted against ``limit`` rather than appended to it, so the
    returned string is never longer than ``limit`` characters.
    """
    text = text.strip()
    if len(text) <= limit:
        return text
    marker = f"\n\n...[truncated, {len(text)} chars total]"
    if limit <= len(marker):
        return text[:limit]
    return text[: limit - len(marker)] + marker
