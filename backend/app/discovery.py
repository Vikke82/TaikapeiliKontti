"""Laitteiden löytäminen kotiverkosta, vaikka reititin vaihtaisi IP-osoitteita.

Laite tunnistetaan identiteetistä (Shellyn laite-ID, MAC-osoite), ei pelkästä
osoitteesta. Haku etenee halvimmasta kalleimpaan ja jokainen ehdokas
varmistetaan ennen käyttöä, joten DHCP:n toiselle laitteelle antama vanha
osoite ei kelpaa:

  1. välimuisti (10 min)
  2. asetettu osoite: IP tai nimi (DNS / mDNS .local)
  3. viimeksi toiminut osoite (tallessa tietokannassa uudelleenkäynnistysten yli)
  4. MAC-osoite ARP-taulusta (/proc/net/arp)
  5. aliverkon skannaus (asyncio, ~2-4 s /24-verkolle, korkeintaan 2 min välein)

Kaikki on async-koodia: haku ei koskaan jumita web-palvelinta.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
import struct
import time
from pathlib import Path
from typing import Awaitable, Callable, Optional

from app import db
from app.config import settings

logger = logging.getLogger(__name__)

Verifier = Callable[[str], Awaitable[bool]]

CACHE_TTL = 600
SCAN_COOLDOWN = 120
SCAN_CONCURRENCY = 64
CONNECT_TIMEOUT = 0.8
MAX_SCAN_HOSTS = 1022  # /22; isommissa verkoissa skannataan oma /24


class DeviceNotFound(Exception):
    pass


def normalize_mac(mac: str) -> str:
    digits = "".join(c for c in mac.lower() if c in "0123456789abcdef")
    return ":".join(digits[i:i + 2] for i in range(0, 12, 2)) if len(digits) == 12 else ""


def is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


# --- verkon tiedot ----------------------------------------------------------

def _hex_to_ip(value: str) -> str:
    return socket.inet_ntoa(struct.pack("<L", int(value, 16)))


def parse_route_table(text: str) -> Optional[ipaddress.IPv4Network]:
    """Päättele lähiverkko /proc/net/route -taulusta (oletusreitin liitännän aliverkko)."""
    rows = [line.split() for line in text.strip().splitlines()[1:]]
    default_iface = next((r[0] for r in rows if len(r) > 7 and r[1] == "00000000"), None)
    for r in rows:
        if len(r) > 7 and r[0] == default_iface and r[1] != "00000000" and r[2] == "00000000":
            net = ipaddress.IPv4Network(f"{_hex_to_ip(r[1])}/{_hex_to_ip(r[7])}", strict=False)
            if not net.is_loopback and not net.is_link_local:
                return net
    return None


def own_ip() -> Optional[str]:
    """Oma lähiverkko-osoite (UDP-'yhteys' ei lähetä mitään)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
    except OSError:
        return None


def local_network() -> ipaddress.IPv4Network:
    if settings.network_cidr:
        return ipaddress.IPv4Network(settings.network_cidr, strict=False)
    net = None
    try:
        net = parse_route_table(Path("/proc/net/route").read_text())
    except OSError:
        pass
    ip = own_ip()
    if net is None or net.num_addresses - 2 > MAX_SCAN_HOSTS:
        if ip is None:
            raise DeviceNotFound("Lähiverkkoa ei tunnistettu; aseta NETWORK_CIDR")
        net = ipaddress.IPv4Network(f"{ip}/24", strict=False)
    return net


def parse_arp_table(text: str) -> dict[str, str]:
    """/proc/net/arp -> {mac: ip}. Keskeneräiset (flags 0x0) ohitetaan."""
    result = {}
    for line in text.strip().splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 4 and parts[2] != "0x0":
            mac = normalize_mac(parts[3])
            if mac and mac != "00:00:00:00:00:00":
                result[mac] = parts[0]
    return result


def read_arp() -> dict[str, str]:
    try:
        return parse_arp_table(Path("/proc/net/arp").read_text())
    except OSError:
        return {}


# --- yhteystestit -----------------------------------------------------------

async def port_open(ip: str, port: int, timeout: float = CONNECT_TIMEOUT) -> bool:
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass
        return True
    except (OSError, asyncio.TimeoutError):
        return False


async def resolve_name(name: str, timeout: float = 3.0) -> Optional[str]:
    """DNS tai mDNS (.local, kun konttiin on liitetty avahi). Ei jumita silmukkaa."""
    def lookup():
        return socket.getaddrinfo(name, None, socket.AF_INET)[0][4][0]
    try:
        return await asyncio.wait_for(asyncio.to_thread(lookup), timeout)
    except (OSError, asyncio.TimeoutError, IndexError):
        return None


async def scan(port: int, hosts: Optional[list[str]] = None) -> list[str]:
    """Palauttaa osoitteet, joissa portti on auki. Täyttää samalla ARP-taulun."""
    if hosts is None:
        me = own_ip()
        hosts = [str(h) for h in local_network().hosts() if str(h) != me]
    sem = asyncio.Semaphore(SCAN_CONCURRENCY)

    async def probe(ip):
        async with sem:
            return ip if await port_open(ip, port) else None

    return [ip for ip in await asyncio.gather(*(probe(h) for h in hosts)) if ip]


# --- laitehaku --------------------------------------------------------------

class DeviceLocator:
    def __init__(self, name: str, host: str = "", mac: str = "", port: int = 80,
                 verify: Optional[Verifier] = None, unique_scan_ok: bool = False):
        """
        name: tunniste lokeihin ja tietokantaan
        host: IP tai nimi (vapaaehtoinen)
        mac:  MAC-osoite (vapaaehtoinen, luotettavin tunniste)
        port: portti, jonka laite pitää auki (Shelly 80, kamera 554)
        verify: async-funktio, joka tarkistaa että osoitteessa on juuri tämä laite
        unique_scan_ok: skannaus kelpaa ilman verifyä, jos löytyy tasan yksi laite
        """
        self.name = name
        self.host = host
        self.mac = normalize_mac(mac)
        self.port = port
        self.verify = verify
        self.unique_scan_ok = unique_scan_ok
        self._ip: Optional[str] = None
        self._at = 0.0
        self._last_scan = -SCAN_COOLDOWN
        self._lock = asyncio.Lock()
        self.source = ""

    @property
    def configured(self) -> bool:
        return bool(self.host or self.mac or self.verify)

    async def _ok(self, ip: Optional[str]) -> bool:
        if not ip:
            return False
        if self.verify is not None:
            return await self.verify(ip)
        return await port_open(ip, self.port, 2.0)

    def invalidate(self) -> None:
        """Kutsu, kun yhteys laitteeseen epäonnistuu: seuraava haku tarkistaa osoitteen."""
        self._ip = None

    def _remember(self, ip: str, source: str) -> str:
        if ip != self._ip:
            logger.info("%s löytyi osoitteesta %s (%s)", self.name, ip, source)
        self._ip, self._at, self.source = ip, time.monotonic(), source
        try:
            db.set_kv(f"device:{self.name}", ip)
        except Exception:  # tietokanta ei ole kriittinen haulle
            pass
        return ip

    async def resolve(self) -> str:
        if self._ip and time.monotonic() - self._at < CACHE_TTL:
            return self._ip
        async with self._lock:
            if self._ip and time.monotonic() - self._at < CACHE_TTL:
                return self._ip
            return await self._resolve()

    async def _resolve(self) -> str:
        if self._ip and await self._ok(self._ip):
            return self._remember(self._ip, self.source or "cache")

        if self.host:
            ip = self.host if is_ip(self.host) else await resolve_name(self.host)
            if await self._ok(ip):
                return self._remember(ip, "asetettu osoite" if is_ip(self.host) else "nimi")

        last = await asyncio.to_thread(db.get_kv, f"device:{self.name}")
        if await self._ok(last):
            return self._remember(last, "viimeksi toiminut")

        if self.mac:
            ip = read_arp().get(self.mac)
            if await self._ok(ip):
                return self._remember(ip, "MAC")

        if time.monotonic() - self._last_scan < SCAN_COOLDOWN:
            raise DeviceNotFound(f"{self.name}: ei löytynyt (skannaus odottaa)")
        self._last_scan = time.monotonic()
        logger.info("%s: etsitään laitetta verkosta %s", self.name, local_network())
        found = await scan(self.port)

        if self.mac:
            ip = read_arp().get(self.mac)  # skannaus täytti ARP-taulun
            if await self._ok(ip):
                return self._remember(ip, "MAC (skannaus)")
        if self.verify is not None:
            for ip in found:
                if await self.verify(ip):
                    return self._remember(ip, "skannaus")
        elif self.unique_scan_ok and len(found) == 1:
            return self._remember(found[0], "skannaus (ainoa laite)")
        elif len(found) > 1:
            logger.warning("%s: portti %s auki useassa laitteessa %s; aseta MAC-osoite",
                           self.name, self.port, found)
        raise DeviceNotFound(f"{self.name}: laitetta ei löytynyt")

    def status(self) -> dict:
        return {"name": self.name, "ip": self._ip, "source": self.source,
                "host": self.host, "mac": self.mac}
