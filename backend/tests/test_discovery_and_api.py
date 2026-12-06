import asyncio
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app import db, discovery
from app.services import prices, shelly


def test_locator_verifies_candidates_and_remembers_last_ip(monkeypatch):
    db.init()
    good = "127.0.0.1"

    async def verify(ip):
        return ip == good

    async def fake_scan(port, hosts=None):
        return ["127.0.0.5", good]

    monkeypatch.setattr(discovery, "scan", fake_scan)
    monkeypatch.setattr(discovery, "local_network", lambda: "127.0.0.0/24")
    locator = discovery.DeviceLocator("testilaite", host="127.0.0.9", port=80, verify=verify)
    assert asyncio.run(locator.resolve()) == good
    assert locator.source == "skannaus"

    async def no_scan(port, hosts=None):
        raise AssertionError("ei pitäisi skannata")

    monkeypatch.setattr(discovery, "scan", no_scan)
    again = discovery.DeviceLocator("testilaite", host="127.0.0.9", port=80, verify=verify)
    assert asyncio.run(again.resolve()) == good
    assert again.source == "viimeksi toiminut"


def test_locator_refuses_ambiguous_scan(monkeypatch):
    db.init()

    async def fake_scan(port, hosts=None):
        return ["127.0.0.5", "127.0.0.6"]

    async def closed(ip, port, timeout=0.8):
        return False

    monkeypatch.setattr(discovery, "scan", fake_scan)
    monkeypatch.setattr(discovery, "port_open", closed)
    monkeypatch.setattr(discovery, "local_network", lambda: "127.0.0.0/24")
    locator = discovery.DeviceLocator("kamera-testi", port=554, unique_scan_ok=True)
    try:
        asyncio.run(locator.resolve())
        raise AssertionError("pitäisi epäonnistua")
    except discovery.DeviceNotFound:
        pass


def test_api_endpoints(monkeypatch):
    from app import main

    relay_calls = []

    async def set_relay(on):
        relay_calls.append(on)
        return {"was_on": False}

    async def relay_state():
        return relay_calls[-1] if relay_calls else False

    monkeypatch.setattr(shelly, "set_relay", set_relay)
    monkeypatch.setattr(shelly, "relay_state", relay_state)

    async def no_weather():
        return {}

    from app.services import weather
    monkeypatch.setattr(weather, "daily_mean_temps", no_weather)

    db.init()
    start = prices.local_day_start(0).astimezone(timezone.utc)
    db.upsert_prices([(db.utc_iso(start + timedelta(minutes=15 * i)),
                       db.utc_iso(start + timedelta(minutes=15 * (i + 1))), float(i % 7))
                      for i in range(96)])

    # Taustatyöt eivät käynnisty ilman lifespania, joten verkkoa ei kutsuta.
    client = TestClient(main.app)
    assert client.get("/api/health").json()["status"] == "ok"
    assert "heating" in client.get("/api/config").json()["features"]

    data = client.get("/api/prices").json()
    assert len(data["prices"]) == 96 and data["now"] is not None
    assert sum(p["heat"] for p in data["prices"]) == 12  # 3 h vakio ilman ennustetta

    status = client.post("/api/heating", json={"mode": "manual", "heating_on": True}).json()
    assert status["mode"] == "manual" and status["heating_on"] is True
    status = client.post("/api/heating", json={"mode": "auto"}).json()
    assert status["mode"] == "auto"

    assert client.get("/api/camera/status").json() == {"live": False, "age_s": None}
    assert client.get("/api/camera/..%2Fsecret.ts").status_code in (400, 404)
    assert client.get("/api/energy").json()["watts"] is None
