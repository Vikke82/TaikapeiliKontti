"""Kamerakontin pääohjelma: RTSP- tai USB-kamera -> HLS-videovirta (/data/hls).

Ajetaan omana konttinaan (docker compose -profiili "camera"):
    python -m app.camera_hls

- Kameran IP haetaan DeviceLocatorilla (nimi, MAC tai skannaus portille 554),
  joten osoitteen vaihtuminen ei kaada kuvaa: ffmpeg käynnistetään uudelleen
  ja osoite haetaan uudestaan.
- CAMERA_TRANSCODE=auto: H.264 kopioidaan sellaisenaan (kevyt). H.265/HEVC
  muunnetaan H.264:ksi, koska Raspberry Pin Chromium ei toista HEVC:tä.
  Raspberry Pi 5:ssä ei ole H.264-rautaenkooderia, joten muunnos tehdään
  ohjelmallisesti (libx264 ultrafast); pidä CAMERA_WIDTH maltillisena (640-1280).
- Vahtikoira tappaa ffmpegin, jos soittolista ei päivity 30 sekuntiin.
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import time
from pathlib import Path
from urllib.parse import quote

from app import db
from app.config import settings
from app.discovery import DeviceLocator, DeviceNotFound

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s camera: %(message)s")
logger = logging.getLogger("camera")

STALL_SECONDS = 30
RETRY_SECONDS = 5

locator = DeviceLocator("kamera", host=settings.camera_host, mac=settings.camera_mac,
                        port=settings.camera_port, unique_scan_ok=True)


def rtsp_url(ip: str) -> str:
    auth = ""
    if settings.camera_user:
        auth = quote(settings.camera_user, safe="")
        if settings.camera_password:
            auth += ":" + quote(settings.camera_password, safe="")
        auth += "@"
    path = settings.camera_rtsp_path if settings.camera_rtsp_path.startswith("/") else "/" + settings.camera_rtsp_path
    return f"rtsp://{auth}{ip}:{settings.camera_port}{path}"


def redact(url: str) -> str:
    return url.split("@", 1)[-1] if "@" in url else url


async def probe_codec(url: str) -> str | None:
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-rtsp_transport", "tcp", "-select_streams", "v:0",
        "-show_entries", "stream=codec_name", "-of", "csv=p=0", url,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 20)
    except asyncio.TimeoutError:
        proc.kill()
        return None
    lines = [line.strip() for line in out.decode().splitlines() if line.strip()]
    return lines[0] if lines else None


def encode_args() -> list[str]:
    fps = settings.camera_fps
    return ["-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
            "-profile:v", "main", "-pix_fmt", "yuv420p",
            "-vf", f"scale='min({settings.camera_width},iw)':-2", "-r", str(fps), "-g", str(fps * 2)]


def hls_args(out: Path) -> list[str]:
    return ["-an", "-f", "hls", "-hls_time", "2", "-hls_list_size", "6",
            "-hls_flags", "delete_segments+omit_endlist+temp_file+independent_segments",
            "-hls_segment_filename", str(out / "seg_%05d.ts"), str(out / "playlist.m3u8")]


async def build_command(out: Path) -> list[str]:
    base = ["ffmpeg", "-hide_banner", "-loglevel", "warning"]
    if settings.camera_source == "test":  # testikuva asennuksen tarkistamiseen
        return base + ["-re", "-f", "lavfi", "-i", f"testsrc2=size=640x360:rate={settings.camera_fps}"] \
            + encode_args() + hls_args(out)
    if settings.camera_source == "usb":
        return base + ["-f", "v4l2", "-framerate", str(settings.camera_fps), "-i", "/dev/video0"] \
            + encode_args() + hls_args(out)

    ip = await locator.resolve()
    url = rtsp_url(ip)
    mode = settings.camera_transcode
    if mode == "auto":
        codec = await probe_codec(url)
        logger.info("Kamera %s, videokoodekki %s", redact(url), codec or "tuntematon")
        mode = "copy" if codec == "h264" else "h264"
    video = ["-c:v", "copy"] if mode == "copy" else encode_args()
    return base + ["-rtsp_transport", "tcp", "-timeout", "10000000", "-fflags", "+genpts",
                   "-i", url] + video + hls_args(out)


def clean(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for item in out.iterdir():
        if item.is_file():
            item.unlink(missing_ok=True)


async def run_once(out: Path) -> None:
    clean(out)
    cmd = await build_command(out)
    logger.info("Käynnistetään ffmpeg (%s)", settings.camera_source.upper())
    proc = await asyncio.create_subprocess_exec(*cmd)
    started = time.monotonic()
    playlist = out / "playlist.m3u8"
    while proc.returncode is None:
        try:
            await asyncio.wait_for(proc.wait(), 5)
        except asyncio.TimeoutError:
            pass
        last = playlist.stat().st_mtime if playlist.exists() else 0
        if time.monotonic() - started > STALL_SECONDS and time.time() - last > STALL_SECONDS:
            logger.warning("Videovirta pysähtyi, käynnistetään uudelleen")
            proc.kill()
            await proc.wait()
    logger.warning("ffmpeg päättyi (koodi %s)", proc.returncode)


async def main() -> None:
    if shutil.which("ffmpeg") is None:
        raise SystemExit("ffmpeg puuttuu imagesta")
    db.init()
    out = settings.hls_dir
    while True:
        try:
            await run_once(out)
        except DeviceNotFound as exc:
            logger.warning("%s", exc)
        except Exception:
            logger.exception("Kameravirhe")
        locator.invalidate()
        await asyncio.sleep(RETRY_SECONDS)


if __name__ == "__main__":
    asyncio.run(main())
