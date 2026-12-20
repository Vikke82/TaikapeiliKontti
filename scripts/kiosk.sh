#!/usr/bin/env bash
# Avaa taikapeilin Chromiumissa koko näytön tilassa ja käynnistää selaimen
# uudelleen, jos se sulkeutuu. Käynnistyy työpöydän automaattikäynnistyksestä
# (~/.config/autostart/taikapeili.desktop), jonka install.sh luo.
set -u
DIR="$(cd "$(dirname "$0")/.." && pwd)"
TAIKAPEILI_URL="http://localhost:8080"
# shellcheck source=/dev/null
[[ -f "$DIR/kiosk.conf" ]] && source "$DIR/kiosk.conf"
BASE="${TAIKAPEILI_URL%/}"

BROWSER="$(command -v chromium-browser || command -v chromium)" || { echo "Chromium puuttuu"; exit 1; }

# Odota palvelinta (enintään 5 min), ettei näytölle jää virhesivu
for _ in $(seq 1 150); do
  curl -fs -o /dev/null --max-time 2 "$BASE/api/health" && break
  sleep 2
done

# Chromium ei saa näyttää "palauta istunto" -kuplaa sähkökatkon jälkeen
PREFS="$HOME/.config/chromium/Default/Preferences"
[[ -f "$PREFS" ]] && sed -i 's/"exited_cleanly":false/"exited_cleanly":true/; s/"exit_type":"[^"]*"/"exit_type":"Normal"/' "$PREFS"

while true; do
  "$BROWSER" --kiosk "$BASE/?kiosk=1" \
    --noerrdialogs --disable-infobars --no-first-run \
    --disable-session-crashed-bubble --disable-features=Translate \
    --autoplay-policy=no-user-gesture-required \
    --check-for-update-interval=31536000 --password-store=basic \
    --ozone-platform-hint=auto \
    --disable-gpu  # GPU-kiihdytys antaa osalla Pi-malleista pelkän valkoisen ruudun
  sleep 5
done
