import { fmt, usePoll } from '../lib/api';
import { Widget } from './Widget';

interface Day { date: string; min: number; max: number; icon: string; description: string }
interface WeatherData {
  city: string;
  temperature: number;
  feels_like: number | null;
  wind_speed: number | null;
  humidity: number | null;
  description: string;
  icon: string;
  sunrise: number | null;
  sunset: number | null;
  days: Day[];
}

const icon = (code: string) => `https://openweathermap.org/img/wn/${code}@2x.png`;
const clock = (unix: number | null) =>
  unix ? new Date(unix * 1000).toLocaleTimeString('fi-FI', { hour: '2-digit', minute: '2-digit' }) : '–';

export function Weather() {
  const { data, error, stale } = usePoll<WeatherData>('/weather', 10 * 60_000);
  const today = new Date().toLocaleDateString('sv-SE'); // paikallinen YYYY-MM-DD
  return (
    <Widget title={data?.city ?? 'Sää'} className="weather" error={error} stale={stale} loading={!data}>
      {data && (
        <>
          <div className="weather-now">
            <img src={icon(data.icon)} alt="" />
            <span className="big">{fmt.num(data.temperature)}°</span>
          </div>
          <p className="capitalize">{data.description}</p>
          <p className="muted">
            Tuntuu {fmt.num(data.feels_like, 0)}° · tuuli {fmt.num(data.wind_speed)} m/s ·
            ☀ {clock(data.sunrise)}–{clock(data.sunset)}
          </p>
          <table className="forecast">
            <tbody>
              {data.days.filter(d => d.date > today).slice(0, 5).map(d => (
                <tr key={d.date}>
                  <td className="capitalize">
                    {new Date(d.date).toLocaleDateString('fi-FI', { weekday: 'short' })}
                  </td>
                  <td><img src={icon(d.icon)} alt={d.description} /></td>
                  <td className="num">{fmt.num(d.max, 0)}°</td>
                  <td className="num muted">{fmt.num(d.min, 0)}°</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </Widget>
  );
}
