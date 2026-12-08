# SUT Smart Bus - Mobile App

Flutter client for the SUT Smart Bus system at Suranaree University of Technology.
It shows live bus positions on a campus map, bus routes, passenger counts, and
air-quality (PM2.5 / PM10) data reported by the on-bus ESP32 units.

The app talks to the FastAPI backend over HTTP and subscribes to the MQTT broker
for live location and passenger-count updates.

Part of the [SUT Smart Bus monorepo](../../README.md).

## Requirements

- Flutter `>=3.24.0` (Dart SDK `^3.5.0`), see `pubspec.yaml`
- A running backend (see the [root README](../../README.md)) or access to the hosted API

## Run

```bash
flutter pub get
flutter run
```

By default the app runs in `tunnel` mode and uses the hosted API and MQTT
endpoints defined in `lib/config/env.dart`.

To point it at a backend running on your machine (`docker-compose up` from the
repo root), use local mode:

```bash
flutter run \
  --dart-define=CONNECTION_MODE=local \
  --dart-define=SERVER_IP=<your-machine-ip>
```

On the Android emulator, `localhost` / `127.0.0.1` is mapped to `10.0.2.2` automatically.

### Build-time configuration

All settings are read with `--dart-define` (see `lib/config/env.dart`):

| Key | Default | Purpose |
| --- | --- | --- |
| `CONNECTION_MODE` | `tunnel` | `tunnel` (hosted, HTTPS/WSS) or `local` |
| `API_URL` | hosted API URL | Base API URL in tunnel mode |
| `SERVER_IP` | `localhost` | Backend host in local mode |
| `API_PORT` | `8000` | Backend port in local mode |
| `MQTT_BROKER_HOST` | hosted broker | MQTT broker host |
| `MQTT_BROKER_PORT` | `1883` | MQTT TCP port (local mode) |
| `MQTT_WEBSOCKET_PORT` | `443` | MQTT WebSocket port |
| `MQTT_WEBSOCKET_PATH` | `/mqtt` | MQTT WebSocket path (tunnel mode) |
| `API_SECRET_KEY` | empty | Optional `X-API-Key` for private/admin builds only. Do not set it for public store builds. |

## Develop

```bash
flutter analyze
flutter test

# Regenerate Riverpod / Mockito generated code after changing annotated files
dart run build_runner build --delete-conflicting-outputs
```

Code layout: `lib/screens/` (UI pages), `lib/providers/` (Riverpod state),
`lib/services/` (API and MQTT clients), `lib/models/`, `lib/widgets/`, `lib/config/`.
