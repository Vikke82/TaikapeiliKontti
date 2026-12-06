"""Shelly Gen2+ -laitteet (Pro 3EM, Pro EM, Plus 1PM, Pro 1/2/4PM ...) RPC-rajapinnan kautta.

Laite tunnistetaan laite-ID:stä (mDNS-nimen loppuosa, esim. shellypro3em-ac15187be8f0
-> ac15187be8f0, joka on samalla laitteen MAC-osoite). Jos ID:tä ei anneta,
kelpaa mikä tahansa Shelly annetusta osoitteesta.
"""
from __future__ import annotations

import logging
from typing import Optional

import httpx

from app.config import settings
from app.discovery import DeviceLocator, DeviceNotFound, is_ip, normalize_mac

logger = logging.getLogger(__name__)

TIMEOUT = httpx.Timeout(5.0, connect=2.0)


def device_id_from(value: str) -> str:
    """'SHELLYPRO3EM-AC15187BE8F0.local' tai 'ac15187be8f0' -> 'ac15187be8f0'."""
    name = value.lower().removesuffix(".local")
    return name.rsplit("-", 1)[-1] if "-" in name else name


def make_verifier(expected_id: str):
    expected = device_id_from(expected_id) if expected_id else ""

    async def verify(ip: str) -> bool:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(2.0, connect=1.0)) as client:
                info = (await client.get(f"http://{ip}/rpc/Shelly.GetDeviceInfo")).json()
        except (httpx.HTTPError, ValueError):
            return False
        if not isinstance(info, dict) or "id" not in info:
            return False
        if not expected:
            return True
        ids = (str(info.get("id", "")).lower(), str(info.get("mac", "")).lower())
        return any(expected in value for value in ids)

    return verify


def make_locator(name: str, host: str, device_id: str, mac: str) -> DeviceLocator:
    # Nimestä shellypro3em-<id>.local saa laite-ID:n, IP-osoitteesta ei.
    if not device_id and host and not is_ip(host) and "-" in host:
        device_id = host
    dev = device_id_from(device_id) if device_id else ""
    # Shellyn laite-ID on sen MAC-osoite, joten se kelpaa myös ARP-hakuun.
    mac = mac or (dev if len(dev) == 12 else "")
    return DeviceLocator(name, host=host, mac=normalize_mac(mac), port=80, verify=make_verifier(dev))


meter = make_locator("shelly-mittari", settings.shelly_host, settings.shelly_id, settings.shelly_mac)
relay = make_locator("shelly-rele", settings.heating_host, settings.heating_id, settings.heating_mac)


async def rpc(locator: DeviceLocator, method: str, params: Optional[dict] = None) -> dict:
    """Kutsu Shellyn RPC-metodia. Epäonnistuessa osoite haetaan uudelleen kerran."""
    for attempt in range(2):
        ip = await locator.resolve()
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as client:
                response = await client.get(f"http://{ip}/rpc/{method}", params=params)
                response.raise_for_status()
                return response.json()
        except httpx.HTTPError as exc:
            locator.invalidate()
            if attempt == 1:
                raise DeviceNotFound(f"{locator.name}: {exc}") from exc
    raise DeviceNotFound(locator.name)


def parse_power(status: dict) -> dict:
    """Shelly.GetStatus -> {'watts': kokonaisteho, 'phases': [{'name','watts','voltage'}]}."""
    if "em:0" in status:
        em = status["em:0"]
        phases = [{"name": p.upper(), "watts": em.get(f"{p}_act_power"), "voltage": em.get(f"{p}_voltage")}
                  for p in ("a", "b", "c") if f"{p}_act_power" in em]
        return {"watts": em.get("total_act_power", 0.0), "phases": phases}
    channels = sorted(k for k in status if k.startswith(("em1:", "pm1:", "switch:")))
    phases = []
    for key in channels:
        ch = status[key]
        watts = ch.get("act_power", ch.get("apower"))
        if watts is not None:
            phases.append({"name": key, "watts": watts, "voltage": ch.get("voltage")})
    if not phases:
        raise ValueError("Laitteessa ei ole tehomittausta")
    return {"watts": sum(p["watts"] for p in phases), "phases": phases}


async def read_power() -> dict:
    return parse_power(await rpc(meter, "Shelly.GetStatus"))


async def set_relay(on: bool) -> dict:
    return await rpc(relay, "Switch.Set", {"id": settings.heating_switch_id, "on": str(on).lower()})


async def relay_state() -> bool:
    status = await rpc(relay, "Switch.GetStatus", {"id": settings.heating_switch_id})
    return bool(status.get("output"))
