"""Lämmitysohjaus: lämmitys päällä vain vuorokauden halvimpien varttien aikana.

Jokaiselle paikalliselle kalenteripäivälle valitaan N halvinta varttia.
N riippuu päivän keskilämpötilaennusteesta (HEATING_HOURS_BY_TEMP, lineaarinen
interpolointi). Ilman ennustetta käytetään HEATING_FALLBACK_HOURS-arvoa.
Kuluvan päivän tuntimäärä lukitaan ensimmäisellä laskennalla, joten
suunnitelma ei muutu kesken päivän ennusteen päivittyessä.

Tila (auto/manual) tallennetaan tietokantaan, joten se säilyy uudelleenkäynnistyksessä.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone

from app import db
from app.config import settings
from app.services import prices, shelly, weather
from app.services.pricing import LOCAL_TZ

logger = logging.getLogger(__name__)

QUARTER = timedelta(minutes=15)
MIN_QUARTERS_FOR_FUTURE_DAY = 92  # kesäaikaan siirtymispäivässä on 92 varttia

_locked_days: dict[date, dict] = {}
state: dict = {"heating_on": None, "error": None, "updated": None}


def hours_for_temp(temp: float, table=None) -> float:
    table = sorted(table if table is not None else settings.heating_hours_by_temp)
    if not table:
        return settings.heating_fallback_hours
    if temp <= table[0][0]:
        return table[0][1]
    if temp >= table[-1][0]:
        return table[-1][1]
    for (t0, h0), (t1, h1) in zip(table, table[1:]):
        if t0 <= temp <= t1:
            return h0 + (h1 - h0) * (temp - t0) / (t1 - t0)
    return settings.heating_fallback_hours


def build_plan(price_rows: list[dict], quarters_per_day: dict[date, int], today: date) -> set[datetime]:
    """Valitse jokaiselta paikalliselta päivältä sen N halvinta varttia (alkuajat UTC)."""
    by_day: dict[date, list[dict]] = {}
    for p in price_rows:
        by_day.setdefault(p["local"].date(), []).append(p)
    plan: set[datetime] = set()
    for day, items in by_day.items():
        # Huomisen hinnat julkaistaan n. klo 14; vajaata päivää ei suunnitella.
        if day > today and len(items) < MIN_QUARTERS_FOR_FUTURE_DAY:
            continue
        n = quarters_per_day.get(day, round(settings.heating_fallback_hours * 4))
        ranked = sorted(items, key=lambda p: (p["total"], p["start"]))
        plan.update(p["start"] for p in ranked[:n])
    return plan


async def daily_quarters(days: list[date], today: date) -> dict[date, dict]:
    for old in [d for d in _locked_days if d < today]:
        _locked_days.pop(old)
    means = await weather.daily_mean_temps() if any(d not in _locked_days for d in days) else {}
    result = {}
    for day in days:
        if day in _locked_days:
            result[day] = _locked_days[day]
            continue
        temp = means.get(day)
        if temp is None and day == today and means:
            temp = means[min(means)]  # myöhään illalla tälle päivälle ei ole enää ennustetta
        hours = hours_for_temp(temp) if temp is not None else settings.heating_fallback_hours
        info = {"hours": round(hours, 2), "quarters": max(0, round(hours * 4)),
                "outdoor_mean": temp, "source": "ennuste" if temp is not None else "vakio"}
        if day == today and temp is not None:
            _locked_days[day] = info
        result[day] = info
    return result


async def plan_snapshot() -> dict:
    rows = await prices.price_list(days_back=0, days_forward=2)
    today = datetime.now(LOCAL_TZ).date()
    days = sorted({p["local"].date() for p in rows})
    daily = await daily_quarters(days, today)
    plan = build_plan(rows, {d: i["quarters"] for d, i in daily.items()}, today)
    now_price = prices.current(rows)
    return {
        "prices": rows,
        "plan": plan,
        "daily": daily,
        "current": now_price,
        "should_heat": bool(now_price and now_price["start"] in plan),
    }


def get_mode() -> str:
    return db.get_kv("heating_mode", "auto") or "auto"


async def apply(heating_on: bool, mode: str, reason: str) -> bool:
    relay_on = (not heating_on) if settings.heating_relay_inverted else heating_on
    try:
        await shelly.set_relay(relay_on)
        state.update(heating_on=heating_on, error=None, updated=datetime.now(timezone.utc))
        success = True
    except Exception as exc:
        state.update(error=str(exc), updated=datetime.now(timezone.utc))
        logger.warning("Lämmityksen ohjaus epäonnistui: %s", exc)
        success = False
    await asyncio.to_thread(db.log_heating, heating_on, mode, reason, success)
    return success


async def run_auto_once() -> None:
    snap = await plan_snapshot()
    if snap["current"] is None:
        reason = "Ei hintatietoa nykyiselle vartille: lämmitys pois"
    else:
        today = snap["daily"].get(datetime.now(LOCAL_TZ).date(), {})
        reason = f"{'Halpa vartti' if snap['should_heat'] else 'Odotetaan halpaa varttia'}, " \
                 f"{today.get('hours', '?')} h/vrk ({today.get('source', '?')})"
    await apply(snap["should_heat"], "auto", reason)


async def set_mode(mode: str, heating_on: bool | None = None) -> None:
    if mode not in ("auto", "manual"):
        raise ValueError("Tila on auto tai manual")
    await asyncio.to_thread(db.set_kv, "heating_mode", mode)
    if mode == "auto":
        await run_auto_once()
    elif heating_on is not None:
        await apply(heating_on, "manual", "Käsiohjaus")


def seconds_to_next_quarter(offset: float = 5.0) -> float:
    now = datetime.now(timezone.utc)
    nxt = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0) + QUARTER
    return max(1.0, (nxt - now).total_seconds() + offset)


async def run_controller() -> None:
    await asyncio.sleep(10)  # anna hintojen päivittyä käynnistyksessä
    while True:
        try:
            if await asyncio.to_thread(get_mode) == "auto":
                await run_auto_once()
        except Exception as exc:
            logger.exception("Lämmitysohjauksen virhe: %s", exc)
        await asyncio.sleep(seconds_to_next_quarter())


async def status() -> dict:
    snap = await plan_snapshot()
    today = datetime.now(LOCAL_TZ).date()
    try:
        relay_on = await shelly.relay_state()
        actual = (not relay_on) if settings.heating_relay_inverted else relay_on
        error = None
    except Exception as exc:
        actual, error = state.get("heating_on"), str(exc)
    return {
        "mode": await asyncio.to_thread(get_mode),
        "heating_on": actual,
        "should_heat": snap["should_heat"],
        "today": snap["daily"].get(today),
        "error": error,
    }
