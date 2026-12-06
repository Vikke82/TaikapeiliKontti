import { useEffect, useState } from 'react';
import { usePoll } from '../lib/api';
import { Widget } from './Widget';

interface Line { text: string; color: string | null }
interface Page { number: string; name: string; time: string; subpages: Line[][] }

const ROTATE_MS = 15_000;

/** Ylen teksti-tv: sivut ja alasivut vaihtuvat 15 s välein. */
export function News() {
  const { data, error, stale } = usePoll<Page[]>('/news', 5 * 60_000);
  const [step, setStep] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setStep(s => s + 1), ROTATE_MS);
    return () => clearInterval(timer);
  }, []);

  const views = (data ?? []).flatMap(page =>
    page.subpages.map((lines, i) => ({ page, lines, sub: i + 1, count: page.subpages.length })));
  const view = views.length ? views[step % views.length] : null;

  return (
    <Widget className="news" error={error} stale={stale} loading={!data}>
      {data && !view && <p className="muted">Ei uutisia</p>}
      {view && (
        <>
          <div className="tt-header">
            <span>{view.page.number} {view.page.name}</span>
            {view.count > 1 && <span>{view.sub}/{view.count}</span>}
          </div>
          <pre className="teletext">
            {view.lines.map((line, i) => (
              <div key={i} className={line.color ? `tt-${line.color}` : undefined}>{line.text || ' '}</div>
            ))}
          </pre>
          <div className="tt-footer">Yle Teksti-TV</div>
        </>
      )}
    </Widget>
  );
}
