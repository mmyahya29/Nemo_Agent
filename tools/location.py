"""Current location tool — one tool per file.

Uses ip-api.com (free, no API key) which works reliably.
"""

import time
import requests
from .registry import log_tool_start, log_tool_end


def get_current_location() -> str:
    """Get the current location based on the user's IP address.

    Use this tool when the user asks where they are, their city/country, timezone,
    or when you need their location to answer something (e.g. local weather or time).
    Returns city, region, country, timezone, coordinates and IP address.
    """
    args = {}
    event = log_tool_start("get_current_location", args)
    event["_start_perf"] = time.perf_counter()
    try:
        resp = requests.get(
            "http://ip-api.com/json/",
            params={"fields": "status,message,country,countryCode,regionName,city,zip,lat,lon,timezone,query"},
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()

        if data.get("status") != "success":
            result = f"Location lookup failed: {data.get('message', 'unknown error')}"
        else:
            result = (
                f"City: {data.get('city', 'unknown')}\n"
                f"Region: {data.get('regionName', 'unknown')}\n"
                f"Country: {data.get('country', 'unknown')} ({data.get('countryCode', '')})\n"
                f"Timezone: {data.get('timezone', 'unknown')}\n"
                f"Coordinates: {data.get('lat')}, {data.get('lon')}\n"
                f"IP: {data.get('query', 'unknown')}"
            )
    except Exception as exc:  # noqa: BLE001
        result = f"Location lookup failed: {exc}"

    log_tool_end(event, result)
    return result
