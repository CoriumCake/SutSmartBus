# SUT Smart Bus

SUT Smart Bus is a single repository for the mobile app, backend services, and ESP32 firmware used by the campus bus tracking system.

## Monorepo Layout

```text
SutSmartBus/
|-- apps/
|   `-- flutter/      # Flutter client
|-- server/           # FastAPI API, Docker config, scripts
|-- hardware/         # ESP32 and sensor firmware
|-- docker-compose.yml
`-- README.md
```

## Quick Start

### Backend

From the repository root:

```bash
docker-compose up -d --build
docker-compose logs -f
```

Health check:

```bash
curl http://localhost:8000/health
```

### Production Tunnel

To stop exposing the API through router port forwarding, start the stack with the Cloudflare Tunnel override:

```bash
docker-compose -f docker-compose.yml -f docker-compose.tunnel.yml up -d --build
```

Setup steps live in [server/README.md](server/README.md). This production overlay moves `8000` and `9001` to localhost-only bindings and runs `cloudflared` in Docker.

### Flutter App

From `apps/flutter/`:

```bash
flutter pub get
flutter run
flutter analyze
flutter test
```

If generated Dart code needs to be refreshed:

```bash
flutter pub run build_runner build --delete-conflicting-outputs
```

### Hardware

Firmware lives in `hardware/`.

- `hardware/esp32_cam/`: passenger counting and camera unit
- `hardware/pm/`: GPS and air-quality unit
- `hardware/get_mac_address/`: helper sketch for device registration

See [hardware/README.md](hardware/README.md) for setup details.

## Repo Notes

- Generated Flutter build output and local secrets are intentionally ignored.
- Use [server/.env.example](server/.env.example) and [.env.example](.env.example) as templates for local configuration.
- The repo is already organized as a monorepo, so cleanup is mostly about keeping build artifacts and tool-specific files out of source control.
- GitHub Actions can read the same keys through repository `Secrets` and `Variables`, especially `API_SECRET_KEY` and `ADMIN_PASSWORD`.
- Required server settings: `API_SECRET_KEY` (protected endpoints return 503 without it) and `ADMIN_PASSWORD` (admin endpoints are disabled without it). Set `CORS_ORIGINS` to the comma-separated web origins that need browser access (empty by default), and `OTA_PUBLIC_BASE_URL` or `OTA_FALLBACK_IP` if devices cannot reach the auto-detected LAN IP.
- For local development only, `ALLOW_INSECURE_DEV=true` (in the root `.env`) lets `docker-compose up` run with an empty `API_SECRET_KEY`, leaving protected endpoints open. Never set it in production.
