"""Current time tool — one tool per file."""

from datetime import datetime
from zoneinfo import ZoneInfo
import time

from .registry import log_tool_start, log_tool_end


def get_current_time(timezone: str = "UTC") -> str:
    """Get the current date and time.

    Use this tool whenever the user asks what time/date it is now, or asks for the
    current time in a specific place.

    Args:
        timezone: IANA timezone name, e.g. "UTC", "Asia/Karachi", "America/New_York",
                  "Europe/London". Defaults to "UTC".

    Returns:
        The current date and time in the requested timezone.
    """
    args = {"timezone": timezone}
    event = log_tool_start("get_current_time", args)
    event["_start_perf"] = time.perf_counter()
    try:
        try:
            tz = ZoneInfo(timezone)
        except Exception:
            tz = ZoneInfo("UTC")
            args["timezone"] = "UTC"
            event["args"] = args
        now = datetime.now(tz)
        result = now.strftime("%Y-%m-%d %H:%M:%S %Z (%A)")
    except Exception as exc:  # noqa: BLE001
        result = f"Time lookup failed: {exc}"
    log_tool_end(event, result)
    return result
