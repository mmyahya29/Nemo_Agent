"""Shared greyed "activity" panel used by the Chat and Workflows pages.

Kept in its own module so ``app.py`` and ``flowkit/ui.py`` render live progress
identically without importing each other (which would be circular).
"""

from __future__ import annotations

import html

import streamlit as st


def activity_css() -> str:
    light_dim, light_live = "#6b7280", "#374151"
    dark_dim, dark_live = "#8b949e", "#c9d1d9"

    base = st.get_option("theme.base")  # "light" | "dark" | None (follow OS)
    if base == "dark":
        dim, live, media = dark_dim, dark_live, ""
    elif base == "light":
        dim, live, media = light_dim, light_live, ""
    else:
        dim, live = light_dim, light_live
        media = (
            "@media (prefers-color-scheme: dark){"
            f".fc-activity{{color:{dark_dim};border-left-color:rgba(139,148,158,.45);}}"
            f".fc-activity .fc-line{{color:{dark_dim};}}"
            f".fc-activity .fc-live{{color:{dark_live};}}"
            f".fc-activity .fc-dot{{background:{dark_live};}}"
            "}"
        )

    return f"""<style>
.fc-activity {{
  font-size: 0.80rem;
  line-height: 1.55;
  color: {dim};
  background: rgba(127, 127, 127, 0.08);
  border-left: 3px solid rgba(127, 127, 127, 0.40);
  border-radius: 6px;
  padding: 7px 11px;
  margin: 0 0 8px 0;
}}
.fc-activity .fc-line {{ color: {dim}; margin: 1px 0; overflow-wrap: anywhere; }}
.fc-activity .fc-line.fc-live {{ color: {live}; }}
.fc-activity .fc-dot {{
  display: inline-block;
  width: 6px; height: 6px;
  border-radius: 50%;
  background: {live};
  margin-right: 7px;
  vertical-align: middle;
  animation: fc-pulse 1.1s ease-in-out infinite;
}}
@keyframes fc-pulse {{ 0%, 100% {{ opacity: 0.25; }} 50% {{ opacity: 1; }} }}
{media}
</style>"""


def activity_html(lines, live: str = "", animate: bool = False, keep: int = 4) -> str:
    """Greyed activity panel markup. `live` is the current, pulsing line."""
    # Collapse whitespace: model reasoning contains newlines, and a blank line
    # would terminate the raw-HTML block and spill a stray <p> into the panel.
    def clean(value) -> str:
        return html.escape(" ".join(str(value).split()))

    rows = [f'<div class="fc-line">{clean(line)}</div>' for line in lines[-keep:]]
    if live:
        dot = '<span class="fc-dot"></span>' if animate else ""
        rows.append(f'<div class="fc-line fc-live">{dot}{clean(live)}</div>')
    if not rows:
        return ""
    return f'<div class="fc-activity">{"".join(rows)}</div>'
