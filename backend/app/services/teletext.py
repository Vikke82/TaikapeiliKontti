"""Ylen teksti-tv uutisiksi.

Lähde on joko Ylen avoin rajapinta (YLE_APP_ID + YLE_APP_KEY, ilmaiset
tunnukset osoitteesta developer.yle.fi) tai sitä välittävä palvelu
(TELETEXT_BASE_URL, oletuksena villemajava.com/api/tekstitv).
Sivut välimuistissa 5 min.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

CACHE_SECONDS = 300
YLE_API = "https://external.api.yle.fi/v1/teletext/pages"
COLORS = {"Red", "Green", "Yellow", "Blue", "Magenta", "Cyan", "White"}
TOKEN = re.compile(r"\{([A-Za-z]+)\}")

_cache: dict[str, tuple[float, dict]] = {}


def page_url(page: str) -> tuple[str, dict]:
    if settings.yle_app_id and settings.yle_app_key:
        return f"{YLE_API}/{page}.json", {"app_id": settings.yle_app_id, "app_key": settings.yle_app_key}
    return f"{settings.teletext_base_url}/pages/{page}.json", {}


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def line_color(raw: str) -> str | None:
    """Rivin ensimmäinen tekstiväri {Yellow} tms. Grafiikkavärit {GCyan} ohitetaan."""
    for name in TOKEN.findall(raw or ""):
        if name in COLORS:
            return name.lower()
    return None


def parse_page(payload: dict) -> dict:
    page = payload["teletext"]["page"]
    subpages = []
    for sub in _as_list(page.get("subpage")):
        content = {c.get("type"): c for c in _as_list(sub.get("content"))}
        plain = {int(l["number"]): l.get("Text", "") for l in _as_list(content.get("text", {}).get("line"))}
        rich = {int(l["number"]): l.get("Text", "") for l in _as_list(content.get("all", {}).get("line"))}
        lines = []
        for number in sorted(plain):
            text = plain[number].rstrip()
            if not text.strip():
                if lines and lines[-1]["text"]:
                    lines.append({"text": "", "color": None})  # yksi tyhjä rivi välistykseksi
                continue
            lines.append({"text": text, "color": line_color(rich.get(number, ""))})
        while lines and not lines[-1]["text"]:
            lines.pop()
        if lines:
            subpages.append(lines)
    return {
        "number": page.get("number"),
        "name": page.get("name"),
        "time": page.get("time"),
        "subpages": subpages,
    }


async def get_page(client: httpx.AsyncClient, page: str) -> dict:
    cached = _cache.get(page)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    url, params = page_url(page)
    response = await client.get(url, params=params)
    response.raise_for_status()
    parsed = parse_page(response.json())
    _cache[page] = (time.monotonic(), parsed)
    return parsed


async def get_pages() -> list[dict]:
    async with httpx.AsyncClient(timeout=10, headers={"User-Agent": "Taikapeili"}) as client:
        results = await asyncio.gather(*(get_page(client, p) for p in settings.teletext_pages),
                                       return_exceptions=True)
    pages = []
    errors = [r for r in results if isinstance(r, Exception)]
    for page, result in zip(settings.teletext_pages, results):
        if isinstance(result, Exception):
            logger.warning("Teksti-tv-sivu %s ei saatavilla: %s", page, result)
            cached = _cache.get(page)
            if cached:
                pages.append(cached[1])  # vanha sivu on parempi kuin ei mitään
        elif result["subpages"]:
            pages.append(result)
    if not pages and errors:
        raise ConnectionError(f"Teksti-tv ei vastaa ({errors[0].__class__.__name__})")
    return pages
