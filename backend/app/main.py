"""Taikapeilin web-palvelin: REST-rajapinta /api/* ja valmis käyttöliittymä samasta osoitteesta.

Vain FEATURES-listassa olevat ominaisuudet rekisteröidään ja niiden taustatyöt käynnistetään.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import __version__, db
from app.config import settings
from app.discovery import DeviceNotFound

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("taikapeili")

STATIC_DIR = Path(os.getenv("STATIC_DIR", Path(__file__).resolve().parent.parent / "static"))


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init()
    tasks = []
    if settings.features & {"prices", "energy", "heating"}:
        from app.services import prices
        tasks.append(asyncio.create_task(prices.run_updater(), name="prices"))
    if settings.enabled("energy"):
        from app.services import energy
        tasks.append(asyncio.create_task(energy.run_poller(), name="energy"))
    if settings.enabled("heating"):
        from app.services import heating
        tasks.append(asyncio.create_task(heating.run_controller(), name="heating"))
    logger.info("Taikapeili %s käynnissä, ominaisuudet: %s", __version__, ", ".join(sorted(settings.features)) or "-")
    yield
    for task in tasks:
        task.cancel()
    for task in tasks:
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="Taikapeili", version=__version__, lifespan=lifespan)
api = APIRouter(prefix="/api")


@app.exception_handler(DeviceNotFound)
async def device_not_found(_, exc: DeviceNotFound):
    return JSONResponse({"error": str(exc)}, status_code=503)


@app.exception_handler(ValueError)
async def bad_config(_, exc: ValueError):
    return JSONResponse({"error": str(exc)}, status_code=503)


async def upstream(coro):
    """Ulkoisen palvelun virhe näytetään selkeänä 503-vastauksena, ei 500:na."""
    try:
        return await coro
    except (DeviceNotFound, ValueError):
        raise
    except Exception as exc:
        logger.warning("Ulkoinen palvelu ei vastannut: %s", exc)
        detail = str(exc) if isinstance(exc, ConnectionError) else exc.__class__.__name__
        return JSONResponse({"error": f"Palvelu ei vastannut: {detail}"}, status_code=503)


@api.get("/health")
async def health():
    return {"status": "ok", "version": __version__}


@api.get("/config")
async def config():
    return {"version": __version__, "features": sorted(settings.features), "timezone": settings.timezone}


if settings.enabled("weather"):
    from app.services import weather

    @api.get("/weather")
    async def get_weather():
        return await upstream(weather.get_weather())


if settings.enabled("calendar"):
    from app.services import calendar

    @api.get("/calendar")
    async def get_calendar():
        return await upstream(calendar.get_events())


if settings.enabled("news"):
    from app.services import teletext

    @api.get("/news")
    async def get_news():
        return await upstream(teletext.get_pages())


if settings.features & {"prices", "heating"}:
    from app.services import heating as heating_service
    from app.services import prices as price_service

    @api.get("/prices")
    async def get_prices():
        if settings.enabled("heating"):
            snap = await heating_service.plan_snapshot()
            rows, plan, daily = snap["prices"], snap["plan"], snap["daily"]
        else:
            rows, plan, daily = await price_service.price_list(0, 2), set(), {}
        current = price_service.current(rows)
        return {
            "now": current["total"] if current else None,
            "prices": [{"start": p["start"].isoformat(), "end": p["end"].isoformat(),
                        "total": p["total"], "spot": p["spot"], "tariff": p["tariff"],
                        "heat": p["start"] in plan} for p in rows],
            "heating_days": {d.isoformat(): info for d, info in daily.items()},
        }


if settings.enabled("energy"):
    from app.services import energy

    @api.get("/energy")
    async def get_energy():
        return await energy.snapshot()


if settings.enabled("heating"):
    from app.services import heating

    class HeatingRequest(BaseModel):
        mode: str
        heating_on: bool | None = None

    @api.get("/heating")
    async def get_heating():
        return await heating.status()

    @api.post("/heating")
    async def set_heating(request: HeatingRequest):
        await heating.set_mode(request.mode, request.heating_on)
        return await heating.status()


if settings.enabled("camera"):
    @api.get("/camera/status")
    async def camera_status():
        playlist = settings.hls_dir / "playlist.m3u8"
        age = time.time() - playlist.stat().st_mtime if playlist.exists() else None
        return {"live": age is not None and age < 15, "age_s": round(age, 1) if age is not None else None}

    @api.get("/camera/{name}")
    async def camera_file(name: str):
        if Path(name).name != name or not name.endswith((".m3u8", ".ts")):
            raise HTTPException(400)
        path = settings.hls_dir / name
        if not path.exists():
            raise HTTPException(404)
        media = "application/vnd.apple.mpegurl" if name.endswith(".m3u8") else "video/mp2t"
        return Response(path.read_bytes(), media_type=media, headers={"Cache-Control": "no-store"})


@api.get("/devices")
async def devices():
    """Diagnostiikka: mistä laitteet löytyivät."""
    result = []
    if settings.features & {"energy", "heating"}:
        from app.services import shelly
        result += [shelly.meter.status(), shelly.relay.status()]
    return result


app.include_router(api)

if STATIC_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets", check_dir=False), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)  # pois päältä oleva ominaisuus
        file = (STATIC_DIR / path).resolve()
        if path and file.is_file() and STATIC_DIR.resolve() in file.parents:
            return FileResponse(file)
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})
