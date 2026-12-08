# SUT Smart Bus

SUT Smart Bus is a campus bus tracking system for Suranaree University of Technology.
ESP32 units on each bus report GPS position, passenger counts, and air quality
(PM2.5 / PM10); a FastAPI backend collects the data, and a Flutter app shows live
buses, routes, passenger counts, and air-quality information to riders.

This repository is a monorepo containing the mobile app, an internal route editor,
the backend, and the ESP32 firmware.

## Architecture

```text
ESP32 units on the bus                Server (docker-compose)                 Clients
----------------------               -----------------------------           ------------------
hardware/pm         (GPS, PM)  --MQTT-->  Mosquitto  -->  FastAPI  <--REST--  apps/flutter
hardware/esp32_cam  (passengers)              |          (server/)            apps/route_editor
                                              |              |
                                              |           MongoDB
                                              +------------MQTT (live updates)--> apps/flutter
```

- The firmware publishes GPS, air-quality, passenger-count, and status messages to the Mosquitto MQTT broker.
- The FastAPI server subscribes to those topics, stores state and history in MongoDB,
  and exposes a REST API (buses, routes, PM zones, analytics, OTA firmware updates).
- The Flutter app reads from the REST API and subscribes to MQTT for live bus positions
  and passenger counts.

## Repository Layout

```text
SutSmartBus/
|-- apps/
|   |-- flutter/        # Rider-facing Flutter app (Android / iOS / web)
|   `-- route_editor/   # Internal Flutter tool for editing bus routes
|-- server/             # FastAPI backend, Dockerfile, tests, maintenance scripts
|-- hardware/           # ESP32 firmware (GPS/PM unit, ESP32-CAM, MAC helper)
|-- docs/               # Play Store listing, privacy policy, release checklist
|-- docker-compose.yml          # MongoDB + Mosquitto + API
`-- docker-compose.tunnel.yml   # Optional Cloudflare Tunnel overlay
```

## Getting Started

### Backend

Copy [.env.example](.env.example) (and optionally [server/.env.example](server/.env.example))
to `.env` and fill in the values, then from the repository root:

```bash
docker-compose up -d --build
docker-compose logs -f
curl http://localhost:8000/health
```

This starts MongoDB, Mosquitto, and the API on port `8000`.

Backend tests:

```bash
cd server
pip install -r requirements.txt pytest
pytest tests
```

For production, the Cloudflare Tunnel overlay keeps the API and MQTT WebSocket
ports bound to localhost and exposes them through `cloudflared`:

```bash
docker-compose -f docker-compose.yml -f docker-compose.tunnel.yml up -d --build
```

See [server/README.md](server/README.md) for setup details.

### Flutter App

```bash
cd apps/flutter
flutter pub get
flutter run
```

See [apps/flutter/README.md](apps/flutter/README.md) for `--dart-define` options
(local vs. hosted backend, MQTT settings).

### Route Editor

```bash
cd apps/route_editor
flutter pub get
flutter run
```

See [apps/route_editor/README.md](apps/route_editor/README.md).

### Hardware

- `hardware/pm/`: GPS and air-quality unit
- `hardware/esp32_cam/`: door passenger-counting and camera unit
- `hardware/get_mac_address/`: helper sketch for device registration

See [hardware/README.md](hardware/README.md) for board settings and configuration.

## Configuration and Secrets

- Local secrets (`.env`, firmware `config.h`) are git-ignored; use the `.env.example` files as templates.
- GitHub Actions reads the same keys from repository Secrets and Variables, notably
  `API_SECRET_KEY` and `ADMIN_PASSWORD`.
- Required server settings: `API_SECRET_KEY` (protected endpoints return 503 without it) and
  `ADMIN_PASSWORD` (admin endpoints are disabled without it). Set `CORS_ORIGINS` to the
  comma-separated web origins that need browser access (empty by default), and
  `OTA_PUBLIC_BASE_URL` or `OTA_FALLBACK_IP` if devices cannot reach the auto-detected LAN IP.
- For local development only, `ALLOW_INSECURE_DEV=true` (in the root `.env`) lets
  `docker-compose up` run with an empty `API_SECRET_KEY`, leaving protected endpoints open.
  Never set it in production.

## License

The backend is released under the MIT License, see [server/LICENSE](server/LICENSE).
