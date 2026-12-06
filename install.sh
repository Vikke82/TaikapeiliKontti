#!/usr/bin/env bash
# Taikapeilin asennus Raspberry Pille (Raspberry Pi OS 64-bit, Bookworm tai uudempi).
#
#   curl -fsSL https://raw.githubusercontent.com/Vikke82/TaikapeiliKontti/main/install.sh | sudo bash
#
# Skripti kysyy, mitkä ominaisuudet otetaan käyttöön, kirjoittaa asetukset
# tiedostoon /opt/taikapeili/.env ja käynnistää kontit. Sen voi ajaa uudelleen
# milloin tahansa (komento: taikapeili config); aiemmat vastaukset ovat oletuksina.
set -euo pipefail

REPO_URL="${TAIKAPEILI_REPO:-https://github.com/Vikke82/TaikapeiliKontti.git}"
BRANCH="${TAIKAPEILI_BRANCH:-main}"
INSTALL_DIR="${TAIKAPEILI_DIR:-/opt/taikapeili}"
ENV_FILE="$INSTALL_DIR/.env"
TITLE="Taikapeili"

die() { echo "VIRHE: $*" >&2; exit 1; }
info() { echo -e "\e[1;32m==>\e[0m $*"; }

[[ $EUID -eq 0 ]] || die "Aja pääkäyttäjänä: curl -fsSL .../install.sh | sudo bash"
[[ -e /dev/tty ]] || die "Asennus tarvitsee päätteen (aja SSH:lla tai Pin omassa päätteessä)"

# Työpöytäkäyttäjä, jolle kioskiselain asennetaan
DESKTOP_USER="${TAIKAPEILI_USER:-${SUDO_USER:-}}"
if [[ -z "$DESKTOP_USER" || "$DESKTOP_USER" == root ]]; then
  DESKTOP_USER="$(getent passwd 1000 | cut -d: -f1 || true)"
fi

# --- whiptail-apurit (lukevat päätteeltä myös silloin, kun skripti tulee putkesta) ----
wt() { whiptail --backtitle "$TITLE" "$@" 3>&1 1>&2 2>&3 </dev/tty; }
ask() { wt --title "$1" --inputbox "$2" 12 78 "${3:-}"; }
ask_secret() { wt --title "$1" --passwordbox "$2" 10 78 "${3:-}"; }
yesno() { whiptail --backtitle "$TITLE" --title "$1" --yesno "$2" 12 78 </dev/tty; }
msg() { whiptail --backtitle "$TITLE" --title "$1" --msgbox "$2" 16 78 </dev/tty; }

# --- .env: aiemmat arvot oletuksiksi, kirjoitus yksinkertaisin lainausmerkein ----
declare -A CFG=()
load_env() {
  [[ -f "$1" ]] || return 0
  while IFS= read -r line; do
    [[ "$line" =~ ^([A-Z0-9_]+)=(.*)$ ]] || continue
    local key="${BASH_REMATCH[1]}" value="${BASH_REMATCH[2]}"
    value="${value#\'}"; value="${value%\'}"
    CFG[$key]="$value"
  done < "$1"
}
get() { echo "${CFG[$1]:-${2:-}}"; }
set_cfg() {
  [[ "$2" != *"'"* ]] || die "Arvo ($1) ei saa sisältää heittomerkkiä '"
  CFG[$1]="$2"
}
has_feature() { [[ ",${CFG[FEATURES]:-}," == *",$1,"* ]]; }

write_env() {
  local tmp; tmp="$(mktemp)"
  {
    echo "# Taikapeilin asetukset. Muokkaa: taikapeili config (tai käsin + taikapeili restart)"
    echo "# Kirjoitettu $(date '+%Y-%m-%d %H:%M')"
    for key in $(printf '%s\n' "${!CFG[@]}" | sort); do
      echo "$key='${CFG[$key]}'"
    done
  } > "$tmp"
  install -m 600 "$tmp" "$ENV_FILE"
  rm -f "$tmp"
}

# --- järjestelmä ---------------------------------------------------------------
install_packages() {
  info "Asennetaan tarvittavat paketit"
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq whiptail git curl ca-certificates \
    avahi-daemon avahi-utils iputils-ping >/dev/null
  systemctl enable --now avahi-daemon >/dev/null 2>&1 || true
}

install_docker() {
  if command -v docker >/dev/null && docker compose version >/dev/null 2>&1; then
    return
  fi
  info "Asennetaan Docker (get.docker.com)"
  local script; script="$(mktemp)"
  curl -fsSL https://get.docker.com -o "$script"
  sh "$script"
  rm -f "$script"
  systemctl enable --now docker
  [[ -n "$DESKTOP_USER" ]] && usermod -aG docker "$DESKTOP_USER" || true
}

fetch_source() {
  if [[ -d "$INSTALL_DIR/.git" ]]; then
    info "Päivitetään lähdekoodi ($INSTALL_DIR)"
    git -C "$INSTALL_DIR" pull --ff-only -q || echo "Huom: git pull epäonnistui, jatketaan nykyisellä versiolla"
  else
    info "Ladataan Taikapeili kansioon $INSTALL_DIR"
    git clone -q --branch "$BRANCH" "$REPO_URL" "$INSTALL_DIR"
  fi
  mkdir -p "$INSTALL_DIR/data"
}

# --- laitehaku -----------------------------------------------------------------
# Shellyt mDNS-palvelusta _shelly._tcp. Tulostaa rivit "id ip nimi".
find_shellys() {
  timeout 6 avahi-browse -rtp _shelly._tcp 2>/dev/null \
    | awk -F';' '$1=="=" && $3=="IPv4" { split($4, a, "-"); id=tolower(a[length(a)]); print id, $8, $4 }' \
    | sort -u
}

choose_shelly() {  # $1 otsikko, $2 nykyinen ID
  local title="$1" current="$2" lines=() options=()
  mapfile -t lines < <(find_shellys)
  for line in "${lines[@]}"; do
    read -r id ip name <<<"$line"
    options+=("$id" "$name ($ip)")
  done
  options+=("muu" "Anna ID tai osoite käsin")
  local choice
  choice="$(wt --title "$title" --default-item "${current:-muu}" --menu \
    "Valitse Shelly. Laite tunnistetaan ID:stä, joten IP-osoitteen vaihtuminen ei haittaa." \
    18 78 8 "${options[@]}")" || return 1
  if [[ "$choice" == muu ]]; then
    choice="$(ask "$title" "Shellyn ID (esim. ac15187be8f0), nimi (shellypro3em-xxxx.local) tai IP:" "$current")"
  fi
  echo "$choice"
}

mac_of() {  # IP tai nimi -> MAC ARP-taulusta
  local ip="$1"
  [[ "$ip" =~ ^[0-9.]+$ ]] || ip="$(getent ahostsv4 "$1" | awk 'NR==1 {print $1}')"
  [[ -n "$ip" ]] || return 0
  ping -c 1 -W 1 "$ip" >/dev/null 2>&1 || true
  ip neigh show "$ip" 2>/dev/null | awk '/lladdr/ {print $5; exit}'
}

# --- kysymykset ---------------------------------------------------------------
configure_weather() {
  set_cfg WEATHER_API_KEY "$(ask "Sää" "OpenWeatherMap API-avain (ilmainen: openweathermap.org/api):" "$(get WEATHER_API_KEY)")"
  set_cfg WEATHER_CITY "$(ask "Sää" "Paikkakunta:" "$(get WEATHER_CITY Oulu)")"
}

configure_calendar() {
  set_cfg CALENDAR_ICS_URLS "$(ask "Kalenteri" \
"iCal-osoite (useampi pilkulla erotettuna).

Google: Kalenterin asetukset -> Integroi kalenteri -> Salainen osoite iCal-muodossa" \
    "$(get CALENDAR_ICS_URLS)")"
}

configure_news() {
  set_cfg TELETEXT_PAGES "$(ask "Uutiset (teksti-tv)" \
    "Näytettävät teksti-tv-sivut (102 kotimaa, 130 ulkomaat, 160 talous, 201 urheilu, 400 sää):" \
    "$(get TELETEXT_PAGES 102,130,160,201)")"
}

configure_prices() {
  set_cfg ELECTRICITY_TRANSFER_DAY "$(ask "Sähkön hinta" "Siirtomaksu päivällä, snt/kWh ALV 0 % (0 jos ei tiedossa):" "$(get ELECTRICITY_TRANSFER_DAY 0)")"
  set_cfg ELECTRICITY_TRANSFER_NIGHT "$(ask "Sähkön hinta" "Siirtomaksu yöllä, snt/kWh ALV 0 % (sama kuin päivä, jos ei yösiirtoa):" "$(get ELECTRICITY_TRANSFER_NIGHT "$(get ELECTRICITY_TRANSFER_DAY 0)")")"
  set_cfg ELECTRICITY_MARGIN "$(ask "Sähkön hinta" "Sähkönmyyjän marginaali, snt/kWh ALV 0 %:" "$(get ELECTRICITY_MARGIN 0)")"
}

set_shelly() {  # $1 etuliite (SHELLY / HEATING_SHELLY), $2 valinta: ID, nimi tai IP
  if [[ "$2" =~ ^[0-9.]+$ || "$2" == *.* ]]; then
    set_cfg "$1_HOST" "$2"; set_cfg "$1_ID" ""
    set_cfg "$1_MAC" "$(mac_of "$2")"
  else
    set_cfg "$1_ID" "$2"; set_cfg "$1_HOST" ""; set_cfg "$1_MAC" ""
  fi
}

configure_energy() {
  local id; id="$(choose_shelly "Sähkönkulutus" "$(get SHELLY_ID "$(get SHELLY_HOST)")")" || return
  set_shelly SHELLY "$id"
}

configure_heating() {
  if has_feature energy && yesno "Lämmitys" "Ohjataanko lämmitystä samalla Shellyllä kuin sähkönkulutusta mitataan?"; then
    set_cfg HEATING_SHELLY_ID ""; set_cfg HEATING_SHELLY_HOST ""; set_cfg HEATING_SHELLY_MAC ""
  else
    local id; id="$(choose_shelly "Lämmityksen rele" "$(get HEATING_SHELLY_ID "$(get HEATING_SHELLY_HOST)")")" || return
    set_shelly HEATING_SHELLY "$id"
  fi
  set_cfg HEATING_SWITCH_ID "$(ask "Lämmitys" "Releen numero (Pro 3EM + Switch Add-on: 100, Plus 1: 0):" "$(get HEATING_SWITCH_ID 0)")"
  if yesno "Lämmitys" "Katkaiseeko rele lämmityksen? (rele päällä = lämmitys POIS)

Valitse Kyllä, jos rele ohjaa esim. sähkölämmityksen estotuloa."; then
    set_cfg HEATING_RELAY_INVERTED true
  else
    set_cfg HEATING_RELAY_INVERTED false
  fi
  set_cfg HEATING_HOURS_BY_TEMP "$(ask "Lämmitys" \
"Lämmitystunnit vuorokaudessa ulkolämpötilan mukaan (°C:tunnit).
Lämmitys on päällä vain päivän halvimpien varttien aikana." \
    "$(get HEATING_HOURS_BY_TEMP "-20:7,-15:6,0:3,5:2,10:1")")"
  set_cfg HEATING_FALLBACK_HOURS "$(ask "Lämmitys" "Tunnit vuorokaudessa, jos sääennustetta ei saada:" "$(get HEATING_FALLBACK_HOURS 3)")"
}

configure_camera() {
  local source
  source="$(wt --title "Kamera" --default-item "$(get CAMERA_SOURCE rtsp)" --menu "Kameran tyyppi:" 14 78 3 \
    rtsp "Verkkokamera (RTSP)" usb "USB-webkamera tähän Pihin" test "Testikuva (asennuksen tarkistus)")" || return
  set_cfg CAMERA_SOURCE "$source"
  set_cfg CAMERA_DEVICE ""
  case "$source" in
    usb)
      set_cfg CAMERA_DEVICE "$(ask "Kamera" "USB-kameran laite:" "$(get CAMERA_DEVICE /dev/video0)")" ;;
    rtsp)
      local host path
      host="$(ask "Kamera" "Kameran IP-osoite tai nimi (nykyinen osoite riittää, MAC haetaan automaattisesti):" "$(get CAMERA_HOST)")"
      set_cfg CAMERA_HOST "$host"
      local mac; mac="$(mac_of "$host")"
      set_cfg CAMERA_MAC "${mac:-$(get CAMERA_MAC)}"
      set_cfg CAMERA_USER "$(ask "Kamera" "Käyttäjätunnus:" "$(get CAMERA_USER admin)")"
      set_cfg CAMERA_PASSWORD "$(ask_secret "Kamera" "Salasana:" "$(get CAMERA_PASSWORD)")"
      path="$(wt --title "Kamera" --menu "Kameramalli (määrää RTSP-polun). Peiliin riittää kevyt alavirta." 16 78 6 \
        dahua "Dahua / IPC365 / Imou" \
        hikvision "Hikvision / Annke" \
        reolink "Reolink" \
        tapo "TP-Link Tapo" \
        muu "Anna polku käsin")" || return
      case "$path" in
        dahua) set_cfg CAMERA_RTSP_PATH "/cam/realmonitor?channel=1&subtype=1" ;;
        hikvision) set_cfg CAMERA_RTSP_PATH "/Streaming/Channels/102" ;;
        reolink) set_cfg CAMERA_RTSP_PATH "/h264Preview_01_sub" ;;
        tapo) set_cfg CAMERA_RTSP_PATH "/stream2" ;;
        *) set_cfg CAMERA_RTSP_PATH "$(ask "Kamera" "RTSP-polku:" "$(get CAMERA_RTSP_PATH /)")" ;;
      esac ;;
  esac
}

choose_features() {
  local selected=() f
  local -A labels=(
    [weather]="Sää (OpenWeatherMap)"
    [calendar]="Kalenteri (Google/Outlook/iCloud iCal)"
    [news]="Uutiset (Ylen teksti-tv)"
    [prices]="Pörssisähkön hinta"
    [energy]="Sähkönkulutus (Shelly-mittari)"
    [heating]="Lämmitysohjaus halvimmille tunneille (Shelly-rele)"
    [camera]="Kamera (verkko- tai USB-kamera)"
  )
  local items=()
  for f in weather calendar news prices energy heating camera; do
    local state=OFF
    if [[ -z "${CFG[FEATURES]+x}" ]]; then
      [[ "$f" =~ ^(weather|calendar|news|prices)$ ]] && state=ON
    elif has_feature "$f"; then
      state=ON
    fi
    items+=("$f" "${labels[$f]}" "$state")
  done
  local result
  result="$(wt --title "Ominaisuudet" --separate-output --checklist \
    "Valitse välilyönnillä, mitä peilissä näytetään. Kello ja päivämäärä näkyvät aina." \
    18 78 7 "${items[@]}")" || die "Asennus keskeytettiin"
  mapfile -t selected <<<"$result"
  CFG[FEATURES]="$(IFS=,; echo "${selected[*]}")"
}

# --- kioski -----------------------------------------------------------------
setup_kiosk() {
  local url="$1"
  [[ -n "$DESKTOP_USER" ]] || { echo "Ei työpöytäkäyttäjää, kioskia ei asenneta"; return; }
  local home; home="$(getent passwd "$DESKTOP_USER" | cut -d: -f6)"
  info "Asetetaan kioskiselain käynnistymään käyttäjälle $DESKTOP_USER"
  if ! command -v chromium-browser >/dev/null && ! command -v chromium >/dev/null; then
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq chromium >/dev/null 2>&1 \
      || DEBIAN_FRONTEND=noninteractive apt-get install -y -qq chromium-browser >/dev/null
  fi
  echo "TAIKAPEILI_URL='$url'" > "$INSTALL_DIR/kiosk.conf"
  install -d -o "$DESKTOP_USER" -g "$DESKTOP_USER" "$home/.config/autostart"
  cat > "$home/.config/autostart/taikapeili.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Taikapeili
Exec=$INSTALL_DIR/scripts/kiosk.sh
X-GNOME-Autostart-enabled=true
EOF
  chown "$DESKTOP_USER:" "$home/.config/autostart/taikapeili.desktop"
  if command -v raspi-config >/dev/null; then
    raspi-config nonint do_blanking 1 || true   # näyttö ei sammu
    raspi-config nonint do_boot_behaviour B4 || true  # automaattinen kirjautuminen työpöydälle
  fi
}

install_cli() {
  chmod +x "$INSTALL_DIR/scripts/taikapeili" "$INSTALL_DIR/scripts/kiosk.sh" "$INSTALL_DIR/install.sh"
  ln -sf "$INSTALL_DIR/scripts/taikapeili" /usr/local/bin/taikapeili
}

start_containers() {
  cd "$INSTALL_DIR"
  info "Haetaan valmis image"
  if ! docker compose pull --quiet 2>/dev/null; then
    info "Valmista imagea ei saatu, buildataan paikallisesti (Pi 5: n. 5-10 min)"
    docker compose build
  fi
  docker compose up -d --remove-orphans
}

wait_healthy() {
  local url="$1"
  for _ in $(seq 1 60); do
    curl -fs -o /dev/null "$url/api/health" && return 0
    sleep 2
  done
  return 1
}

# --- pääohjelma ---------------------------------------------------------------
main() {
  install_packages
  load_env "$ENV_FILE"

  local mode
  mode="$(wt --title "$TITLE" --menu "Mitä tähän laitteeseen asennetaan?" 14 78 2 \
    koko "Koko taikapeili (palvelin + näyttö)" \
    naytto "Vain näyttö: toisessa koneessa ajettava taikapeili")" || die "Asennus keskeytettiin"

  if [[ "$mode" == naytto ]]; then
    local url previous
    previous="$(sed -n "s/^TAIKAPEILI_URL='\\(.*\\)'$/\\1/p" "$INSTALL_DIR/kiosk.conf" 2>/dev/null || true)"
    url="$(ask "Näyttö" "Taikapeilin osoite:" "${previous:-http://palvelin.local:8080}")"
    fetch_source
    setup_kiosk "$url"
    install_cli
    msg "Valmis" "Näyttö avaa osoitteen $url seuraavalla kirjautumisella.\n\nKäynnistä Pi uudelleen: sudo reboot"
    return
  fi

  install_docker
  fetch_source
  load_env "$ENV_FILE"
  choose_features

  has_feature weather && configure_weather
  has_feature calendar && configure_calendar
  has_feature news && configure_news
  { has_feature prices || has_feature energy || has_feature heating; } && configure_prices
  has_feature energy && configure_energy
  has_feature heating && configure_heating
  has_feature camera && configure_camera

  if has_feature camera; then set_cfg COMPOSE_PROFILES camera; else set_cfg COMPOSE_PROFILES ""; fi
  set_cfg TZ "$(get TZ "$(cat /etc/timezone 2>/dev/null || echo Europe/Helsinki)")"
  set_cfg TAIKAPEILI_PORT "$(get TAIKAPEILI_PORT 8080)"
  write_env

  start_containers
  local url
  url="http://localhost:$(get TAIKAPEILI_PORT 8080)"
  install_cli
  if [[ -n "$DESKTOP_USER" ]] && yesno "Näyttö" "Avataanko taikapeili koko näytön tilassa aina, kun Pi käynnistyy?"; then
    setup_kiosk "$url"
  fi

  if wait_healthy "$url"; then
    msg "Valmis" "Taikapeili on käynnissä: http://$(hostname).local:$(get TAIKAPEILI_PORT 8080)

Hyödyllisiä komentoja:
  taikapeili status    tila ja laitteet
  taikapeili logs      lokit
  taikapeili config    muuta asetuksia
  taikapeili update    päivitä uusimpaan versioon"
  else
    msg "Tarkista" "Palvelu ei vastannut vielä. Katso lokit: taikapeili logs"
  fi
}

main "$@"
