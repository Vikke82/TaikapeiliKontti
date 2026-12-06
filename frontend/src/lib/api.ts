import { useEffect, useRef, useState } from 'react';

// Käyttöliittymä ja rajapinta tulevat samasta osoitteesta, joten polku on aina suhteellinen.
// Laitteiden IP-osoitteilla ei ole frontendille merkitystä.
export async function api<T>(path: string, init?: RequestInit, timeoutMs = 15000): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`/api${path}`, { ...init, signal: controller.signal, cache: 'no-store' });
    const body = await response.json().catch(() => null);
    if (!response.ok) throw new Error(body?.error ?? `HTTP ${response.status}`);
    return body as T;
  } finally {
    clearTimeout(timer);
  }
}

export interface Poll<T> {
  data: T | null;
  error: string | null;
  /** Viimeisin onnistunut haku epäonnistui: näytetään vanhaa dataa himmennettynä. */
  stale: boolean;
  refresh: () => void;
}

/**
 * Hakee datan säännöllisesti. Epäonnistunut haku EI tyhjennä vanhaa dataa,
 * joten näkymä ei välky verkkokatkoissa.
 */
export function usePoll<T>(path: string, intervalMs: number): Poll<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const busy = useRef(false);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      if (busy.current) return;
      busy.current = true;
      try {
        const result = await api<T>(path);
        if (!cancelled) {
          setData(result);
          setError(null);
        }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      } finally {
        busy.current = false;
      }
    };
    void load();
    const timer = setInterval(load, intervalMs);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [path, intervalMs, tick]);

  return { data, error, stale: Boolean(error && data), refresh: () => setTick(t => t + 1) };
}

export function useNow(intervalMs = 1000): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), intervalMs);
    return () => clearInterval(timer);
  }, [intervalMs]);
  return now;
}

export const fmt = {
  time: (d: Date) => d.toLocaleTimeString('fi-FI', { hour: '2-digit', minute: '2-digit' }),
  num: (v: number | null | undefined, digits = 1) =>
    v === null || v === undefined || Number.isNaN(v) ? '–' : v.toLocaleString('fi-FI', {
      minimumFractionDigits: digits, maximumFractionDigits: digits,
    }),
};
