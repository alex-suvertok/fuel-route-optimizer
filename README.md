# Fuel Route Optimizer (Phase 5)

Django/DRF API for planning US road routes and computing cost-optimal fuel stops.

## What's included

- Django 6.1.4 + Django REST Framework
- PostgreSQL configuration (Docker Compose), with a SQLite option for local runs
- `GET /api/v1/health/` health check
- `POST /api/v1/routes/` route planning with optimized fuel stops
- `GET /map/` Leaflet demo
- `FuelStation` model + migration and idempotent CSV import command
- Geoapify Places station discovery with bounded route segmentation and a configurable Overpass fallback
- Caching and per-process external request metrics
- Full mocked test suite (60 tests)

## Project Portfolio

[Download the FuelRoute Portfolio PDF](docs/portfolio/FuelRoute_Portfolio.pdf)

This English-language visual overview presents FuelRoute's architecture and functionality, including screenshots, data processing, and a real route example.

## Project layout

- `config/` – Django settings/URLs
- `api/` – endpoints (`health`, `routes`) and the Leaflet demo
- `fuel_stations/` – model, CSV import service/command
- `routing/` – geocoding, OSRM routing, station discovery providers, CSV matching, projection and fuel optimization
- `data/` – assessment fuel-price dataset (the only price source)
- `scripts/` – manual live E2E smoke test

## Requirements

- Python 3.13
- Docker + Docker Compose (recommended)
- PostgreSQL (when not using SQLite)

## Environment setup

```bash
cp .env.example .env
```

Key variables (see `.env.example`): `SECRET_KEY`, `DEBUG`, `DB_*`, and, for fuel station discovery, `GEOAPIFY_API_KEY` / `STATION_DISCOVERY_PROVIDER`.

## Run with Docker (recommended)

```bash
docker compose up --build
```

The API will be available at `http://localhost:8000`.

Health check:

```bash
curl http://localhost:8000/api/v1/health/
```

## Development with Make

The `Makefile` wraps the common Docker Compose operations for the `web` (Django) and `db` (PostgreSQL) services:

```bash
make build
make up
make logs
make migrate
make createsuperuser
make test
make down
```

Other useful targets: `make rebuild`, `make restart`, `make logs-web`, `make logs-db`, `make ps`, `make shell`, `make bash`, `make makemigrations`, `make check`, `make import-fuel`, and `make clean`. Run `make` (or `make help`) to list them.

- `make build` only builds the `web` Docker image (`docker compose build web`); it does not start anything.
- `make up` starts all services in the background (`docker compose up -d`) using already-built images. The Compose `web` command applies database migrations automatically on startup before starting Django.
- `make rebuild` rebuilds the images and starts the services (`docker compose up -d --build`), so use it after dependency/`Dockerfile` changes.
- `make down` stops the containers but keeps the named `postgres_data` volume, so PostgreSQL data survives restarts and rebuilds. Only the explicit, confirmation-guarded `make clean` runs `docker compose down -v` and deletes volumes.
- `make import-fuel` imports `data/fuel-prices.csv` only when the `FuelStation` table is empty, so a normal startup never re-imports it. Use `make import-fuel FORCE=1` to explicitly refresh prices from the CSV; the importer upserts by OPIS ID and does not create duplicates.
- `make createsuperuser` is always interactive and is never run automatically.

### Managing Django admin users

```bash
make createsuperuser
make changepassword USERNAME=admin
make users
make ensure-admin
```

- `make createsuperuser` creates a **new** superuser and prompts for username, email, and password interactively inside the `web` container.
- `make changepassword USERNAME=admin` changes the password of an **already existing** user (pass any existing username as `USERNAME=...`); it never creates a user.
- `make users` lists each user's `username`, `is_staff`, `is_superuser`, and `is_active` flags. Password hashes are never displayed.
- `make ensure-admin` only checks whether an active superuser named `admin` exists; it never creates one and never resets a password. If `admin` is missing it prints the `make createsuperuser` instruction and exits with an error.

Passwords are entered interactively at the prompt and are not stored in the `Makefile`, `.env`, or shell history commands. No superuser is created automatically during `make up`.

## Import the provided fuel prices dataset

The assessment dataset is included in the repository at `data/fuel-prices.csv`.

Run the import command:

```bash
python manage.py import_fuel_stations data/fuel-prices.csv
```

With Docker Compose:

```bash
docker compose exec web python manage.py import_fuel_stations data/fuel-prices.csv
```

Notes:
- Import is **idempotent** (upserts by `OPIS Truckstop ID` / `external_id`).
- Re-running the command is safe; existing rows are updated, no duplicates are created.
- Use `--dry-run` to validate/parse without writing to the database.

## Run locally (without Docker)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# quick local mode (SQLite)
export DB_ENGINE=sqlite DB_NAME=db.sqlite3 DEBUG=true SECRET_KEY=dev

python manage.py migrate
python manage.py runserver
```

## Tests

```bash
pytest
```

(The test suite is configured to use SQLite for fast, self-contained runs.)

## REST API (Phase 3)

### `POST /api/v1/routes/`

Request (USA location strings):

```json
{
  "start": "New York, NY",
  "finish": "Miami, FL"
}
```

Direct coordinates are also supported (Phase 2.1 format):

```json
{
  "start": {"lat": 40.7128, "lon": -74.0060},
  "finish": [25.7617, -80.1918]
}
```

Example response (illustrative values; the numbers below are internally consistent):

```json
{
  "start": {
    "query": "New York, NY",
    "latitude": 40.7128,
    "longitude": -74.006,
    "display_name": "New York, NY, USA"
  },
  "finish": {
    "query": "Miami, FL",
    "latitude": 25.7617,
    "longitude": -80.1918,
    "display_name": "Miami, FL, USA"
  },
  "route": {
    "distance_miles": 1090.0,
    "duration_seconds": 63000.0,
    "geometry": {
      "type": "LineString",
      "coordinates": [
        [-74.006, 40.7128],
        [-78.5, 36.1],
        [-83.1, 31.2],
        [-80.1918, 25.7617]
      ]
    }
  },
  "fuel": {
    "initial_gallons": 50.0,
    "capacity_gallons": 50.0,
    "mpg": 10.0,
    "total_gallons_purchased": 59.0,
    "total_cost": 200.74,
    "remaining_gallons": 0.0
  },
  "stops": [
    {
      "name": "TRAVEL CENTER",
      "latitude": 36.1,
      "longitude": -78.5,
      "route_distance_miles": 450.0,
      "price_per_gallon": 3.499,
      "gallons_purchased": 40.0,
      "cost": 139.96,
      "city": "Durham",
      "state": "NC",
      "external_id": "1234"
    },
    {
      "name": "PILOT TRAVEL CENTER",
      "latitude": 31.2,
      "longitude": -83.1,
      "route_distance_miles": 900.0,
      "price_per_gallon": 3.199,
      "gallons_purchased": 19.0,
      "cost": 60.78,
      "city": "Macon",
      "state": "GA",
      "external_id": "5678"
    }
  ],
  "request_metrics": {
    "geocode_requests": 2,
    "osrm_requests": 1,
    "geoapify_requests": 4,
    "osrm_cache_hits": 0
  },
  "meta": {
    "matched_stations_count": 5,
    "projected_stations_count": 4,
    "unmatched_stations_count": 1
  }
}
```

Check: initial 50 gallons covers 450 miles to the first stop; 40 gallons are bought there (45 total in tank), covering 450 miles to the second stop; 19 gallons are bought there and used for the final 190 miles. Purchases total `40.0 + 19.0 = 59.0` gallons and cost `139.96 + 60.78 = 200.74`.

Quick test with curl:

```bash
curl -X POST http://localhost:8000/api/v1/routes/ \
  -H 'Content-Type: application/json' \
  -d '{"start":"New York, NY","finish":"Miami, FL"}'
```

A minimal Leaflet demo is served at `http://localhost:8000/map/`. It calls the same API and draws the route, endpoints, and recommended stops (price and cost in marker popups).

Manual live smoke test (uses real Nominatim, OSRM and the configured station provider; not part of pytest):

```bash
python scripts/e2e_live.py "New York, NY" "Miami, FL"
```

### Business assumptions

- Tank capacity: **50 gallons**
- Maximum range: **500 miles**
- Fuel efficiency: **10 MPG**
- Start: **full tank (50 gallons)**
- Initial fuel is **free / excluded from cost**
- Fuel prices are taken **only from `data/fuel-prices.csv`** (never invented)

### Fuel optimization algorithm

`routing/fuel_optimizer.py` implements a greedy lookahead strategy for a fixed route:

1. Project matched CSV stations onto the OSRM route polyline (no straight-line-from-start shortcuts).
2. At each station, compute remaining fuel and reachable distance (including a full-tank lookahead).
3. If the destination is reachable, stop buying fuel.
4. Find the nearest reachable station ahead with a **strictly lower** price.
5. If found, buy only enough fuel to reach it.
6. If not found, buy only enough to finish if possible; otherwise fill the tank and continue at the cheapest reachable station (farthest on equal price). Never exceed 50 gallons or buy unneeded fuel.
7. If no reachable stations can complete the route, return an error.

Under these fixed-route assumptions this greedy strategy is globally optimal, not merely a heuristic: buying only enough to reach the nearest cheaper station minimizes expensive fuel, and when no cheaper station is reachable, any fuel bought now is no more expensive than fuel at reachable stations ahead. Stations at nearly identical route positions are deduplicated (cheaper wins). Equal prices are not treated as cheaper.

### External APIs used

- **Nominatim** (OpenStreetMap) — geocoding, USA-restricted.
- **OSRM** — driving route + GeoJSON geometry + distance/duration.
- **Geoapify Places** (default when `GEOAPIFY_API_KEY` is set) — fuel station locations/metadata in bounded segmented route-corridor searches.
- **Overpass** (OpenStreetMap) — still available as a configurable fallback/provider via `STATION_DISCOVERY_PROVIDER=overpass`.
- CSV dataset (`data/fuel-prices.csv`) — **only** source of fuel prices.

#### Station discovery provider

Set `GEOAPIFY_API_KEY` in `.env` to use Geoapify. With a key, the default provider is `geoapify`; without one, the default is `overpass`. Override explicitly with `STATION_DISCOVERY_PROVIDER=geoapify|overpass|auto`. Selection is explicit rather than an automatic runtime cascade, so a provider failure is reported instead of silently making a second set of upstream requests.

Geoapify Places accepts a POST `filter.type: "polyline"` with inline GeoJSON and a metre `buffer`. Because one Places response is capped at 500 results — and a long corridor can be truncated to only part of the route — the client splits the OSRM polyline into a fixed number of bounded segments (`GEOAPIFY_ROUTE_SEGMENTS`, default `4`) and searches each segment once. This is still a small, bounded request count, never one request per station. Inline geometry is capped at 1,000 sampled points per segment (well below Geoapify's 10,000-position / 102,400-byte limit), and each page returns at most 500 results. Geoapify's free plan provides 3,000 credits/day; Places calls cost 1 credit per 20 returned places, so a full 4-segment search costs at most about 100 credits. Results are treated as candidates only: prices always come from CSV, and station matching conservatively requires compatible name, city and state. Unmatched stations are reported and never priced.

External request counts for a single route call are returned in `request_metrics` (and available via `routing.services.get_request_metrics()`). Geoapify counters are `geoapify_requests`, `geoapify_cache_hits` and `geoapify_cache_misses`; Overpass counters remain available when that provider is selected. Caches from Phase 2.1 are reused: no per-station HTTP requests.

#### Actual external API requests (live NY → Miami E2E)

| Provider | Requests |
|---|---:|
| Nominatim | 2 |
| OSRM | 1 |
| Geoapify | 4 |
| **Total** | **7** |

These counts come from the real smoke test `scripts/e2e_live.py "New York, NY" "Miami, FL"` with cold caches. The 4 Geoapify requests are the bounded route segments; the run returned `status: ok`.

### Tests

```bash
pytest
```

All external HTTP calls are mocked in tests.

## Phase 2.1 notes (performance/observability)

- `RoutePlanningService.plan_route(...)` accepts either location strings **or** coordinate inputs (`(lat, lon)`, `[lat, lon]`, or `{"lat": ..., "lon": ...}`).
- When coordinates are provided, geocoding is skipped (no Nominatim request).
- Coordinates are validated (range + coarse US bounds check).
- OSRM routes are cached in Django cache (configurable TTL) using a deterministic key based on rounded coordinates + routing params.
- Cache backend is **local in-memory by default** (no extra infra). Set `REDIS_URL` to use Redis if/when available.
- Lightweight per-process request counters are exposed via `routing.services.get_request_metrics()` / `reset_request_metrics()` and included in `RoutePlan.request_metrics` for a single planning call.
