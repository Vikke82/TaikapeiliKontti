import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import './styles.css';

// Kioskitilassa (?kiosk=1) piilotetaan hiiren osoitin.
if (new URLSearchParams(window.location.search).has('kiosk')) {
  document.body.classList.add('kiosk');
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
