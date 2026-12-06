"""Kaikki asetukset luetaan ympäristömuuttujista (.env, jonka asennusskripti kirjoittaa).

Ominaisuudet kytketään päälle FEATURES-listalla, esim.
    FEATURES=weather,calendar,news,prices,energy,heating,camera
Kello ja päivämäärä ovat aina näkyvissä.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ALL_FEATURES = ("weather", "calendar", "news", "prices", "energy", "heating", "camera")


def _str(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _float(name: str, default: float) -> float:
    value = _str(name)
    return float(value) if value else default


def _int(name: str, default: int) -> int:
    value = _str(name)
    return int(value) if value else default


def _bool(name: str, default: bool) -> bool:
    value = _str(name).lower()
    if not value:
        return default
    return value in ("1", "true", "yes", "on", "kyllä")


def _list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in _str(name, default).split(",") if item.strip()]


def parse_temp_table(raw: str) -> list[tuple[float, float]]:
    """'-20:7,0:3,15:1' -> [(-20.0, 7.0), (0.0, 3.0), (15.0, 1.0)] lämpötilajärjestyksessä."""
    table = []
    for pair in raw.split(","):
        if ":" not in pair:
            continue
        temp, hours = pair.rsplit(":", 1)
        table.append((float(temp), float(hours)))
    return sorted(table)


@dataclass
class Settings:
    features: set[str] = field(default_factory=set)
    data_dir: Path = Path("/data")
    port: int = 8080
    timezone: str = "Europe/Helsinki"
    network_cidr: str = ""  # tyhjä = päätellään koneen oletusreitistä

    # Sää (OpenWeatherMap)
    weather_api_key: str = ""
    weather_city: str = ""
    weather_lat: float | None = None
    weather_lon: float | None = None

    # Kalenteri: yksi tai useampi iCal/ICS-osoite pilkulla eroteltuna
    calendar_urls: list[str] = field(default_factory=list)
    calendar_days: int = 7
    calendar_max_events: int = 8

    # Uutiset: Ylen teksti-tv
    teletext_pages: list[str] = field(default_factory=list)
    teletext_base_url: str = ""
    yle_app_id: str = ""
    yle_app_key: str = ""

    # Sähkön hinta (snt/kWh, ALV 0 %; pörssihinta sisältää jo ALV:n)
    prices_url: str = "https://api.porssisahko.net/v2/latest-prices.json"
    transfer_day: float = 0.0
    transfer_night: float = 0.0
    margin: float = 0.0
    day_start_hour: int = 7
    night_start_hour: int = 22
    include_electricity_tax: bool = True

    # Shelly-energiamittari (Pro 3EM / 3EM / EM)
    shelly_host: str = ""
    shelly_id: str = ""
    shelly_mac: str = ""

    # Lämmitysohjaus (Shelly-rele)
    heating_host: str = ""
    heating_id: str = ""
    heating_mac: str = ""
    heating_switch_id: int = 0
    heating_relay_inverted: bool = False
    heating_power_kw: float = 3.0
    heating_fallback_hours: float = 3.0
    heating_hours_by_temp: list[tuple[float, float]] = field(default_factory=list)

    # Kamera
    camera_source: str = "rtsp"  # rtsp | usb | test
    camera_host: str = ""
    camera_mac: str = ""
    camera_user: str = ""
    camera_password: str = ""
    camera_port: int = 554
    camera_rtsp_path: str = "/"
    camera_transcode: str = "auto"  # auto | copy | h264
    camera_width: int = 1280
    camera_fps: int = 15

    @property
    def db_path(self) -> Path:
        return self.data_dir / "taikapeili.db"

    @property
    def hls_dir(self) -> Path:
        return Path(_str("HLS_DIR", str(self.data_dir / "hls")))

    def enabled(self, feature: str) -> bool:
        return feature in self.features


def _heating_device() -> dict:
    keys = ("HOST", "ID", "MAC")
    own = {k: _str(f"HEATING_SHELLY_{k}") for k in keys}
    source = own if any(own.values()) else {k: _str(f"SHELLY_{k}") for k in keys}
    return {"heating_host": source["HOST"], "heating_id": source["ID"], "heating_mac": source["MAC"]}


def load_settings() -> Settings:
    features = {f for f in _list("FEATURES") if f in ALL_FEATURES}
    lat, lon = _str("WEATHER_LAT"), _str("WEATHER_LON")
    shelly_host = _str("SHELLY_HOST")
    return Settings(
        features=features,
        data_dir=Path(_str("DATA_DIR", "/data")),
        port=_int("TAIKAPEILI_PORT", 8080),
        timezone=_str("TZ", "Europe/Helsinki"),
        network_cidr=_str("NETWORK_CIDR"),
        weather_api_key=_str("WEATHER_API_KEY"),
        weather_city=_str("WEATHER_CITY"),
        weather_lat=float(lat) if lat else None,
        weather_lon=float(lon) if lon else None,
        calendar_urls=_list("CALENDAR_ICS_URLS"),
        calendar_days=_int("CALENDAR_DAYS", 7),
        calendar_max_events=_int("CALENDAR_MAX_EVENTS", 8),
        teletext_pages=_list("TELETEXT_PAGES", "102,130,160,201"),
        teletext_base_url=_str("TELETEXT_BASE_URL", "https://www.villemajava.com/api/tekstitv").rstrip("/"),
        yle_app_id=_str("YLE_APP_ID"),
        yle_app_key=_str("YLE_APP_KEY"),
        prices_url=_str("PRICES_URL", "https://api.porssisahko.net/v2/latest-prices.json"),
        transfer_day=_float("ELECTRICITY_TRANSFER_DAY", 0.0),
        transfer_night=_float("ELECTRICITY_TRANSFER_NIGHT", 0.0),
        margin=_float("ELECTRICITY_MARGIN", 0.0),
        day_start_hour=_int("ELECTRICITY_DAY_START_HOUR", 7),
        night_start_hour=_int("ELECTRICITY_NIGHT_START_HOUR", 22),
        include_electricity_tax=_bool("ELECTRICITY_INCLUDE_TAX", True),
        shelly_host=shelly_host,
        shelly_id=_str("SHELLY_ID"),
        shelly_mac=_str("SHELLY_MAC"),
        # Lämmitysrele: oma Shelly, jos sellainen on annettu, muuten sama kuin mittari.
        **_heating_device(),
        heating_switch_id=_int("HEATING_SWITCH_ID", 0),
        heating_relay_inverted=_bool("HEATING_RELAY_INVERTED", False),
        heating_power_kw=_float("HEATING_POWER_KW", 3.0),
        heating_fallback_hours=_float("HEATING_FALLBACK_HOURS", 3.0),
        heating_hours_by_temp=parse_temp_table(_str("HEATING_HOURS_BY_TEMP", "-20:7,-15:6,0:3,5:2,10:1")),
        camera_source=_str("CAMERA_SOURCE", "rtsp").lower(),
        camera_host=_str("CAMERA_HOST"),
        camera_mac=_str("CAMERA_MAC"),
        camera_user=_str("CAMERA_USER"),
        camera_password=_str("CAMERA_PASSWORD"),
        camera_port=_int("CAMERA_PORT", 554),
        camera_rtsp_path=_str("CAMERA_RTSP_PATH", "/"),
        camera_transcode=_str("CAMERA_TRANSCODE", "auto").lower(),
        camera_width=_int("CAMERA_WIDTH", 1280),
        camera_fps=_int("CAMERA_FPS", 15),
    )


settings = load_settings()
