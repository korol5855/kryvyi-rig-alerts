# DTEK Data API deployment

This service runs the upstream `antondziuin/power-outage-api` collector for
**DTEK Dnipro / Dnipropetrovsk region**. It is deliberately isolated from the
KR Alerts site, Telegram publisher and existing schedule-merging logic.

## Runtime

- The upstream source is pinned to commit `87e66214393c4ff17734d9eab0decbae94d620a5`.
- `DTEK_FETCHER=auto` tries the Chromium browser collector first and HTTP second.
- The upstream Ukrainian proxy-pool scanner and browser proxy fallback are enabled. The loopback proxy target is an intentional fast-fail placeholder so the collector proceeds to validated pool candidates instead of waiting on an unreachable private-network address.
- A narrowly scoped patch makes the Chromium collector switch to the Ukrainian proxy pool when DTEK returns the known Incapsula/Imperva stub page (`ParseError`), not only when the TCP connection itself fails.
- DTEK polling starts immediately and repeats every 60 seconds.
- Only source `dtek-dnipro` is enabled in the API catalogue.
- `/health` is the service health endpoint.
- `/api/v1/today?source=dtek-dnipro` is the read-only schedule endpoint consumed by KR Alerts.
- KR Alerts still validates publication timestamps and all 18 queues before accepting a snapshot.

## Railway service settings

The service and volume are declared in the current Railway IaC file at
`.railway/railway.ts` (the old `railway.toml` format stopped being accepted
for new services on 2027-01-01). Install the pinned authoring dependencies with
`npm install`, then use Railway CLI `railway config plan` to preview the
service and persistent-volume changes before applying them. The IaC places the
service and its 1 GiB volume in `europe-west4`, mounts the volume at `/data`,
and schedules daily volume backups.

The GitHub source is the `main` branch so the deployed service builds the
merged deployment code. The Dockerfile path is
`deploy/power-outage-api/Dockerfile`.

Create a **persistent volume mounted at `/data`** before treating the service as
production-ready. SQLite databases, browser state, admin password and backups are
stored there. Do not use an ephemeral filesystem for `/data`.

Generate a public HTTPS domain for the service. The API container listens on
Railway's `PORT` and provides `GET /health`.

Select a Europe region as close to Ukraine as the hosting account offers. The
service does not hard-code or claim a Ukrainian egress IP; its upstream proxy
pool remains available to the collector. Actual DTEK access must be confirmed
from the running service logs and a complete 18-queue response.

## KR Alerts connection

Set the GitHub Actions variable `DTEK_DATA_API_BASE_URL` to the deployed
HTTPS origin (for example, `https://your-service-domain/`). No service token
is required for the read-only public endpoint. The current KR Alerts collector
will then request `/api/v1/today?source=dtek-dnipro`.

Keep existing Svitlo and other sources enabled as fallbacks until the API has
returned a fresh, complete 18-queue snapshot and KR Alerts has accepted it.
