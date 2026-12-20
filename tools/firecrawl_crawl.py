"""Web crawl tool — Firecrawl Local, one tool per file."""

import time

from ._firecrawl import clip, parse_json, run_firecrawl
from .registry import log_tool_end, log_tool_start


def firecrawl_crawl(
    url: str,
    limit: int = 10,
    max_depth: int = 2,
    entire_domain: bool = False,
) -> str:
    """Crawl a website starting from a URL and return the pages as Markdown.

    Follows internal links breadth-first and returns the content of up to
    ``limit`` pages. Use this to gather several pages from one site at once
    (docs, pricing, multiple articles) instead of scraping them one by one.

    Args:
        url: The start URL to crawl from (http/https).
        limit: Maximum number of pages to fetch (keep it under 25).
        max_depth: How many links deep to follow from the start URL.
        entire_domain: Follow links anywhere on the domain, not just under the
            start path. Leave False for a focused crawl.

    Returns:
        Each crawled page as a Markdown section, or an error message.
    """
    limit = max(1, min(int(limit), 50))
    max_depth = max(0, min(int(max_depth), 5))
    args = {
        "url": url,
        "limit": limit,
        "max_depth": max_depth,
        "entire_domain": entire_domain,
    }
    event = log_tool_start("firecrawl_crawl", args)
    event["_start_perf"] = time.perf_counter()

    cmd = ["crawl", url, "--limit", str(limit), "--max-depth", str(max_depth)]
    if entire_domain:
        cmd.append("--entire-domain")

    code, out, err = run_firecrawl(cmd, timeout=300)
    payload = parse_json(out) if code == 0 else None

    if not isinstance(payload, dict) or not payload.get("success"):
        detail = (err or out).strip() or f"exit code {code}"
        result = f"Crawl failed for {url}: {detail}"
    else:
        pages = payload.get("data") or []
        if not pages:
            # The real cause is in errors[] even though the command exits 0.
            errs = payload.get("errors") or []
            if errs:
                first = errs[0]
                detail = first.get("error") or first.get("code") or "unknown error"
                where = first.get("url", url)
                result = (
                    f"Crawl failed for {url}: {detail} ({where})"
                    + (f" [{len(errs)} page(s) failed]" if len(errs) > 1 else "")
                )
            else:
                result = (
                    f"No pages crawled at {url}. The site may block crawlers "
                    "or have no internal links."
                )
        else:
            sections = []
            for page in pages:
                meta = page.get("metadata") or {}
                page_url = meta.get("url", "")
                title = meta.get("title") or page_url
                body = (page.get("markdown") or "").strip()
                sections.append(f"## {title}\nURL: {page_url}\n\n{body or '(no content)'}")
            summary = (
                f"Crawled {len(pages)} page(s) from {url}"
                f" ({payload.get('errors') and str(len(payload['errors'])) + ' error(s)' or 'no errors'})."
            )
            result = clip(summary + "\n\n" + "\n\n---\n\n".join(sections), 6000)

    log_tool_end(event, result)
    return result
