"""Web map tool — Firecrawl Local, one tool per file."""

import time

from ._firecrawl import clip, parse_json, probe_reachable, run_firecrawl
from .registry import log_tool_end, log_tool_start


def firecrawl_map(url: str, search: str = "") -> str:
    """List the URLs of a website from its sitemaps and start page.

    Use this first when you need to discover what pages exist on a site, or to
    pick a specific page before calling firecrawl_scrape. Cheap and fast — it
    only collects links, it does not download page content.

    Args:
        url: The site root or any page on it (http/https).
        search: Optional text that a URL must contain to be included
            (e.g. "pricing" or "/docs/").

    Returns:
        The matching URLs, one per line, or an error message.
    """
    args = {"url": url, "search": search}
    event = log_tool_start("firecrawl_map", args)
    event["_start_perf"] = time.perf_counter()

    cmd = ["map", url]
    if search:
        cmd += ["--search", search]

    code, out, err = run_firecrawl(cmd, timeout=120)
    payload = parse_json(out) if code == 0 else None

    if not isinstance(payload, dict) or not payload.get("success"):
        detail = (err or out).strip() or f"exit code {code}"
        result = f"Map failed for {url}: {detail}"
    else:
        links = payload.get("links") or []
        if not links:
            # `map` exits 0 with an empty list when the host does not resolve,
            # so confirm reachability before claiming the site has no pages.
            unreachable = probe_reachable(url)
            if unreachable:
                result = f"Map failed for {url}: {unreachable}"
            else:
                result = f"No URLs found at {url}" + (
                    f" matching '{search}'." if search else "."
                )
        else:
            listing = "\n".join(str(link) for link in links)
            result = clip(f"{len(links)} URL(s) on {url}:\n\n{listing}", 3000)

    log_tool_end(event, result)
    return result
