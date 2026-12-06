import { useEffect, useRef, useState } from 'react';
import Hls from 'hls.js';
import { Widget } from './Widget';

const PLAYLIST = '/api/camera/playlist.m3u8';
const RETRY_MS = 5000;
const STALL_MS = 20_000;

/**
 * HLS-livekuva. Kamerakontti tekee virrasta aina H.264:ää, jota Raspberry Pin
 * Chromium osaa toistaa. Katkoksen jälkeen soitin luodaan automaattisesti uudelleen.
 */
export function Camera() {
  const video = useRef<HTMLVideoElement>(null);
  const [status, setStatus] = useState('Yhdistetään kameraan…');
  const [live, setLive] = useState(false);

  useEffect(() => {
    const el = video.current!;
    let hls: Hls | null = null;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let lastProgress = performance.now();
    let lastTime = 0;
    let cancelled = false;

    const play = () => el.play().catch(() => undefined);

    const start = () => {
      if (cancelled) return;
      clearTimeout(retry);
      hls?.destroy();
      hls = null;
      lastProgress = performance.now();
      const url = `${PLAYLIST}?t=${Date.now()}`;
      if (Hls.isSupported()) {
        const player = new Hls({ liveSyncDurationCount: 3, maxBufferLength: 10, backBufferLength: 10 });
        hls = player;
        player.on(Hls.Events.MANIFEST_PARSED, play);
        player.on(Hls.Events.ERROR, (_e, data) => {
          if (!data.fatal || player !== hls) return;
          setLive(false);
          setStatus('Kamerayhteys katkesi, yritetään uudelleen…');
          if (data.type === Hls.ErrorTypes.MEDIA_ERROR) player.recoverMediaError();
          else retry = setTimeout(start, RETRY_MS);
        });
        player.loadSource(url);
        player.attachMedia(el);
      } else if (el.canPlayType('application/vnd.apple.mpegurl')) {
        el.src = url;
        play();
      } else {
        setStatus('Selain ei tue HLS-videota');
      }
    };

    const onTime = () => {
      if (el.currentTime > lastTime) {
        lastTime = el.currentTime;
        lastProgress = performance.now();
        setLive(true);
      }
    };
    el.addEventListener('timeupdate', onTime);
    const watchdog = setInterval(() => {
      if (performance.now() - lastProgress > STALL_MS) {
        setLive(false);
        setStatus('Kuva pysähtyi, yhdistetään uudelleen…');
        start();
      } else if (el.paused) {
        play();
      }
    }, 5000);
    start();

    return () => {
      cancelled = true;
      clearTimeout(retry);
      clearInterval(watchdog);
      el.removeEventListener('timeupdate', onTime);
      hls?.destroy();
    };
  }, []);

  return (
    <Widget className="camera">
      <div className="camera-frame">
        <video ref={video} muted autoPlay playsInline />
        {!live && <div className="camera-status">{status}</div>}
        {live && <span className="live-badge">LIVE</span>}
      </div>
    </Widget>
  );
}
