"""Sähkönkulutus Shelly-mittarilta.

Taustatyö lukee mittaria 10 s välein ja pitää viimeisimmän lukeman muistissa,
joten näkymän kyselyt eivät koskaan odota laitetta. Tietokantaan tallennetaan
lukema kerran minuutissa päivän kustannusarviota varten.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from app import db
from app.services import prices, shelly
from app.services.pricing import integrate_cost

logger = logging.getLogger(__name__)

POLL_SECONDS = 10
STORE_SECONDS = 60

latest: dict = {"watts": None, "phases": [], "updated": None, "error": "Ei vielä lukemaa"}


async def run_poller() -> None:
    last_store = 0.0
    loop = asyncio.get_running_loop()
    while True:
        try:
            reading = await shelly.read_power()
            now = datetime.now(timezone.utc)
            latest.update(reading, updated=now, error=None)
            if loop.time() - last_store >= STORE_SECONDS:
                await asyncio.to_thread(db.insert_consumption, now, float(reading["watts"]))
                last_store = loop.time()
        except Exception as exc:
            if latest.get("error") != str(exc):
                logger.warning("Kulutuksen luku epäonnistui: %s", exc)
            latest["error"] = str(exc)
        await asyncio.sleep(POLL_SECONDS)


async def today_cost_cents() -> float:
    start = prices.local_day_start(0)
    now = datetime.now(timezone.utc)
    samples = await asyncio.to_thread(db.consumption_since, start)
    price_rows = [(p["start"], p["end"], p["total"]) for p in await prices.price_list(0, 1)]
    return integrate_cost(samples, price_rows, start, now)


async def snapshot() -> dict:
    price_now = prices.current(await prices.price_list(0, 1))
    updated = latest.get("updated")
    stale = updated is None or (datetime.now(timezone.utc) - updated).total_seconds() > 60
    watts = None if stale else latest["watts"]
    return {
        "watts": watts,
        "phases": [] if stale else latest["phases"],
        "updated": updated.isoformat() if updated else None,
        "error": latest.get("error") if stale or latest.get("error") else None,
        "price_now": price_now["total"] if price_now else None,
        "cost_per_hour_eur": (watts / 1000 * price_now["total"] / 100) if (watts is not None and price_now) else None,
        "today_eur": round(await today_cost_cents() / 100, 2),
    }
