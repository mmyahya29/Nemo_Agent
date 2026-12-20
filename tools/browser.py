"""Open a URL in the user's default browser (automated desktop task)."""

import time
import webbrowser

from .registry import log_tool_start, log_tool_end


def open_url_in_browser(url: str) -> str:
    """Open a URL in the user's default web browser.

    Use this when the user asks to open a website/page in their browser.
    This triggers the local default browser.

    Args:
        url: The full URL to open (http/https).

    Returns:
        Confirmation message.
    """
    args = {"url": url}
    event = log_tool_start("open_url_in_browser", args)
    event["_start_perf"] = time.perf_counter()
    try:
        if not (url.startswith("http://") or url.startswith("https://")):
            result = "Failed: URL must start with http:// or https://"
        else:
            ok = webbrowser.open(url)
            result = f"Opened in default browser: {url}" if ok else f"Browser open request sent: {url}"
    except Exception as exc:  # noqa: BLE001
        result = f"Failed to open browser: {exc}"
    log_tool_end(event, result)
    return result
