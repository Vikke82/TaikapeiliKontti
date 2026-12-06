import { fmt, usePoll } from '../lib/api';
import { Widget } from './Widget';

interface CalEvent { title: string; location: string | null; start: string; end: string; all_day: boolean }

function dayLabel(date: Date): string {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const day = new Date(date);
  day.setHours(0, 0, 0, 0);
  const diff = Math.round((day.getTime() - today.getTime()) / 86_400_000);
  if (diff <= 0) return 'Tänään';
  if (diff === 1) return 'Huomenna';
  return date.toLocaleDateString('fi-FI', { weekday: 'long', day: 'numeric', month: 'numeric' });
}

export function Calendar() {
  const { data, error, stale } = usePoll<CalEvent[]>('/calendar', 5 * 60_000);
  const groups = new Map<string, CalEvent[]>();
  for (const event of data ?? []) {
    const label = dayLabel(new Date(event.start));
    groups.set(label, [...(groups.get(label) ?? []), event]);
  }
  return (
    <Widget title="Kalenteri" className="calendar" error={error} stale={stale} loading={!data}>
      {data && data.length === 0 && <p className="muted">Ei tulevia tapahtumia</p>}
      {[...groups].map(([label, events]) => (
        <div key={label} className="cal-day">
          <h3 className="capitalize">{label}</h3>
          {events.map((e, i) => (
            <div key={i} className="cal-event">
              <span className="cal-time">{e.all_day ? 'koko pv' : fmt.time(new Date(e.start))}</span>
              <span>{e.title}{e.location && <span className="muted"> · {e.location}</span>}</span>
            </div>
          ))}
        </div>
      ))}
    </Widget>
  );
}
