"""Pörssisähkön hinnat: haetaan tunnin välein tietokantaan, luetaan aina tietokannasta."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

import httpx

from app import db
from app.config import settings
from app.services.pricing import LOCAL_TZ, aware, breakdown

logger = logging.getLogger(__name__)

QUARTER = timedelta(minutes=15)


def parse_api_prices(payload: dict) -> list[tuple[str, str, float]]:
    rows = []
    for item in payload.get("prices", []):
        start = aware(item["startDate"]).astimezone(timezone.utc)
        # Rajapinta antaa loppuajan muodossa ...:59.999Z; tallennetaan tasavartti.
        end = start + QUARTER if "endDate" not in item else (
            aware(item["endDate"]) + timedelta(milliseconds=1)).replace(microsecond=0)
        rows.append((db.utc_iso(start), db.utc_iso(end), float(item["price"])))
    return rows


async def fetch_and_store() -> int:
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(settings.prices_url)
        response.raise_for_status()
        rows = parse_api_prices(response.json())
    count = await asyncio.to_thread(db.upsert_prices, rows)
    logger.info("Sähkön hinnat päivitetty (%s varttia)", count)
    return count


def local_day_start(day_offset: int = 0) -> datetime:
    # ZoneInfo-aritmetiikka on seinäkelloaikaa: kesäaikasiirtymä hoituu oikein.
    today = datetime.now(LOCAL_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return today + timedelta(days=day_offset)


async def price_list(days_back: int = 1, days_forward: int = 2) -> list[dict]:
    """Hinnat paikallisesta päivästä -days_back eteenpäin, kokonaishinta laskettuna."""
    start = local_day_start(-days_back)
    end = local_day_start(days_forward)
    rows = await asyncio.to_thread(db.prices_between, start, end)
    result = []
    for start_utc, end_utc, spot in rows:
        start_dt = aware(start_utc)
        result.append({
            "start": start_dt,
            "end": aware(end_utc),
            "local": start_dt.astimezone(LOCAL_TZ),
            **breakdown(spot, start_dt),
        })
    return result


def current(prices: list[dict], at: datetime | None = None) -> dict | None:
    at = at or datetime.now(timezone.utc)
    return next((p for p in prices if p["start"] <= at < p["end"]), None)


async def run_updater() -> None:
    while True:
        try:
            await fetch_and_store()
            await asyncio.to_thread(db.prune, datetime.now(timezone.utc) - timedelta(days=60))
            await asyncio.sleep(3600)
        except Exception as exc:
            logger.warning("Hintojen haku epäonnistui: %s", exc)
            await asyncio.sleep(300)
