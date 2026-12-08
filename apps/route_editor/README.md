# SUT Route Editor

Internal Flutter tool for drawing and maintaining the bus routes used by the
SUT Smart Bus app.

- Create a route by placing waypoints on a map, mark waypoints as named bus stops, and pick a route color
- Import an existing route from JSON, or pull the current route from the server
- Keep routes locally (Hive) and sync them to the backend (`POST /api/routes`)

Part of the [SUT Smart Bus monorepo](../../README.md).

## Requirements

- Flutter `>=3.24.0` (Dart SDK `^3.11.3`), see `pubspec.yaml`
- A running backend (see the [root README](../../README.md)) or access to the hosted API

## Run

```bash
flutter pub get
flutter run -d windows   # or linux, macos, chrome, or a mobile device
```

### Configuration

Unlike the main app, the route editor does not use `--dart-define`. The
backend connection is set by constants in `lib/config/env.dart`:

| Constant | Purpose |
| --- | --- |
| `connectionMode` | `tunnel` uses `apiUrl`; any other value uses `http://serverIp:apiPort` |
| `apiUrl` | Hosted API base URL |
| `serverIp`, `apiPort` | Local backend host and port (Android emulator maps `localhost` to `10.0.2.2`) |
| `apiSecretKey` | Sent as the `X-API-Key` header when not empty |
