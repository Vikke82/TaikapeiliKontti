# syntax=docker/dockerfile:1
# Yksi image sisältää käyttöliittymän, rajapinnan ja kameran HLS-muuntimen.
# Buildataan arm64 (Raspberry Pi 4/5, 64-bit OS) ja amd64 (PC/palvelin).

# --- Käyttöliittymä: buildataan koneen omalla arkkitehtuurilla (nopea myös QEMU-ristikäännöksessä)
FROM --platform=$BUILDPLATFORM node:20-alpine AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- Ajoympäristö
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Europe/Helsinki \
    DATA_DIR=/data \
    STATIC_DIR=/app/static

# ffmpeg: kamera. libnss-mdns: .local-nimet hostin avahin kautta (/run/avahi-daemon liitetään konttiin).
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg libnss-mdns tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && sed -i 's/^hosts:.*/hosts: files mdns4_minimal [NOTFOUND=return] dns/' /etc/nsswitch.conf

WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY --from=frontend /src/dist ./static

ARG VERSION=dev
LABEL org.opencontainers.image.title="Taikapeili" \
      org.opencontainers.image.description="Taikapeili (magic mirror) Raspberry Pille" \
      org.opencontainers.image.version=$VERSION

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.getenv('TAIKAPEILI_PORT','8080'),timeout=4)"
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${TAIKAPEILI_PORT:-8080} --no-access-log"]
