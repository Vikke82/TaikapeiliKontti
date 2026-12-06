"""Kalenteri iCal/ICS-osoitteista.

Google Kalenteri: Asetukset -> kalenteri -> "Salainen osoite iCal-muodossa".
Toimii myös Outlookin ja iCloudin julkaistuilla kalentereilla. Ei API-avaimia.
Toistuvat tapahtumat lasketaan recurring_ical_events-kirjastolla. Välimuisti 10 min.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import date, datetime, timedelta

import httpx
import icalendar
import recurring_ical_events

from app.config import settings
from app.services.pricing import LOCAL_TZ

logger = logging.getLogger(__name__)

CACHE_SECONDS = 600
_cache: dict = {"at": 0.0, "data": None}


def _local(value) -> tuple[datetime, bool]:
    """Palauta (paikallinen aika, koko päivän tapahtuma?)."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=LOCAL_TZ)
        return value.astimezone(LOCAL_TZ), False
    return datetime(value.year, value.month, value.day, tzinfo=LOCAL_TZ), True


def parse_events(ics_text: str, start: datetime, end: datetime) -> list[dict]:
    cal = icalendar.Calendar.from_ical(ics_text)
    events = []
    for event in recurring_ical_events.of(cal).between(start, end):
        begin, all_day = _local(event.decoded("DTSTART"))
        finish = event.get("DTEND")
        finish = _local(event.decoded("DTEND"))[0] if finish is not None else begin
        events.append({
            "title": str(event.get("SUMMARY", "(ei otsikkoa)")),
            "location": str(event.get("LOCATION", "")) or None,
            "start": begin.isoformat(),
            "end": finish.isoformat(),
            "all_day": all_day,
        })
    return events


async def _fetch(client: httpx.AsyncClient, url: str) -> str:
    url = url.replace("webcal://", "https://", 1)
    response = await client.get(url, follow_redirects=True)
    response.raise_for_status()
    return response.text


async def get_events() -> list[dict]:
    if _cache["data"] is not None and time.monotonic() - _cache["at"] < CACHE_SECONDS:
        return _cache["data"]
    if not settings.calendar_urls:
        raise ValueError("CALENDAR_ICS_URLS puuttuu")
    today = datetime.combine(date.today(), datetime.min.time(), LOCAL_TZ)
    start, end = today, today + timedelta(days=settings.calendar_days)
    async with httpx.AsyncClient(timeout=20) as client:
        texts = await asyncio.gather(*(_fetch(client, u) for u in settings.calendar_urls),
                                     return_exceptions=True)
    events: list[dict] = []
    for url, text in zip(settings.calendar_urls, texts):
        if isinstance(text, Exception):
            logger.warning("Kalenterin haku epäonnistui (%s...): %s", url[:40], text)
            continue
        try:
            events.extend(await asyncio.to_thread(parse_events, text, start, end))
        except Exception as exc:
            logger.warning("Kalenterin jäsennys epäonnistui: %s", exc)
    now = datetime.now(LOCAL_TZ)
    events = sorted((e for e in events if e["all_day"] or datetime.fromisoformat(e["end"]) >= now),
                    key=lambda e: datetime.fromisoformat(e["start"]))
    data = events[: settings.calendar_max_events]
    _cache.update(at=time.monotonic(), data=data)
    return data
