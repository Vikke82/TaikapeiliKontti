import { fmt, usePoll } from '../lib/api';
import { Widget } from './Widget';

interface Phase { name: string; watts: number; voltage: number | null }
interface EnergyData {
  watts: number | null;
  phases: Phase[];
  error: string | null;
  price_now: number | null;
  cost_per_hour_eur: number | null;
  today_eur: number;
}

export function Energy() {
  const { data, error, stale } = usePoll<EnergyData>('/energy', 5000);
  const kw = data?.watts !== null && data?.watts !== undefined ? data.watts / 1000 : null;
  return (
    <Widget title="Sähkönkulutus" className="energy" error={error} stale={stale} loading={!data}>
      {data && (
        <>
          <div><span className="big">{fmt.num(kw, 2)}</span> kW</div>
          {data.watts === null && data.error && <p className="error small">Mittari ei vastaa: {data.error}</p>}
          {data.phases.length > 1 && (
            <div className="phases muted">
              {data.phases.map(p => (
                <span key={p.name}>{p.name} {fmt.num(p.watts / 1000, 2)} kW</span>
              ))}
            </div>
          )}
          <table className="facts">
            <tbody>
              <tr><td>Nyt</td><td className="num">{fmt.num(data.cost_per_hour_eur, 2)} €/h</td></tr>
              <tr><td>Tänään</td><td className="num">{fmt.num(data.today_eur, 2)} €</td></tr>
            </tbody>
          </table>
          <p className="muted small">Arvio ilman perusmaksuja</p>
        </>
      )}
    </Widget>
  );
}
