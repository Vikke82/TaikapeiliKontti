import { fmt, useNow, usePoll } from '../lib/api';
import { Widget } from './Widget';

interface Price { start: string; end: string; total: number; spot: number; heat: boolean }
interface HeatingDay { hours: number; outdoor_mean: number | null; source: string }
interface PriceData { now: number | null; prices: Price[]; heating_days: Record<string, HeatingDay> }

const W = 960;
const H = 260;
const PAD = { top: 16, right: 8, bottom: 30, left: 36 };

function color(value: number, low: number, high: number) {
  if (value <= low) return '#3ddc84';
  if (value >= high) return '#ff5c5c';
  return '#ffd24d';
}

export function Prices({ showHeating }: { showHeating: boolean }) {
  const { data, error, stale } = usePoll<PriceData>('/prices', 5 * 60_000);
  const now = useNow(60_000);
  const rows = data?.prices ?? [];

  const values = rows.map(p => p.total).sort((a, b) => a - b);
  const low = values[Math.floor(values.length / 3)] ?? 0;
  const high = values[Math.floor((values.length * 2) / 3)] ?? 0;
  const max = Math.max(5, ...rows.map(p => p.total));
  const min = Math.min(0, ...rows.map(p => p.total));
  const plotW = W - PAD.left - PAD.right;
  const plotH = H - PAD.top - PAD.bottom;
  const barW = rows.length ? plotW / rows.length : 0;
  const y = (v: number) => PAD.top + ((max - v) / (max - min)) * plotH;
  const nowIndex = rows.findIndex(p => new Date(p.start) <= now && now < new Date(p.end));
  const today = rows.filter(p => new Date(p.start).toDateString() === now.toDateString()).map(p => p.total);
  const todayHeat = data?.heating_days?.[now.toLocaleDateString('sv-SE')];

  return (
    <Widget title="Sähkön hinta" className="prices wide" error={error} stale={stale} loading={!data}>
      {data && rows.length === 0 && <p className="muted">Hintoja ei ole vielä haettu</p>}
      {data && rows.length > 0 && (
        <>
          <div className="price-summary">
            <div><span className="big">{fmt.num(data.now)}</span> snt/kWh nyt</div>
            {today.length > 0 && (
              <div className="muted">
                Tänään {fmt.num(Math.min(...today))} – {fmt.num(Math.max(...today))} snt/kWh
              </div>
            )}
            {showHeating && todayHeat && (
              <div className="muted">
                <span className="heat-key" /> Lämmitys {fmt.num(todayHeat.hours, 2)} h
                {todayHeat.outdoor_mean !== null && ` (ennuste ${fmt.num(todayHeat.outdoor_mean)}°C)`}
              </div>
            )}
          </div>
          <svg viewBox={`0 0 ${W} ${H}`} className="price-chart" role="img"
            aria-label="Sähkön hinta varttitunneittain">
            {[0, max / 2, max].map(v => (
              <g key={v}>
                <line x1={PAD.left} x2={W - PAD.right} y1={y(v)} y2={y(v)} className="grid" />
                <text x={PAD.left - 6} y={y(v) + 4} textAnchor="end" className="axis">{Math.round(v)}</text>
              </g>
            ))}
            {rows.map((p, i) => {
              const x = PAD.left + i * barW;
              const top = y(Math.max(0, p.total));
              const bottom = y(Math.min(0, p.total));
              const start = new Date(p.start);
              const label = start.getMinutes() === 0 && start.getHours() % 3 === 0;
              return (
                <g key={p.start}>
                  <rect x={x + 0.5} width={Math.max(1, barW - 1)} y={top} height={Math.max(1, bottom - top)}
                    fill={color(p.total, low, high)} opacity={i < nowIndex ? 0.35 : 0.9} />
                  {showHeating && p.heat && (
                    <rect x={x} width={barW} y={H - PAD.bottom + 3} height={6} className="heat" />
                  )}
                  {label && (
                    <text x={x} y={H - 6} className="axis">
                      {start.getHours() === 0 ? start.toLocaleDateString('fi-FI', { weekday: 'short' }) : start.getHours()}
                    </text>
                  )}
                </g>
              );
            })}
            {nowIndex >= 0 && (
              <line className="now" x1={PAD.left + (nowIndex + 0.5) * barW} x2={PAD.left + (nowIndex + 0.5) * barW}
                y1={PAD.top - 6} y2={H - PAD.bottom} />
            )}
          </svg>
        </>
      )}
    </Widget>
  );
}
