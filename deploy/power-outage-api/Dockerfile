# The upstream API pins the browser protocol to Playwright 1.64 / Chromium
# headless-shell revision 1248. Keep these versions aligned.
FROM rust:1.100.0-bookworm AS builder

ARG POWER_OUTAGE_API_REF=87e66214393c4ff17734d9eab0decbae94d620a5

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git build-essential pkg-config libssl-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY deploy/power-outage-api/patches/dtek-stub-proxy-fallback.patch /tmp/dtek-stub-proxy-fallback.patch
RUN git clone https://github.com/antondziuin/power-outage-api.git /build/power-outage-api \
    && git -C /build/power-outage-api checkout --detach "${POWER_OUTAGE_API_REF}" \
    && git -C /build/power-outage-api apply /tmp/dtek-stub-proxy-fallback.patch

WORKDIR /build/power-outage-api
RUN cargo build --locked --release --package dtek-data-api

# The Playwright image includes the exact Chromium headless-shell revision the
# pinned upstream CDP driver resolves, plus its shared Linux libraries.
FROM mcr.microsoft.com/playwright:v1.64.0-noble

WORKDIR /opt/power-outage-api
COPY --from=builder /build/power-outage-api/target/release/dtek-data-api /opt/power-outage-api/bin/dtek-data-api
COPY --from=builder /build/power-outage-api/web /opt/power-outage-api/web
COPY deploy/power-outage-api/sources.json /opt/power-outage-api/sources.json
COPY deploy/power-outage-api/start.sh /opt/power-outage-api/start.sh

RUN chmod 0755 /opt/power-outage-api/start.sh /opt/power-outage-api/bin/dtek-data-api

ENV POWER_API_HOST=0.0.0.0 \
    POWER_WEB_ROOT=/opt/power-outage-api \
    POWER_DEFAULT_SOURCE=dtek-dnipro \
    POWER_OUTBOUND=any \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    DTEK_SOURCE_URL=https://www.dtek-dnem.com.ua/ua/shutdowns \
    DTEK_FETCHER=auto \
    DTEK_POLL_ON_STARTUP=1 \
    DTEK_POLL_INTERVAL=60 \
    POWER_ADDRESS_POLL_INTERVAL=300 \
    POWER_STREET_SWEEP_ENABLED=0 \
    POWER_ADDRESS_SUBSCRIPTIONS_ONLY=1 \
    POWER_REGIONAL_CATALOG_INTERVAL=86400 \
    POWER_GROUP_LOOKUP_ENABLED=1 \
    POWER_BACKUP_INTERVAL_HOURS=24 \
    KD_ENABLED=0 \
    YASNO_ENABLED=0 \
    PROXY_ENABLED=1 \
    PROXY_HOST=127.0.0.1 \
    PROXY_PORT=9 \
    PROXY_TYPE=http \
    PROXY_CONNECT_TIMEOUT=2 \
    PROXY_READ_TIMEOUT=10 \
    PROXY_WRITE_TIMEOUT=10 \
    POWER_MQTT_HOST= \
    TELEGRAM_BOT_TOKEN= \
    POWER_WORKERS_ENABLED=0

EXPOSE 8080
CMD ["/opt/power-outage-api/start.sh"]
