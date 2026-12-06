import { lazy, Suspense, useEffect, useRef, type ReactNode } from 'react';
import { usePoll } from './lib/api';
import { Calendar } from './widgets/Calendar';
import { Clock } from './widgets/Clock';
import { Energy } from './widgets/Energy';
import { Heating } from './widgets/Heating';
import { News } from './widgets/News';
import { Prices } from './widgets/Prices';
import { Weather } from './widgets/Weather';

// hls.js on iso: ladataan vain, jos kamera on käytössä.
const Camera = lazy(() => import('./widgets/Camera').then(m => ({ default: m.Camera })));

interface Config { version: string; features: string[] }
interface Health { status: string; version: string }

function Column({ children }: { children: ReactNode[] }) {
  const items = children.filter(Boolean);
  return items.length ? <div className="column">{items}</div> : null;
}

export default function App() {
  const config = usePoll<Config>('/config', 10 * 60_000);
  const health = usePoll<Health>('/health', 30_000);
  const firstVersion = useRef<string | null>(null);

  // Päivityksen jälkeen (uusi versio palvelimella) ladataan käyttöliittymä uudelleen.
  useEffect(() => {
    const version = health.data?.version;
    if (!version) return;
    if (firstVersion.current === null) firstVersion.current = version;
    else if (firstVersion.current !== version) window.location.reload();
  }, [health.data?.version]);

  if (!config.data) {
    return <div className="boot">{config.error ? `Palvelimeen ei saada yhteyttä (${config.error})` : 'Taikapeili käynnistyy…'}</div>;
  }
  const on = (feature: string) => config.data!.features.includes(feature);

  return (
    <main className="mirror">
      <span className={`connection ${health.error ? 'offline' : 'online'}`} title={health.error ?? 'Yhteys kunnossa'} />
      <Column>
        <Clock key="clock" />
        {on('weather') && <Weather key="weather" />}
        {on('calendar') && <Calendar key="calendar" />}
      </Column>
      <Column>
        {(on('prices') || on('heating')) && <Prices key="prices" showHeating={on('heating')} />}
        {(on('energy') || on('heating')) && (
          <div key="row" className="row">
            {on('energy') && <Energy />}
            {on('heating') && <Heating />}
          </div>
        )}
      </Column>
      <Column>
        {on('news') && <News key="news" />}
        {on('camera') && <Suspense key="camera" fallback={null}><Camera /></Suspense>}
      </Column>
    </main>
  );
}
