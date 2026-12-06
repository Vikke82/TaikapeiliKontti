# Taikapeili

Taikapeili (magic mirror) Raspberry Pille. Näytettävät tiedot valitaan
asennuksessa, joten sama paketti sopii kenelle tahansa:

| Ominaisuus | Lähde | Tarvitsee |
|---|---|---|
| Kello ja päivämäärä | – | aina päällä |
| Sää | OpenWeatherMap | ilmainen API-avain |
| Kalenteri | iCal-osoite (Google, Outlook, iCloud) | kalenterin salainen iCal-osoite |
| Uutiset | Ylen teksti-tv | – |
| Sähkön hinta | api.porssisahko.net | – |
| Sähkönkulutus | Shelly Gen2+ -mittari (Pro 3EM, Pro EM, Plus PM …) | Shelly kotiverkossa |
| Lämmitysohjaus | Shelly-rele, päivän halvimmat vartit | Shelly-rele |
| Kamera | RTSP-verkkokamera tai USB-webkamera | kamera |

## Asennus

Raspberry Pi 4 tai 5, Raspberry Pi OS (64-bit, Bookworm tai uudempi, työpöytäversio).
Aja Pin päätteessä tai SSH:lla:

```bash
curl -fsSL https://raw.githubusercontent.com/Vikke82/TaikapeiliKontti/main/install.sh | sudo bash
```

Asennusohjelma

1. asentaa Dockerin ja avahi-daemonin (mDNS),
2. kysyy, mitkä ominaisuudet otetaan käyttöön, ja niiden asetukset (etsii Shellyt verkosta itse),
3. kirjoittaa asetukset tiedostoon `/opt/taikapeili/.env`,
4. hakee valmiin imagen (`ghcr.io/vikke82/taikapeili`) tai buildaa sen, jos imagea ei saada,
5. asettaa Chromiumin avautumaan koko näytön tilassa, kun Pi käynnistyy.

Taikapeilin voi ajaa myös palvelimella ja Pi pelkkänä näyttönä: valitse
asennuksessa Pihin "Vain näyttö" ja palvelimelle "Koko taikapeili".

### Ylläpito

```
taikapeili status    konttien tila ja mistä laitteet löytyivät
taikapeili logs      lokit (taikapeili logs camera)
taikapeili config    muuta asetuksia (asennusohjelma uudelleen, vanhat arvot oletuksina)
taikapeili update    päivitä uusimpaan versioon (näyttö latautuu itse uudelleen)
taikapeili restart   käynnistä uudelleen .env-muutosten jälkeen
taikapeili backup    varmuuskopioi tietokanta
```

## Kun reititin vaihtaa IP-osoitteita

Laitteet tunnistetaan identiteetistä, ei IP-osoitteesta
([backend/app/discovery.py](backend/app/discovery.py)):

1. välimuisti → 2. asetettu osoite tai `.local`-nimi → 3. viimeksi toiminut osoite
→ 4. MAC-osoite ARP-taulusta → 5. lähiverkon skannaus (2–4 s, korkeintaan 2 min välein).

Jokainen ehdokas tarkistetaan ennen käyttöä: Shellyltä kysytään laite-ID ja
kamerasta tarkistetaan RTSP-portti, joten toiselle laitteelle annettu vanha
osoite ei kelpaa. Haku on kokonaan async-koodia, joten se ei koskaan jumita
näkymää. Lähiverkko päätellään koneen reititystaulusta (`NETWORK_CIDR` ohittaa).

Varminta on silti antaa laitteille kiinteä osoite (DHCP-varaus) reitittimen asetuksista.

Kontit ajetaan `network_mode: host` -tilassa ja hostin avahi liitetään konttiin,
jotta mDNS, ARP ja skannaus toimivat kontissa kuten koneella itsellään.

## Rakenne

```
backend/app/         FastAPI: /api/* ja valmis käyttöliittymä samasta osoitteesta
  config.py          kaikki asetukset ympäristömuuttujista (FEATURES-lista)
  discovery.py       laitteiden haku verkosta
  camera_hls.py      kamerakontti: RTSP/USB -> HLS (H.265 muunnetaan H.264:ksi)
  services/          sää, kalenteri, teksti-tv, hinnat, kulutus, lämmitys
frontend/src/        React + TypeScript, oma SVG-hintakaavio, hls.js vain kameralle
install.sh           interaktiivinen asennus (whiptail)
scripts/taikapeili   ylläpitokomento
scripts/kiosk.sh     Chromium koko näytölle, käynnistyy uudelleen jos sulkeutuu
docker-compose.yml   palvelu + kamera (profiili "camera")
```

Data: `/opt/taikapeili/data/taikapeili.db` (SQLite, WAL). Videopalat ovat
muistissa (tmpfs), eivät SD-kortilla. Yli 60 vrk vanha data poistetaan.

## Kehitys

```bash
# backend
cd backend && pip install -r requirements.txt pytest
DATA_DIR=/tmp/tp FEATURES=prices,news uvicorn app.main:app --reload --port 8080
python -m pytest -q

# frontend (välittää /api-kutsut porttiin 8080)
cd frontend && npm install && npm run dev
```

Image buildataan ja julkaistaan GitHub Actionsilla
([.github/workflows/image.yml](.github/workflows/image.yml)) arm64- ja
amd64-alustoille aina, kun `main` päivittyy tai tehdään tagi `v*`.
Ensimmäisen julkaisun jälkeen paketti pitää muuttaa julkiseksi
(GitHub → Packages → taikapeili → Package settings → Change visibility).

## Siirtyminen TaikaPeiliUusi-projektista

| Vanha (`backend-python/.env`) | Uusi |
|---|---|
| `SHELLY_HOST=SHELLYPRO3EM-…local` | `SHELLY_ID=ac15187be8f0` (tai sama nimi `SHELLY_HOST`:iin) |
| `HEATING_CONFIG['switch_id'] = 100` | `HEATING_SWITCH_ID=100` |
| käänteinen rele (switch ON = lämmitys pois) | `HEATING_RELAY_INVERTED=true` |
| `heating_hours_by_outdoor_temp` | `HEATING_HOURS_BY_TEMP=-20:7,-15:6,0:3,5:2,10:1,15:1` |
| `ELECTRICITY_TRANSFER_DAY_NET` / `_NIGHT_NET` | `ELECTRICITY_TRANSFER_DAY` / `_NIGHT` |
| `CAMERA_HOST`, `CAMERA_USERNAME`, `CAMERA_PASSWORD` | `CAMERA_HOST`, `CAMERA_USER`, `CAMERA_PASSWORD` |
| `CAMERA_HLS_RTSP_PATH` (substream) | `CAMERA_RTSP_PATH=/cam/realmonitor?channel=1&subtype=1` |
| Google-palvelutili (`GOOGLE_CALENDAR_*`) | `CALENDAR_ICS_URLS` (kalenterin salainen iCal-osoite) |
| uutiset paikallisella kielimallilla | Ylen teksti-tv (`TELETEXT_PAGES`) |

Lämpötila-anturi-Pi (raspberrypivarasto) ja 24 h -tallennus eivät ole mukana
jaettavassa versiossa: lämmitysohjaus ei käyttänyt antureita päätöksiin.

Vanha tietokanta ei siirry sellaisenaan (eri taulurakenne); hinnat haetaan
uudelleen automaattisesti ja kulutushistoria alkaa alusta.

## Turvallisuus

Rajapinnassa ei ole kirjautumista: kuka tahansa kotiverkossa voi ohjata
lämmitystä. Älä avaa porttia 8080 internetiin; etäkäyttöön sopii esim. VPN.
Salaisuudet ovat vain tiedostossa `/opt/taikapeili/.env` (oikeudet 600), ja
`.dockerignore` estää niiden päätymisen imageen.
