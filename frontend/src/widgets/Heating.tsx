import { useState } from 'react';
import { api, fmt, usePoll } from '../lib/api';
import { Widget } from './Widget';

interface HeatingData {
  mode: 'auto' | 'manual';
  heating_on: boolean | null;
  should_heat: boolean;
  today: { hours: number; outdoor_mean: number | null; source: string } | null;
  error: string | null;
}

export function Heating() {
  const poll = usePoll<HeatingData>('/heating', 30_000);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const data = poll.data;

  const send = async (mode: 'auto' | 'manual', heatingOn?: boolean) => {
    setBusy(true);
    setActionError(null);
    try {
      await api('/heating', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode, heating_on: heatingOn }),
      }, 20_000);
      poll.refresh();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const on = data?.heating_on;
  return (
    <Widget title="Lämmitys" className="heating" error={poll.error} stale={poll.stale} loading={!data}>
      {data && (
        <>
          <div className={`heating-state ${on ? 'on' : 'off'}`}>
            {on === null ? 'Tila tuntematon' : on ? '🔥 Päällä' : 'Pois'}
            <span className="muted small"> · {data.mode === 'auto' ? 'automaatti' : 'käsiohjaus'}</span>
          </div>
          {data.today && (
            <p className="muted small">
              Tänään {fmt.num(data.today.hours, 2)} h halvimpina vartteina ({data.today.source})
            </p>
          )}
          {(data.error || actionError) && <p className="error small">{actionError ?? data.error}</p>}
          <div className="buttons">
            <button disabled={busy} className={data.mode === 'auto' ? 'active' : ''}
              onClick={() => send('auto')}>Auto</button>
            <button disabled={busy} className={data.mode === 'manual' && on ? 'active' : ''}
              onClick={() => send('manual', true)}>Päälle</button>
            <button disabled={busy} className={data.mode === 'manual' && on === false ? 'active' : ''}
              onClick={() => send('manual', false)}>Pois</button>
          </div>
        </>
      )}
    </Widget>
  );
}
