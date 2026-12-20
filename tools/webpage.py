"""Fetch a webpage tool — browser-style page read."""

import time
import requests
from bs4 import BeautifulSoup

from .registry import log_tool_start, log_tool_end


def fetch_webpage(url: str) -> str:
    """Fetch a web page and return its readable text content.

    Use this when the user gives a URL or asks you to read/open/browse a specific page.
    This performs an HTTP fetch and extracts visible text (no JavaScript execution).

    Args:
        url: The full URL to fetch (http/https).

    Returns:
        Page title and cleaned text content (truncated if long).
    """
    args = {"url": url}
    event = log_tool_start("fetch_webpage", args)
    event["_start_perf"] = time.perf_counter()
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        resp = requests.get(url, headers=headers, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "noscript", "svg"]):
            tag.decompose()
        title = (soup.title.get_text(strip=True) if soup.title else "").strip()
        text = " ".join(soup.get_text(" ").split())
        if len(text) > 4000:
            text = text[:4000] + "\n...[truncated]"
        result = f"Title: {title}\nURL: {url}\n\n{text}" if text else f"Title: {title}\nURL: {url}\n\n(No readable text found)"
    except Exception as exc:  # noqa: BLE001
        result = f"Webpage fetch failed: {exc}"
    log_tool_end(event, result)
    return result
