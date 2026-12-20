"""Current weather tool — one tool per file.

Uses Open-Meteo (free, no API key) for real-time weather data.
"""

import time
import requests
from .registry import log_tool_start, log_tool_end


# WMO weather code -> human readable condition
WMO_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


def get_current_weather(city: str) -> str:
    """Get the current real-time weather for a city.

    Use this tool for any question about current weather, temperature, or conditions
    in a specific city. This returns actual live data, not search snippets.

    Args:
        city: The city name, e.g. "London", "Delhi", "Islamabad". Include country if
              ambiguous, e.g. "London, UK".

    Returns:
        Current weather conditions with temperature, humidity, wind and more.
    """
    args = {"city": city}
    event = log_tool_start("get_current_weather", args)
    event["_start_perf"] = time.perf_counter()
    try:
        # 1. Geocode the city to coordinates
        geo = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": city, "count": 1},
            timeout=10,
        )
        geo.raise_for_status()
        results = geo.json().get("results", [])
        if not results:
            result = f"Could not find city: {city}"
        else:
            place = results[0]
            lat, lon = place["latitude"], place["longitude"]
            name = place.get("name", city)
            country = place.get("country", "")

            # 2. Fetch current weather
            weather = requests.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": (
                        "temperature_2m,relative_humidity_2m,apparent_temperature,"
                        "is_day,precipitation,weather_code,wind_speed_10m"
                    ),
                    "timezone": "auto",
                },
                timeout=10,
            )
            weather.raise_for_status()
            w = weather.json()
            cur = w.get("current", {})
            code = cur.get("weather_code", -1)
            condition = WMO_CODES.get(code, f"Unknown (code {code})")

            result = (
                f"Current weather in {name}, {country}:\n"
                f"  Time: {cur.get('time', 'unknown')} ({w.get('timezone', '')})\n"
                f"  Condition: {condition}\n"
                f"  Temperature: {cur.get('temperature_2m', '?')}°C\n"
                f"  Feels like: {cur.get('apparent_temperature', '?')}°C\n"
                f"  Humidity: {cur.get('relative_humidity_2m', '?')}%\n"
                f"  Wind: {cur.get('wind_speed_10m', '?')} km/h\n"
                f"  Precipitation: {cur.get('precipitation', '?')} mm\n"
                f"  Day/Night: {'Day' if cur.get('is_day') else 'Night'}"
            )
    except Exception as exc:  # noqa: BLE001
        result = f"Weather lookup failed: {exc}"

    log_tool_end(event, result)
    return result
