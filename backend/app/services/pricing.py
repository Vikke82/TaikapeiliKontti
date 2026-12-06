"""Sähkön kokonaishinta (snt/kWh): pörssihinta + siirto + sähkövero + marginaali.

Pörssisähkö-rajapinnan hinta sisältää jo ALV:n. Siirto, vero ja marginaali
annetaan ALV 0 % -hintoina ja niihin lisätään ALV.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.config import settings

LOCAL_TZ = ZoneInfo(settings.timezone)


def aware(value) -> datetime:
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def vat_factor(day: date) -> float:
    return 1.255 if day >= date(2024, 9, 1) else 1.24


def electricity_tax(day: date) -> float:
    """Sähkövero luokka I, snt/kWh ALV 0 %."""
    if not settings.include_electricity_tax:
        return 0.0
    return 2.325 if day >= date(2026, 4, 1) else 2.253


def breakdown(spot: float, at) -> dict:
    local = aware(at).astimezone(LOCAL_TZ)
    daytime = settings.day_start_hour <= local.hour < settings.night_start_hour
    transfer = settings.transfer_day if daytime else settings.transfer_night
    vat = vat_factor(local.date())
    tax = electricity_tax(local.date())
    extras = (transfer + tax + settings.margin) * vat
    return {
        "spot": round(float(spot), 3),
        "transfer": round(transfer * vat, 3),
        "tax": round(tax * vat, 3),
        "margin": round(settings.margin * vat, 3),
        "tariff": "day" if daytime else "night",
        "total": round(float(spot) + extras, 3),
    }


def total_price(spot: float, at) -> float:
    return breakdown(spot, at)["total"]


def integrate_cost(samples, prices, start: datetime, end: datetime, max_gap_s: int = 180) -> float:
    """Arvioi kustannus (snt) tehonäytteistä [(aika, W)] ja hinnoista [(alku, loppu, snt/kWh)].

    Jokainen näyte on voimassa seuraavaan näytteeseen asti, kuitenkin enintään
    max_gap_s sekuntia, joten mittauskatkoja ei täytetä arvauksella.
    """
    readings = sorted((aware(t), float(w)) for t, w in samples if w is not None)
    periods = [(aware(a), aware(b), float(c)) for a, b, c in prices]
    start, end = aware(start), aware(end)
    cost = 0.0
    for i, (stamp, watts) in enumerate(readings):
        nxt = readings[i + 1][0] if i + 1 < len(readings) else end
        a = max(start, stamp)
        b = min(end, nxt, stamp + timedelta(seconds=max_gap_s))
        if b <= a:
            continue
        for p_start, p_end, cents in periods:
            seconds = (min(b, p_end) - max(a, p_start)).total_seconds()
            if seconds > 0:
                cost += watts / 1000 * cents * seconds / 3600
    return cost
