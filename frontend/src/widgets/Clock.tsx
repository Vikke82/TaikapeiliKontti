import { useNow } from '../lib/api';

export function Clock() {
  const now = useNow(1000);
  const time = now.toLocaleTimeString('fi-FI', { hour: '2-digit', minute: '2-digit' });
  const seconds = String(now.getSeconds()).padStart(2, '0');
  const weekday = now.toLocaleDateString('fi-FI', { weekday: 'long' });
  const date = now.toLocaleDateString('fi-FI', { day: 'numeric', month: 'long', year: 'numeric' });
  return (
    <section className="widget clock">
      <div className="clock-time">
        {time}
        <span className="clock-seconds">{seconds}</span>
      </div>
      <div className="clock-date">
        <span className="capitalize">{weekday}</span> {date}
      </div>
    </section>
  );
}
