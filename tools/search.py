"""Web search tool — one tool per file.

DuckDuckGo HTML is bot-blocked (returns 202). Bing RSS often returns irrelevant
results. Google News RSS works reliably for current info (prices, weather, news).
"""

import re
import time
import requests
from .registry import log_tool_start, log_tool_end


def _clean(text: str) -> str:
    import html
    text = html.unescape(text)  # decode &lt; &gt; &amp; etc.
    text = re.sub(r"<[^>]+>", "", text)  # strip HTML tags
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _parse_rss(xml_text: str, limit: int = 6) -> list[str]:
    """Parse RSS items with regex (robust against malformed XML entities)."""
    items = re.findall(r"<item>(.*?)</item>", xml_text, re.DOTALL)
    results = []
    for item in items[:limit]:
        title_m = re.search(r"<title>(.*?)</title>", item, re.DOTALL)
        link_m = re.search(r"<link>(.*?)</link>", item, re.DOTALL)
        desc_m = re.search(r"<description>(.*?)</description>", item, re.DOTALL)
        if title_m:
            title = _clean(title_m.group(1))
            link = _clean(link_m.group(1)) if link_m else ""
            desc = _clean(desc_m.group(1)) if desc_m else ""
            results.append(f"- {title}\n  {desc}\n  {link}")
    return results


def google_search(query: str) -> str:
    """Search the web for fresh or current information the LLM does not already know.

    Use this tool for questions about today's weather, recent news, current events,
    stock prices, sports scores, petrol/diesel prices, or anything that changes over time.
    Do NOT use this for general knowledge the model already knows.

    Args:
        query: The search query to look up (be specific, e.g. "petrol price in Delhi today").

    Returns:
        A summary of the top search results.
    """
    args = {"query": query}
    event = log_tool_start("google_search", args)
    event["_start_perf"] = time.perf_counter()
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    results = []

    try:
        # Google News RSS — reliable for current/prices/news info
        r = requests.get(
            "https://news.google.com/rss/search",
            params={"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"},
            headers=headers,
            timeout=15,
        )
        r.encoding = "utf-8"
        if r.ok:
            results = _parse_rss(r.text)

        # Fallback: Bing RSS
        if not results:
            r2 = requests.get(
                "https://www.bing.com/search",
                params={"q": query, "format": "rss"},
                headers=headers,
                timeout=15,
            )
            r2.encoding = "utf-8"
            if r2.ok:
                results = _parse_rss(r2.text)

        result = "Search results:\n" + "\n".join(results) if results else "No search results found."
    except Exception as exc:  # noqa: BLE001
        result = f"Search failed: {exc}"

    log_tool_end(event, result)
    return result
