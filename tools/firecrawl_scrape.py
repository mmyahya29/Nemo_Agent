"""Web scrape tool — Firecrawl Local, one tool per file."""

import time

from ._firecrawl import clip, run_firecrawl
from .registry import log_tool_end, log_tool_start


def firecrawl_scrape(url: str, full_page: bool = False, render_js: bool = False) -> str:
    """Scrape a single web page and return it as clean Markdown.

    Prefer this over fetch_webpage for pages that need JavaScript, block simple
    HTTP clients, or are cluttered with menus and ads — it uses a real browser
    engine and returns only the main content.

    Args:
        url: The full URL to scrape (http/https).
        full_page: Keep navigation, headers and footers too. Leave False to get
            just the article/main content.
        render_js: Force the browser engine even when the page looks static.
            Set this when the first scrape came back nearly empty or obviously
            incomplete.

    Returns:
        The page content as Markdown, or an error message.
    """
    args = {"url": url, "full_page": full_page, "render_js": render_js}
    event = log_tool_start("firecrawl_scrape", args)
    event["_start_perf"] = time.perf_counter()

    # --browser is a global CLI flag, so it precedes the subcommand.
    cmd = ["scrape", url, "--markdown"]
    if render_js:
        cmd = ["--browser", "always", *cmd]
    if full_page:
        cmd.append("--full-page")

    code, out, err = run_firecrawl(cmd, timeout=90)
    if code == 0 and out.strip():
        result = clip(f"URL: {url}\n\n{out}", 4000)
    elif code == 0:
        result = (
            f"Scraped {url} but got no content. The page may be empty, "
            "blocked, or need JavaScript that did not render."
        )
    else:
        result = f"Scrape failed for {url}: {(err or out).strip() or f'exit code {code}'}"

    log_tool_end(event, result)
    return result
