"""Sää OpenWeatherMapista (ilmainen API-avain riittää). Välimuisti 10 min."""
from __future__ import annotations

import logging
import time
from collections import defaultdict
from datetime import date, datetime, timezone

import httpx

from app.config import settings
from app.services.pricing import LOCAL_TZ

logger = logging.getLogger(__name__)

API = "https://api.openweathermap.org"
CACHE_SECONDS = 600

_cache: dict = {"at": 0.0, "data": None}
_location: dict = {}


async def _coordinates(client: httpx.AsyncClient) -> tuple[float, float]:
    if settings.weather_lat is not None and settings.weather_lon is not None:
        return settings.weather_lat, settings.weather_lon
    if not _location:
        if not settings.weather_city:
            raise ValueError("Aseta WEATHER_CITY tai WEATHER_LAT/WEATHER_LON")
        response = await client.get(f"{API}/geo/1.0/direct",
                                    params={"q": settings.weather_city, "limit": 1,
                                            "appid": settings.weather_api_key})
        response.raise_for_status()
        hits = response.json()
        if not hits:
            raise ValueError(f"Paikkakuntaa '{settings.weather_city}' ei löytynyt")
        _location.update(lat=hits[0]["lat"], lon=hits[0]["lon"])
    return _location["lat"], _location["lon"]


def summarize_forecast(items: list[dict]) -> list[dict]:
    """3 h ennustepisteet -> päiväkohtainen min/max ja keskipäivän kuvake."""
    days: dict[date, list[dict]] = defaultdict(list)
    for item in items:
        local = datetime.fromtimestamp(item["dt"], timezone.utc).astimezone(LOCAL_TZ)
        days[local.date()].append({**item, "_hour": local.hour})
    result = []
    for day in sorted(days):
        points = days[day]
        midday = min(points, key=lambda p: abs(p["_hour"] - 13))
        temps = [p["main"]["temp"] for p in points]
        result.append({
            "date": day.isoformat(),
            "min": round(min(temps), 1),
            "max": round(max(temps), 1),
            "mean": round(sum(temps) / len(temps), 1),
            "icon": midday["weather"][0]["icon"],
            "description": midday["weather"][0]["description"],
        })
    return result


async def get_weather() -> dict:
    if _cache["data"] and time.monotonic() - _cache["at"] < CACHE_SECONDS:
        return _cache["data"]
    if not settings.weather_api_key:
        raise ValueError("WEATHER_API_KEY puuttuu")
    async with httpx.AsyncClient(timeout=15) as client:
        lat, lon = await _coordinates(client)
        params = {"lat": lat, "lon": lon, "appid": settings.weather_api_key, "units": "metric", "lang": "fi"}
        now = (await client.get(f"{API}/data/2.5/weather", params=params)).raise_for_status().json()
        forecast = (await client.get(f"{API}/data/2.5/forecast", params=params)).raise_for_status().json()
    data = {
        "city": now.get("name") or settings.weather_city,
        "temperature": now["main"]["temp"],
        "feels_like": now["main"].get("feels_like"),
        "humidity": now["main"].get("humidity"),
        "wind_speed": now.get("wind", {}).get("speed"),
        "description": now["weather"][0]["description"],
        "icon": now["weather"][0]["icon"],
        "sunrise": now.get("sys", {}).get("sunrise"),
        "sunset": now.get("sys", {}).get("sunset"),
        "days": summarize_forecast(forecast.get("list", [])),
        "hourly": [{"time": p["dt"], "temp": p["main"]["temp"]} for p in forecast.get("list", [])],
    }
    _cache.update(at=time.monotonic(), data=data)
    return data


async def daily_mean_temps() -> dict[date, float]:
    """Lämmitysohjausta varten: paikallisen päivän keskilämpötila-ennuste."""
    try:
        data = await get_weather()
    except Exception as exc:
        logger.warning("Sääennuste ei saatavilla lämmitykselle: %s", exc)
        return {}
    return {date.fromisoformat(d["date"]): d["mean"] for d in data["days"]}
