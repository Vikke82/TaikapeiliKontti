import type { ReactNode } from 'react';

interface Props {
  title?: string;
  className?: string;
  error?: string | null;
  stale?: boolean;
  loading?: boolean;
  children?: ReactNode;
}

/** Yhteinen kehys: otsikko, virheilmoitus ja vanhentuneen datan himmennys. */
export function Widget({ title, className = '', error, stale, loading, children }: Props) {
  return (
    <section className={`widget ${className} ${stale ? 'stale' : ''}`}>
      {title && <h2>{title}</h2>}
      {loading && !error && <p className="muted">Ladataan…</p>}
      {error && !stale && <p className="error">{error}</p>}
      {children}
      {stale && <p className="stale-note">Ei yhteyttä – näytetään viimeisin tieto</p>}
    </section>
  );
}
