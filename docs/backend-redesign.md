# SUT Smart Bus Backend Redesign

Status: proposal
Last reviewed: 2026-10-17
Scope: `server/`, the device-to-server MQTT contract, and the app-facing realtime contract. The Flutter UI is out of scope except where it must switch data sources.

## 1. Why

The current backend is a relay. It receives raw GPS from the bus, writes it to MongoDB, and republishes almost the same payload on `sut/app/bus/location`. Every phone then connects straight to Mosquitto and computes the tracking logic itself: snapping the bus to the route polyline, choosing direction, picking the next stop, estimating arrival, detecting the terminal. That logic lives in `apps/flutter/lib/screens/map_screen.dart` (3447 lines) and `providers/data_provider.dart` (898 lines).

Consequences:

- The broker must be public and anonymous because phones connect to it. Anyone on the internet can publish a fake bus position or passenger count and the server will trust it.
- Every phone computes ETAs independently, so two users can see different answers, and none of it can be tested without a device.
- Two databases (MongoDB plus SQLite) hold one small fleet's state. The SQLite file sits outside the persisted volume.
- The server has eleven routers and no domain core. The tracking pipeline is a 799-line MQTT callback that bridges threads into the event loop with one-second timeouts.

The redesign keeps MQTT for devices, makes the server the single source of truth for apps, moves tracking logic server-side, and collapses storage to one database.

## 2. Goals and non-goals

Goals:

- Apps never talk to the broker. They get live state from the API over WebSocket.
- The server emits a derived `BusState` (route progress, next stop, ETAs, at-terminal, passenger count), not raw GPS.
- One database. Positions are append-only. Routes and stops are rows, not a JSON file.
- The ingest path is source-agnostic. An ESP32, a driver phone, or a replayed log all produce the same `PositionEvent`.
- The tracking engine is pure functions that run against a recorded GPS trace in CI.
- The current Flutter app keeps working through the migration.

Non-goals:

- Replacing FastAPI or Python.
- Replacing the ESP32 hardware or changing firmware topics in the first phase.
- Multi-campus or multi-tenant support.
- Rewriting the admin dashboard, OTA, feedback or PM zone editor. They move behind auth and stay as they are.

## 3. Target architecture

```
  ESP32 PM unit ──┐                                    ┌── Flutter app (WSS /ws/live)
  ESP32-CAM ──────┤  MQTT (private, auth'd)            │
  Driver phone ───┤──────► Mosquitto ◄──┐               │
  Replay tool ────┘                      │               │
                                         ▼               ▼
                                  ┌──────────────────────────────┐
                                  │  FastAPI server              │
                                  │                              │
                                  │  ingest/   normalize → event │
                                  │  tracking/ event → BusState  │
                                  │  live/     BusState → WS fan-out
                                  │  api/      HTTP read + admin │
                                  │  devices/  ring, reset, OTA  │
                                  └──────────────┬───────────────┘
                                                 │
                                                 ▼
                                           PostgreSQL
                                (buses, routes, stops, positions,
                                 bus_state, passenger_counts,
                                 ride_sessions, pm_zones, settings)
```

Key changes versus today:

| Today | Target |
|---|---|
| App subscribes to Mosquitto over WSS | App subscribes to `wss://api/ws/live` |
| Mosquitto anonymous, 1883 and 9001 public | Mosquitto password-protected, bound to the Docker network only |
| Server republishes raw GPS | Server publishes derived `BusState` |
| MongoDB plus SQLite | PostgreSQL |
| Route stored as `routes/route_<id>.json` | Routes, waypoints and stops are tables |
| Tracking logic in Flutter | Tracking logic in `server/app/tracking/` with replay tests |
| paho callback thread bridging into asyncio | asyncio MQTT client (`aiomqtt`) on the main loop |

## 4. Data model

PostgreSQL. All timestamps are `timestamptz` in UTC. The schema is small on purpose. PostGIS is not required; distances are computed in Python with haversine, which is accurate enough at campus scale.

```sql
-- Fleet identity. mac_address stays the device key because firmware already reports it.
CREATE TABLE buses (
    id              serial PRIMARY KEY,
    bus_id          text UNIQUE,                -- human id, e.g. "BUS-01", nullable until registered
    mac_address     text UNIQUE NOT NULL,       -- ESP32 PM unit MAC
    cam_mac_address text UNIQUE,                -- ESP32-CAM MAC, nullable
    name            text NOT NULL,
    route_id        integer REFERENCES routes(id),
    total_seats     integer NOT NULL DEFAULT 40,
    active          boolean NOT NULL DEFAULT true,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE routes (
    id          serial PRIMARY KEY,
    code        text UNIQUE NOT NULL,           -- stable id used by the app, e.g. "red"
    name        text NOT NULL,                  -- e.g. "สายสีแดง"
    color       text,                           -- hex, for the map
    is_loop     boolean NOT NULL DEFAULT true,
    active      boolean NOT NULL DEFAULT true,
    version     integer NOT NULL DEFAULT 1
);

-- Ordered polyline. One row per vertex. is_stop marks vertices that are stops.
CREATE TABLE route_waypoints (
    route_id    integer NOT NULL REFERENCES routes(id) ON DELETE CASCADE,
    seq         integer NOT NULL,
    lat         double precision NOT NULL,
    lon         double precision NOT NULL,
    is_stop     boolean NOT NULL DEFAULT false,
    stop_name   text,
    is_terminal boolean NOT NULL DEFAULT false, -- where passenger count resets
    cum_dist_m  double precision NOT NULL,      -- precomputed cumulative distance from seq 0
    PRIMARY KEY (route_id, seq)
);

-- Raw position events. Append-only. Partition by month if it grows.
CREATE TABLE positions (
    id          bigserial PRIMARY KEY,
    bus_id      integer NOT NULL REFERENCES buses(id),
    source      text NOT NULL,                  -- 'esp32_pm' | 'driver_app' | 'replay' | 'manual'
    recorded_at timestamptz NOT NULL,           -- device time if available, else server receive time
    received_at timestamptz NOT NULL DEFAULT now(),
    lat         double precision NOT NULL,
    lon         double precision NOT NULL,
    speed_kmh   real,
    heading_deg real,
    accuracy_m  real,
    pm2_5       real,
    pm10        real,
    temp_c      real,
    hum_pct     real,
    rssi        smallint
);
CREATE INDEX positions_bus_time ON positions (bus_id, recorded_at DESC);

-- Passenger count events from the door camera.
CREATE TABLE passenger_counts (
    id          bigserial PRIMARY KEY,
    bus_id      integer NOT NULL REFERENCES buses(id),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    count       integer NOT NULL,
    source      text NOT NULL,                  -- 'door' | 'developer' | 'terminal_reset'
    lat         double precision,
    lon         double precision
);
CREATE INDEX passenger_counts_bus_time ON passenger_counts (bus_id, recorded_at DESC);

-- Current derived state, one row per bus. Overwritten on every tick.
-- This is what the WebSocket sends. Keeping it in a table means a restart
-- or a second server replica can resume without replaying positions.
CREATE TABLE bus_state (
    bus_id              integer PRIMARY KEY REFERENCES buses(id),
    updated_at          timestamptz NOT NULL,
    online              boolean NOT NULL,
    lat                 double precision,
    lon                 double precision,
    heading_deg         real,
    speed_kmh           real,
    snapped_lat         double precision,
    snapped_lon         double precision,
    route_id            integer REFERENCES routes(id),
    route_progress_m    double precision,       -- distance along polyline
    route_segment       integer,                -- waypoint seq the bus is on
    direction           text,                   -- 'forward' | 'reverse' | 'unknown'
    next_stop_seq       integer,
    at_stop_seq         integer,                -- non-null while dwelling at a stop
    at_terminal         boolean NOT NULL DEFAULT false,
    off_route           boolean NOT NULL DEFAULT false,
    passenger_count     integer,
    seats_available     integer,
    count_source        text,
    pm2_5               real,
    pm10                real,
    temp_c              real,
    hum_pct             real,
    rssi                smallint,
    eta_json            jsonb NOT NULL DEFAULT '[]' -- [{stop_seq, eta_s, distance_m}]
);

-- Ride sessions, unchanged in meaning from the SQLite table, now in the same DB.
CREATE TABLE ride_sessions (
    session_id          uuid PRIMARY KEY,
    device_id           text NOT NULL,
    bus_id              integer NOT NULL REFERENCES buses(id),
    status              text NOT NULL,          -- 'active' | 'ended' | 'expired'
    started_at          timestamptz NOT NULL,
    expires_at          timestamptz NOT NULL,
    last_verified_at    timestamptz NOT NULL,
    last_verified_lat   double precision NOT NULL,
    last_verified_lon   double precision NOT NULL,
    ring_count          integer NOT NULL DEFAULT 0,
    last_ring_at        timestamptz,
    ended_at            timestamptz
);
CREATE INDEX ride_sessions_device ON ride_sessions (device_id, status);

CREATE TABLE pm_zones (
    id          serial PRIMARY KEY,
    name        text NOT NULL,
    polygon     jsonb NOT NULL,                 -- [[lat, lon], ...]
    avg_pm25    real NOT NULL DEFAULT 0,
    avg_pm10    real NOT NULL DEFAULT 0,
    updated_at  timestamptz
);

CREATE TABLE feedback (
    id          serial PRIMARY KEY,
    name        text NOT NULL,
    message     text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- Replaces the Mongo app_settings document and the developer-settings endpoints.
CREATE TABLE settings (
    key         text PRIMARY KEY,
    value       jsonb NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now()
);
-- keys: 'reset_passenger_count_at_terminal_stop' (bool),
--       'no_gps_mode' ({enabled: bool, assigned_bus_id: int|null})
```

What is dropped:

- `hardware_locations` collection. Its contents are `positions`.
- `blocked_macs`. Replaced by `buses.active = false` plus broker ACLs.
- The `passenger_history` SQLite table. Replaced by `passenger_counts`.
- The `routes/*.json` file and `bus-route-mapping` document. Replaced by `routes`, `route_waypoints`, `buses.route_id`.

Why one `bus_state` row rather than recomputing on read: the WebSocket fan-out needs the whole state for every bus on every tick, and a reconnecting client needs a snapshot. A single upsert per tick is cheaper and simpler than a query that joins the last position, the last count, the route and the ETAs.

## 5. Device ingest contract

MQTT topics and payloads do not change in phase 1, so firmware does not need a flash. The only change is that the broker requires credentials.

| Topic | Publisher | Payload (today) | Maps to |
|---|---|---|---|
| `sut/bus/gps` | PM unit, 1 Hz when moving | `{bus_mac, bus_name, lat?, lon?, speed?, temp, hum, pm2_5, pm10, rssi}` | `PositionEvent(source='esp32_pm')`, env fields attached |
| `sut/bus/gps/fast` | PM unit | `{bus_mac, bus_name, lat, lon, speed}` | `PositionEvent(source='esp32_pm')`, env fields null |
| `bus/door/count` | ESP32-CAM | `{bus_mac?, bus_id?, bus_name?, count, lat?, lon?}` | `PassengerCountEvent(source='door')` |
| `sut/bus/<mac>/status` | both, retained, LWT | `{status: 'online'|'offline', ...}` | `DeviceStatusEvent` |
| `sut/bus/<mac>/ring` | server | `{command: 'ring'|'reset_count', bus_mac, timestamp, sig}` | unchanged |
| `sut/ota/esp32_cam`, `sut/ota/pm` | server | unchanged | unchanged |

Normalized internal events. Everything downstream consumes these and nothing else:

```python
@dataclass(frozen=True)
class PositionEvent:
    bus_id: int
    source: str                 # 'esp32_pm' | 'driver_app' | 'replay' | 'manual'
    recorded_at: datetime
    lat: float
    lon: float
    speed_kmh: float | None = None
    heading_deg: float | None = None
    accuracy_m: float | None = None
    env: EnvSample | None = None   # pm2_5, pm10, temp_c, hum_pct, rssi

@dataclass(frozen=True)
class PassengerCountEvent:
    bus_id: int
    recorded_at: datetime
    count: int
    source: str                 # 'door' | 'developer' | 'terminal_reset'
    lat: float | None = None
    lon: float | None = None

@dataclass(frozen=True)
class DeviceStatusEvent:
    bus_id: int
    device: str                 # 'pm' | 'cam'
    online: bool
    recorded_at: datetime
```

Identity resolution happens once, in the ingest adapter: look up `buses` by `mac_address`, then `cam_mac_address`, then `bus_id`. Unknown devices are logged and dropped. The `no_gps_mode` setting is applied here too: when enabled, position fields from the camera payload are ignored and the assigned bus is substituted, exactly as `resolve_effective_bus_identity` does today, but in one place.

Phase 3 adds a second source with the same shape:

```
POST /api/positions   (auth: driver token)
{ "bus_id": "BUS-01", "lat": ..., "lon": ..., "speed_kmh": ..., "heading_deg": ..., "accuracy_m": ..., "recorded_at": "..." }
```

The tracking engine does not know or care which source produced the event.

## 6. Tracking engine

Package `server/app/tracking/`. Pure functions over `Route` (precomputed polyline with cumulative distances) and the previous `BusState`. No I/O, no clock reads; the caller passes `now`.

```python
def advance(prev: BusState | None, route: Route, event: PositionEvent, now: datetime) -> BusState
```

Steps on every `PositionEvent`:

1. **Reject bad fixes.** Drop if `accuracy_m > 50`, if the implied speed from the previous accepted fix exceeds 80 km/h, or if `(0, 0)`. Keep the previous state and mark `online`.
2. **Snap to route.** Project the point onto every polyline segment, take the nearest. Output `snapped_lat/lon`, `route_segment`, `route_progress_m`. If the perpendicular distance exceeds 60 m, set `off_route = true` and keep the raw position without progress.
3. **Direction.** Compare `route_progress_m` with the previous value over the last N accepted fixes (N = 5). Forward if increasing, reverse if decreasing, unknown while fewer than 3 fixes or when stationary. For loop routes a wraparound at the end of the polyline counts as forward.
4. **Dwell and stop detection.** If speed under 3 km/h for 10 s within 25 m of a stop vertex, set `at_stop_seq`. Clear when the bus leaves the 25 m radius.
5. **Terminal.** `at_terminal = at_stop_seq` points at a waypoint with `is_terminal = true`. On the transition into terminal, if the `reset_passenger_count_at_terminal_stop` setting is on, emit `PassengerCountEvent(count=0, source='terminal_reset')` and send the signed reset command to the camera. This replaces `PARKING_RESET_RADIUS_METERS` and the default-parking coordinate in `passenger_rules.py`.
6. **ETA.** For each upcoming stop in travel direction, distance along the polyline from `route_progress_m` to the stop's `cum_dist_m`. Divide by an effective speed: the bus's exponential moving average over the last 2 minutes, floored at 8 km/h and capped at 30 km/h, plus a fixed 20 s dwell per intermediate stop. Emit the next 5 stops as `[{stop_seq, distance_m, eta_s}]`.
7. **Next stop.** First entry of the ETA list, or `at_stop_seq` while dwelling.

On `PassengerCountEvent`:

- Clamp to `[0, total_seats]`.
- Apply the existing "ignore stale zero" rule: a zero from the door is ignored for 30 s after a nonzero reading unless the bus is at the terminal.
- Apply the existing "reset pending" rule: after a developer or terminal reset, nonzero door readings are ignored until the camera confirms zero, re-sending the reset command once per 10 s.
- Set `passenger_count`, `seats_available`, `count_source`.

On `DeviceStatusEvent`: `online` is true if either device is online. A bus with no position for 90 s is also marked offline by a periodic sweep.

Why this is testable: `advance` takes a route and a stream of events. The repo should include two recorded traces under `server/tests/traces/` (one full loop, one with a GPS dropout) and assert the sequence of `next_stop_seq`, `at_terminal` transitions and that ETA error at each stop arrival is under 60 s. Those traces can be captured from the current `hardware_locations` collection before it is dropped.

## 7. Live WebSocket contract

Endpoint: `GET /ws/live` (upgrade). No auth for read; it is public data, same as `GET /api/buses` today. Connection limit per IP via the existing in-memory limiter.

All messages are JSON objects with a `type` field. Server to client:

```jsonc
// Sent once on connect: full state for every active bus.
{
  "type": "snapshot",
  "server_time": "2026-10-17T07:00:00Z",
  "routes_version": 3,
  "buses": [ /* BusState objects */ ]
}

// Sent on every state change, at most once per bus per second (coalesced).
{
  "type": "bus_state",
  "bus": { /* BusState */ }
}

// A bus went offline or came online.
{
  "type": "bus_status",
  "bus_id": "BUS-01",
  "online": false,
  "at": "2026-10-17T07:00:00Z"
}

// Routes or stops changed; client should refetch GET /api/routes.
{
  "type": "routes_changed",
  "routes_version": 4
}

// Every 20 s. Client replies with pong or gets disconnected after 2 missed.
{ "type": "ping", "at": "..." }
```

Client to server:

```jsonc
{ "type": "pong" }

// Optional. Limits bus_state messages to buses on these routes.
{ "type": "subscribe", "routes": ["red", "blue"] }
```

`BusState` on the wire:

```jsonc
{
  "bus_id": "BUS-01",
  "name": "Bus 1",
  "route": "red",
  "updated_at": "2026-10-17T07:00:00Z",
  "online": true,
  "position": { "lat": 14.8778, "lon": 102.0217, "heading_deg": 212.0, "speed_kmh": 18.4 },
  "snapped":  { "lat": 14.8777, "lon": 102.0216 },
  "route_progress_m": 1432.5,
  "direction": "forward",
  "off_route": false,
  "next_stop": { "seq": 6, "name": "อาคารเรียนเครื่องมือF1", "distance_m": 310, "eta_s": 72 },
  "at_stop": null,
  "at_terminal": false,
  "upcoming": [
    { "seq": 6, "distance_m": 310, "eta_s": 72 },
    { "seq": 9, "distance_m": 780, "eta_s": 190 }
  ],
  "passengers": { "count": 12, "seats_available": 28, "source": "door" },
  "environment": { "pm2_5": 14.2, "pm10": 21.0, "temp_c": 31.5, "hum_pct": 62.0, "rssi": -61 }
}
```

The Flutter `Bus` model already has fields for everything under `position`, `passengers` and `environment`. The new fields are `snapped`, `route_progress_m`, `direction`, `next_stop`, `at_stop`, `at_terminal`, `off_route` and `upcoming`. Each one replaces a block of client-side computation in the map screen.

Why WebSocket rather than SSE: the app needs to send `subscribe` and `pong`, and `mqtt_client` is already being removed so there is no cost saving in avoiding a bidirectional socket. Why not keep MQTT over WSS with auth: it still requires shipping broker credentials inside a public app, and a client could still subscribe to device topics.

## 8. HTTP API surface

Public reads (no auth):

| Method | Path | Notes |
|---|---|---|
| GET | `/health` | unchanged |
| GET | `/api/buses` | returns `BusState[]`, same as the WS snapshot |
| GET | `/api/routes` | routes with waypoints and stops; carries `routes_version` |
| GET | `/api/routes/{code}` | one route |
| GET | `/api/pm_zones` | unchanged |
| GET | `/api/analytics/*` | unchanged, now queries Postgres |
| GET | `/api/system-info` | unchanged |

Public user actions (rate-limited, session-bound, same rules as today):

| Method | Path |
|---|---|
| POST | `/api/rides/start`, `/api/rides/end`, `/api/rides/status` |
| POST | `/api/ring` |
| POST | `/api/feedback` |

Authenticated (API key or admin session):

| Method | Path | Notes |
|---|---|---|
| POST, PUT, DELETE | `/api/buses`, `/api/buses/{id}` | fleet admin |
| POST, PUT, DELETE | `/api/routes`, `/api/routes/{code}` | bumps `routes_version`, triggers `routes_changed` |
| POST, PUT, DELETE | `/api/pm_zones/*` | unchanged |
| GET, PUT | `/api/settings` | replaces `/api/developer-settings` |
| POST | `/api/buses/{id}/reset-passenger-count` | replaces the developer-settings variant |
| POST | `/api/buses/{id}/position` | manual override, replaces `sync-assigned-bus-location` |
| POST | `/api/ota/*` | unchanged |
| GET | `/dashboard`, `/count` | unchanged |

Driver token (phase 3):

| Method | Path |
|---|---|
| POST | `/api/positions` |

The three write endpoints that are public today (`PUT /api/developer-settings`, `sync-assigned-bus-location`, `reset-passenger-count`) move behind auth. The Flutter developer settings screen already only shows them when an API key is injected via `--dart-define`, so this does not break the store build.

## 9. Security model

- **Mosquitto** gets `allow_anonymous false`, a password file, and an ACL: each device user may publish only to `sut/bus/gps`, `sut/bus/gps/fast`, `bus/door/count` and its own `sut/bus/<mac>/status`, and subscribe only to its own `sut/bus/<mac>/ring` and the OTA topic. The server user has full access. Port 1883 stays published (devices are on campus Wi-Fi, not in Docker) but 9001 is removed entirely.
- **Firmware** adds `MQTT_USERNAME` and `MQTT_PASSWORD` to `config.h`. Commit `config.h.example` for both boards. This is the one firmware change in the plan and it can ship with the next OTA.
- **Server** keeps `APIKeyMiddleware`, with the allowlist reduced to the public table above. `ADMIN_PASSWORD` loses its default and the server refuses to start without it when `API_SECRET_KEY` is set.
- **CORS** defaults to the app origins, not `*`.
- **Ring and reset commands** keep the HMAC signature and timestamp window unchanged.

## 10. Migration order

Each phase leaves the current app working. The old MQTT republish on `sut/app/bus/location` is kept until phase 5 so a store build that has not updated keeps getting data.

**Phase 0: Safety fixes (no architecture change).**
Add `DB_FILE=/app/data/bus_passengers.db` to compose. Bind Mosquitto's 9001 to localhost in the base compose. Commit firmware `config.h.example` files. Run the existing unittest and `flutter test` in CI. One PR, half a day.

**Phase 1: Postgres and the data model.**
Add Postgres to compose. Write the schema above as an Alembic migration. Write `server/scripts/migrate_from_mongo.py` that copies buses, routes (from the JSON file), pm_zones, feedback, settings, and the last 30 days of `hardware_locations` into `positions`. Copy the SQLite tables into `passenger_counts` and `ride_sessions`. Point the CRUD layer at Postgres behind the same function names. Mongo stays in compose, read-only, for one release as a fallback. The app sees no change.

**Phase 2: Ingest and tracking engine, shadow mode.**
Add `server/app/ingest/` (MQTT adapter producing normalized events, using `aiomqtt` on the main loop) and `server/app/tracking/` (pure `advance`). Record traces from live buses into `server/tests/traces/`. Run the engine in parallel with the old callback, writing to `bus_state`, but keep publishing the old payload to `sut/app/bus/location`. Compare the engine's `next_stop` with what the app shows on a phone for a few days. This is the phase where ETA tuning happens.

**Phase 3: Live WebSocket.**
Add `/ws/live` backed by `bus_state`. Add the `BusState` HTTP shape to `GET /api/buses` while keeping the old fields for compatibility. Add the driver `POST /api/positions` endpoint behind a token. The app is unchanged.

**Phase 4: Flutter switches data source.**
Replace `mqtt_service.dart` and the MQTT branch of `data_provider.dart` with a WebSocket client that consumes `snapshot` and `bus_state`. Delete the client-side snapping, direction, next-stop and ETA code from `map_screen.dart` and read the fields from `BusState` instead. Keep the map rendering, markers, bottom sheet and ride flow. Ship to the store. This is the only app release the migration needs, and it is the one that shrinks the map screen.

**Phase 5: Lock down.**
Enable Mosquitto auth and ACLs, push firmware with credentials via OTA, remove 9001 and the `sut/app/bus/location` republish, drop the Mongo container, delete the old MQTT callback, the `routes/*.json` loader, the SQLite init and `passenger_rules.py`. Move the three public write endpoints behind auth.

Rough effort: phase 0 one day; phases 1 and 2 about a week each; phase 3 three days; phase 4 one week; phase 5 two days. The critical path is phase 2 because ETA quality depends on recorded traces, so start recording traces in phase 0.

## 11. Testing

- `server/tests/tracking/`: unit tests for snapping, direction, dwell, terminal and ETA over synthetic polylines, plus replay tests over the recorded traces with assertions on stop-arrival ETA error.
- `server/tests/ingest/`: payload normalization for every topic, identity resolution, the no-GPS override.
- `server/tests/api/`: FastAPI `TestClient` against a Postgres test database (compose `postgres` service in CI), covering the public allowlist, ride session rules and the WebSocket snapshot.
- `apps/flutter/test/`: a `BusState.fromJson` test and a provider test that feeds recorded WS messages and checks the marker list.
- CI runs all of the above on every PR. The existing health smoke test stays.

## 12. Open questions

1. **Driver phone source.** Worth building in phase 3, or defer until the ESP32 units have been unreliable in practice? The ingest design supports it either way.
2. **Stop names in Thai.** Keep them on `route_waypoints.stop_name` only, or add an English column for a future language toggle? The app already has a language provider.
3. **PM zone averaging.** Today it runs inside the MQTT callback on every position. It can become a 5-minute periodic job over `positions`. Does anyone depend on it being realtime?
4. **Position retention.** 1 Hz from a handful of buses is about 300k rows per bus per month. Keep 90 days then aggregate, or keep everything?
5. **Replica safety.** `bus_state` in Postgres lets two server replicas share state, but the MQTT subscriber must run in exactly one. If replicas are ever needed, use a shared subscription (`$share/server/...`) so only one receives each message.
