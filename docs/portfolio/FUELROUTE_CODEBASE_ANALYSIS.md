# FuelRoute Codebase Architecture & Technical Analysis

**Inspection basis:** repository source as inspected on 14 December 2026. This report describes implemented code, not roadmap intent. No application code was changed for this analysis.

## Executive summary

FuelRoute is a Django/DRF application that accepts two US locations, obtains a driving route, discovers nearby fuel stations, conservatively matches discovered locations to a CSV-backed station/pricing database, projects stations onto the route, and computes a cost-aware refuelling plan. It exposes an unauthenticated JSON API and an authenticated Django Unfold administration workflow.

The main orchestration is `routing.services.RoutePlanningService.plan_route_with_fuel()`. Its pipeline is geocoding (when inputs are text), OSRM routing, one explicit station-discovery provider (Geoapify Places or Overpass), conservative name/city/state matching, route-polyline projection, and a Decimal-based greedy fuel optimizer. Defaults are a 50-gallon tank, 10 MPG, 500-mile maximum range, and a full initial tank.

Implemented persistence includes `FuelStation` and immutable-style `SavedRoute` snapshots. Saved route pages reconstruct results from stored JSON and do not call external services. Recalculation creates a new version linked by `previous_version` and therefore preserves historical prices and costs.

The technically interesting parts are bounded external requests, deterministic cache keys, source-price separation, conservative matching, Decimal accounting/quantization, route-distance projection rather than straight-line ordering, and snapshot-based route history. The current suite contains 93 tests; the README's older “60 tests” statement is stale.

## 1. Project overview

### Problem and use cases

The implemented system solves a fuel-aware road-trip planning problem:

1. Receive an origin and destination as US location text or coordinates.
2. Obtain a drivable route and GeoJSON geometry.
3. Find fuel-station candidates near that route.
4. Match candidates to the local `data/fuel-prices.csv` dataset so prices come only from the controlled source.
5. Determine where and how much to buy while respecting vehicle range and tank capacity.
6. Return distance, duration, fuel purchases, cost, remaining fuel, station metadata, and request metrics.

There are two implemented user-facing modes:

- `POST /api/v1/routes/` for programmatic route planning.
- Django Admin Route Planner for authenticated operations users, including saved route history and explicit recalculation.

`GET /map/` serves a lightweight browser demo that calls the API and renders a route with Leaflet.

### Inputs and outputs

API inputs are `start` and `finish`. Each may be a non-empty string, a two-element `[lat, lon]` array, or an object containing latitude/longitude aliases. Admin input additionally accepts textual coordinate forms such as `lat, lon` and JSON coordinate values through `config.forms.RoutePlannerForm`.

The successful service/API output contains:

- `start` and `finish` resolved locations;
- `route.distance_miles`, `route.duration_seconds`, and GeoJSON `route.geometry`;
- `fuel` totals;
- a `stops` array with station identity, position, route mile, price, gallons and cost;
- `request_metrics`;
- small `meta` matching/projection counters.

### Implemented versus incomplete

Implemented:

- Django 6.1.4 project and DRF endpoint;
- PostgreSQL Docker deployment with SQLite-compatible test mode;
- CSV import, duplicate aggregation and idempotent upsert;
- Nominatim, OSRM, Geoapify Places and Overpass clients;
- cache-backed geocoding, routing and discovery;
- route projection and fuel optimization;
- Unfold dashboard, station admin, Route Planner and Saved Routes;
- Leaflet route and station visualization;
- authenticated snapshot/recalculation workflow;
- extensive mocked tests.

Not implemented or deliberately outside the current scope:

- user-facing route persistence through the REST API (saved routes are an Admin workflow);
- background job processing or asynchronous route planning;
- a Redis service in Docker Compose; Redis is supported only when an external `REDIS_URL` is configured;
- provider failover after an explicit provider fails;
- a production-grade frontend build system;
- PDF generation (this document is the requested analysis, not a PDF).

## 2. Technology stack

| Technology | Version/configuration | Actual use |
|---|---|---|
| Python | Docker base `python:3.13-slim` | Runtime and development language |
| Django | `6.1.4` | ORM, settings, migrations, Admin, sessions, CSRF, management commands |
| Django REST Framework | `>=3.16.1,<3.19` | `APIView`, serializers and JSON responses under `api/` |
| PostgreSQL | `postgres:16-alpine` in Compose | Production/container database through Django ORM and psycopg |
| SQLite | Conditional `DB_ENGINE=sqlite` | Fast self-contained tests and local fallback |
| psycopg | `3.2.9` with binary extras | PostgreSQL driver |
| Docker Compose | `docker-compose.yml` | `db` and `web` services, health dependency and named storage |
| Django Unfold | `0.112.0` | Admin theme, dashboard/sidebar and Unfold-compatible ModelAdmins |
| Leaflet | `1.9.4` via CDN | Route geometry, controls, markers and popups |
| Geoapify tiles | `osm-carto` raster tiles | Admin route-map basemap; API key is passed from settings |
| `requests` | `2.32.3` | External HTTP GET/POST client |
| python-dotenv | `1.1.0` | Loads `.env` in `config/settings.py` |
| pytest / pytest-django | `8.3.5` / `4.11.1` | Test runner and Django database integration |

Django's default cache is `LocMemCache` at `config/settings.py:195-200`. If `REDIS_URL` is non-empty, settings select Django's Redis cache backend, but Compose does not define a Redis container.

## 3. Repository structure

```text
config/
  settings.py              Django settings, database/cache/provider configuration
  urls.py                  /admin/, /api/v1/, and /map/ routing
  apps.py                  custom AdminConfig selecting FuelRouteAdminSite
  site.py                  custom Unfold site and Admin pages/actions
  forms.py                 Admin route input normalization
  dashboard.py             real dashboard statistics
  admin_registry.py        Unfold-compatible User/Group registrations
  tests/test_admin_ui.py   Admin, saved route, map and security tests
api/
  views.py                 health, route planning and map-file views
  serializers.py           API location validation/normalization
  urls.py                  API routes
  route_map.html           standalone Leaflet API demo
fuel_stations/
  models.py                FuelStation entity
  services.py              CSV parsing, grouping, averaging and upsert
  admin.py                 compact Unfold station admin
  management/commands/     import_fuel_stations command
  tests/test_import.py     importer tests
routing/
  services.py              route orchestration
  fuel_optimizer.py        greedy fuel algorithm and Decimal accounting
  route_math.py            haversine/polyline projection math
  station_discovery.py     explicit provider selection
  station_matching.py      station identity matching
  station_projection.py    route-mile projection and deduplication
  clients/                 Nominatim, OSRM, Geoapify, Overpass, HTTP wrapper
  models.py                SavedRoute snapshot model
  admin.py                 SavedRoute list configuration
  migrations/              SavedRoute migration
  tests/                   client, service, matching, projection and optimizer tests
templates/admin/
  index.html               custom dashboard
  route_planner.html       new-route form
  saved_route_detail.html  historical snapshot/recalculation page
  includes/route_result.html shared metrics/table/map rendering
scripts/e2e_live.py        manual live smoke test
Makefile                   Docker Compose developer commands
Dockerfile                 Python image and startup migration command
docker-compose.yml         PostgreSQL/web services and persistent volume
data/fuel-prices.csv       controlled fuel-price source
```

`config.apps.FuelRouteAdminConfig` sets `default_site = "config.site.FuelRouteAdminSite"`. `unfold.apps.BasicAppConfig` is installed before the Django auth/admin configuration path, and `config/admin_registry.py` re-registers `User` and `Group` with Unfold-compatible classes.

## 4. Database design

### `FuelStation`

Defined in `fuel_stations/models.py` and `fuel_stations/migrations/0001_initial.py`:

- `external_id`: unique `CharField(64)`, the OPIS Truckstop ID;
- `name`: `CharField(255)`;
- `address`: optional `CharField(255)`;
- `city`: optional `CharField(128)`;
- `state`: `CharField(2)`, indexed;
- `rack_id`: optional `CharField(64)`;
- `retail_price`: `DecimalField(max_digits=8, decimal_places=4)`;
- nullable six-decimal latitude/longitude DecimalFields;
- created/updated timestamps.

Indexes are `(state, city)` and `retail_price`. `external_id` uniqueness enforces one imported record per OPIS ID.

### `SavedRoute`

Defined in `routing/models.py` and `routing/migrations/0001_savedroute.py`:

- original `origin_input` and `destination_input`;
- optional resolved origin/destination JSON snapshots;
- route GeoJSON JSONField;
- Decimal distance, duration, total cost, gallons and remaining fuel;
- `fuel_stops` JSONField containing complete historical stop data;
- `request_metrics` JSONField;
- status and timestamps;
- nullable self-FK `previous_version` with `SET_NULL`, related name `versions`.

There is intentionally no live `FuelStation` FK for rendering historical results. `SavedRoute.create_from_result()` copies service data into JSON-safe structures. `to_result_dict()` reconstructs the result shape for templates.

The model has indexes on `calculated_at` and `(origin_input, destination_input)` and orders newest first.

### Mermaid ER diagram

```mermaid
erDiagram
    FUEL_STATION {
      bigint id PK
      string external_id UK
      string name
      string city
      string state
      decimal retail_price
      decimal latitude
      decimal longitude
      datetime created_at
      datetime updated_at
    }
    SAVED_ROUTE {
      bigint id PK
      string origin_input
      string destination_input
      json route_geometry
      decimal distance_miles
      decimal duration_seconds
      decimal total_fuel_cost
      decimal total_gallons_purchased
      decimal remaining_gallons
      json fuel_stops
      json request_metrics
      string status
      bigint previous_version_id FK
      datetime calculated_at
    }
    SAVED_ROUTE ||--o{ SAVED_ROUTE : versions
```

`FUEL_STATION` and `SAVED_ROUTE` are intentionally not directly related. A SavedRoute stores a historical price snapshot, not a live station reference.

## 5. CSV import and data normalization

### Verified dataset facts

A direct inspection of `data/fuel-prices.csv` found:

| Metric | Count |
|---|---:|
| CSV rows | 8,151 |
| unique OPIS IDs | 6,738 |
| IDs with duplicate rows | 678 |
| IDs with different prices | 597 |
| IDs with different names but same price | 80 |
| fully identical duplicate IDs | 1 |
| detected address/location conflicts | 0 |

These counts agree with the supplied audit values. The importer itself reports row/group/price aggregation metrics at runtime but does not embed these dataset totals in code.

### Actual implementation

`fuel_stations/services.py:154` reads UTF-8 with BOM tolerance using `csv.DictReader`. `COLUMN_ALIASES` supports common header variants. Required values are OPIS ID, name, state and a parseable retail price. Prices remove `$` and commas before `Decimal` parsing. Coordinates are optional Decimal values.

Valid rows are grouped in a Python dictionary keyed by `external_id` (`_StationGroup`). OPIS ID is used because it is the source's station identifier and the model enforces uniqueness on it. Duplicate rows are observations for one database station rather than separate entities.

For each group, the implementation calculates:

\[
\bar{p} = \frac{\sum_{i=1}^{n} p_i}{n}
\]

using `Decimal` arithmetic in `average_price()`:

```python
sum(values, Decimal("0")) / Decimal(len(values))
```

Only price is aggregated. The last valid row's non-price values win, as explicitly documented in `_StationGroup.add()`. This is a real implementation detail and means duplicate name/address variations are not merged field-by-field.

Invalid rows increment `skipped` and append an error containing the CSV line number. They do not enter a station group. Missing files raise `FileNotFoundError`; the management command converts it to `CommandError`.

The import is idempotent through:

```python
FuelStation.objects.update_or_create(
    external_id=group.external_id,
    defaults=group.defaults(),
)
```

A subsequent import updates the same 6,738 records rather than creating duplicates. `--dry-run` parses/groups and estimates created/updated counts without writes. The `Makefile` additionally skips the command when the database already contains stations unless `FORCE=1` is explicitly supplied.

Averaging valid observations is preferable to arbitrarily taking first/last because it reduces sensitivity to a single stale or anomalous observation and makes the aggregation deterministic. The trade-off is that an average can hide temporal price changes and the non-price “last row wins” rule is order-dependent.

## 6. Route planning architecture

The main path is:

1. `api.views.RoutePlanView.post()` validates the JSON request with `RoutePlanRequestSerializer`.
2. `RoutePlanningService.plan_route_with_fuel()` calls `plan_route()`.
3. `_resolve_location()` either validates coordinates or calls `NominatimClient.geocode_us()`.
4. `OSRMClient.route()` requests full GeoJSON driving geometry and returns distance/duration.
5. `StationFinder.find_fuel_stations_along_route()` invokes the explicitly selected Geoapify Places or Overpass client.
6. `match_discovered_stations()` prefetches local `FuelStation` candidates by state, then requires city and normalized-name similarity.
7. `project_matched_stations_to_route()` uses `RouteGeometry.project()` to calculate route distance, rejects candidates more than one mile from the route, sorts, and deduplicates positions within 0.1 mile while retaining the cheaper station.
8. `optimize_fuel_stops()` receives CSV-derived Decimal prices and calculates purchases.
9. `plan_route_with_fuel()` serializes floats and the complete result shape.
10. The API returns JSON; the Admin either saves a new `SavedRoute` and redirects or renders an error.

```mermaid
sequenceDiagram
    actor Client
    participant API as RoutePlanView
    participant Ser as RequestSerializer
    participant Svc as RoutePlanningService
    participant Geo as NominatimClient
    participant OSRM as OSRMClient
    participant Discover as Geoapify/Overpass
    participant Match as station_matching
    participant Project as station_projection
    participant Opt as fuel_optimizer
    participant DB as FuelStation DB

    Client->>API: POST /api/v1/routes/
    API->>Ser: validate start/finish
    API->>Svc: plan_route_with_fuel()
    Svc->>Geo: geocode text (if needed)
    Svc->>OSRM: route coordinates
    OSRM-->>Svc: GeoJSON, distance, duration
    Svc->>Discover: corridor station discovery
    Discover-->>Svc: discovered station metadata
    Svc->>Match: match candidates
    Match->>DB: state-filtered station reads
    DB-->>Match: CSV-backed stations/prices
    Match-->>Svc: matched/unmatched data
    Svc->>Project: project stations onto polyline
    Project-->>Svc: sorted/deduped RouteStationInput
    Svc->>Opt: optimize_fuel_stops()
    Opt-->>Svc: Decimal FuelPlan
    Svc-->>API: normalized result
    API-->>Client: JSON response
```

## 7. External API integrations

### Nominatim

- Client: `routing/clients/nominatim.py:NominatimClient`.
- Endpoint: `https://nominatim.openstreetmap.org/search`.
- Operation: GET with `q`, `format=jsonv2`, `limit=1`, `countrycodes=us`, `addressdetails=0`.
- Authentication: none in code; a descriptive User-Agent is sent by `HttpClient`.
- Response: first result's `lat`, `lon`, and `display_name`.
- Cache: Django cache key `geocode:us:<sha256-prefix>`, default TTL 3600 seconds.
- Errors: empty/no-shape/missing coordinates become `ExternalAPIError`; HTTP/timeouts are wrapped by `HttpClient`.
- Typical cold-cache route: two calls for two text endpoints; zero for coordinate inputs.

### OSRM

- Client: `routing/clients/osrm.py:OSRMClient`.
- Endpoint: `https://router.project-osrm.org/route/v1/driving/{lon1},{lat1};{lon2},{lat2}`.
- Parameters: full overview, GeoJSON geometry, no alternatives, no steps.
- Authentication: none in code.
- Response: first route's meters, seconds and GeoJSON LineString.
- Distance conversion: meters / `1609.344` to miles.
- Cache: deterministic rounded-coordinate/parameter key, default TTL 3600 seconds.
- Validation: OSRM code must be `Ok`, route and LineString must exist, and geometry must have at least two coordinates.
- Typical cold-cache route: one call.

### Geoapify Places

- Client: `routing/clients/geoapify.py:GeoapifyPlacesClient`.
- Endpoint: `https://api.geoapify.com/v2/places`.
- Authentication: `x-api-key` header from `GEOAPIFY_API_KEY`; the key is not put into the request URL by this client.
- Request: JSON categories (`service.vehicle.fuel` by default), inline GeoJSON LineString polyline filter, metre buffer, limit and offset.
- Response: GeoJSON point features converted to `DiscoveredStation` metadata. Prices are not accepted from this response.
- Long routes: route is split into configured bounded segments, default `GEOAPIFY_ROUTE_SEGMENTS=4`; default result limit is 500 per segment; geometry is bounded by point/byte limits.
- Cache: SHA-256 key over provider and request body, default TTL 900 seconds.
- Deduplication: `place_id` or rounded coordinates across segments.
- Errors: invalid shape, provider error field, missing features and HTTP failures become `ExternalAPIError`.
- Typical cold-cache route with a text origin/destination: two Nominatim + one OSRM + four Geoapify Places requests = seven upstream requests. Coordinate inputs avoid the two geocoding requests.

### Overpass

- Client: `routing/clients/overpass.py:OverpassClient`.
- Endpoint: `https://overpass-api.de/api/interpreter`.
- Authentication: none in code.
- Request: one Overpass QL POST with up to 60 sampled route points and `around` fuel-node/way/relation filters.
- Cache: SHA-256 key over sampled points and radius, default TTL 900 seconds.
- Selection: explicit `STATION_DISCOVERY_PROVIDER=overpass`, or automatic default when no Geoapify key is configured.
- No runtime cascade: a provider failure is surfaced rather than silently issuing another provider request.

### Geoapify map tiles

The authenticated Admin map uses Leaflet 1.9.4 with:

```text
https://maps.geoapify.com/v1/tile/osm-carto/{z}/{x}/{y}.png?apiKey=...
```

The key is read from Django settings and injected through JSON script data. The template redacts no key in the browser—because a browser tile request must receive it—but source files do not contain a literal key. The map uses `maxZoom: 20`, required Geoapify/OpenStreetMap attribution, deferred initialization, `invalidateSize()`, `fitBounds`, route GeoJSON, endpoint markers and fuel-stop popups.

The standalone legacy demo at `api/route_map.html` is separate and currently uses the standard OpenStreetMap tile URL. It is not the authenticated Admin map implementation.

## 8. Fuel optimization algorithm

`routing/fuel_optimizer.py:optimize_fuel_stops()` is a **greedy lookahead algorithm**, not dynamic programming.

Defaults:

- tank capacity: 50 gallons;
- initial fuel: 50 gallons;
- fuel economy: 10 MPG;
- maximum leg/range constraint: 500 miles;
- initial fuel cost is excluded.

The effective full-tank reach is:

\[
R = \min(\text{capacity} \times \text{MPG},\ \text{max\_range})
\]

With defaults, `R = min(50*10, 500) = 500 miles`.

Before optimization, stations outside the route or at the exact start/destination are removed; nearby route positions within 0.1 miles are deduplicated, retaining the cheaper price. The current route position and fuel are tracked in Decimal units.

At the start, the algorithm travels to the cheapest reachable station on a full tank. At a station:

1. Search stations reachable from the current position on a full tank.
2. Find the nearest station whose price is strictly lower than the current price.
3. If found, buy only enough to reach it.
4. Otherwise buy only what is needed to finish when possible; if the destination is beyond a full-tank reach, fill the remaining capacity.
5. Drive to the selected next station, maintaining range and capacity invariants.
6. Stop when the destination is reachable.

Pseudocode:

```text
prepare valid stations, sort by route mile, deduplicate near positions
fuel = initial_gallons
position = 0
current_station = none

while destination is not reachable:
    if at start:
        target = cheapest station reachable on a full tank
        drive to target
        current_station = target
        continue

    cheaper = nearest strictly cheaper station reachable on a full tank
    if cheaper exists:
        gallons = fuel needed to reach cheaper
    else:
        gallons = fuel needed to finish
        if destination is beyond full-tank reach:
            gallons = capacity - fuel

    gallons = ceiling-to-0.001 gallons, bounded by remaining capacity
    cost = round-half-up(gallons * current_price, 0.01)
    record stop

    if destination not reachable:
        choose cheaper if reachable with purchased fuel,
        otherwise cheapest reachable station
        drive there

raise if no reachable next station or final leg is infeasible
```

Accounting uses:

\[
\text{leg fuel} = \frac{\text{next mile} - \text{current mile}}{\text{MPG}}
\]

\[
\text{stop cost} = Q_{0.01}(\text{gallons purchased} \times \text{price per gallon})
\]

where gallons are rounded upward to 0.001 for reachability and money is rounded half-up to cents. The returned total is the sum of the rounded stop costs and rounded gallons.

The tests cover short routes, exact maximum range, cheaper lookahead, necessary expensive stations, multiple stops, equal-price behavior, duplicate positions, infeasibility, invalid prices, capacity and replayed physical/accounting invariants.

Limitations are inherent in the fixed-route model: it does not optimize route choice, traffic, time-dependent prices, station opening hours, fuel type, or vehicle-specific consumption beyond the configured scalar MPG.

## 9. Saved Routes

The Admin `FuelRouteAdminSite.route_planner()` calls the existing planning service and then `SavedRoute.create_from_result()`. On success it redirects to `/admin/saved-routes/<id>/` using PRG, preventing a browser refresh from resubmitting the calculation.

The snapshot stores resolved inputs, GeoJSON, Decimal totals, complete stop JSON and request metrics. `saved_route_detail()` calls `SavedRoute.to_result_dict()` only; it does not instantiate or call `RoutePlanningService`, Nominatim, OSRM, Geoapify Places or Overpass. Its map loads only tile images in the browser and does not make routing/station-discovery calls.

`POST /admin/saved-routes/<id>/recalculate/` normalizes the original input strings, calls the current service, and creates a new row with `previous_version` set to the old row. It therefore uses the current `FuelStation` rows during matching/projection, while the old JSON price snapshot remains unchanged. GET is rejected with 405. Delete is also POST-only and has CSRF protection.

The Admin tests explicitly cover no-service-call detail refresh, historical price preservation after a live station update, new-version creation, updated-price use during recalculation, coordinate reuse, error preservation, POST-only behavior, authentication and CSRF.

## 10. REST API

Routes are declared in `api/urls.py` and included under `/api/v1/` by `config/urls.py`.

### `GET /api/v1/health/`

`HealthCheckView.get()` opens a database cursor. It returns:

```json
{"status": "ok", "database": true}
```

with HTTP 200 when the database is reachable, or:

```json
{"status": "degraded", "database": false}
```

with HTTP 503 after `OperationalError`.

### `POST /api/v1/routes/`

`RoutePlanView.post()` validates with `RoutePlanRequestSerializer` and calls `plan_route_with_fuel()`.

Representative request:

```json
{
  "start": "New York, NY",
  "finish": "Miami, FL"
}
```

Coordinate request:

```json
{
  "start": {"lat": 40.7128, "lon": -74.0060},
  "finish": [25.7617, -80.1918]
}
```

Representative success shape (values illustrative but field names are actual):

```json
{
  "start": {"query": "New York, NY", "latitude": 40.7, "longitude": -74.0, "display_name": "New York, NY"},
  "finish": {"query": "Miami, FL", "latitude": 25.7, "longitude": -80.2, "display_name": "Miami, FL"},
  "route": {
    "distance_miles": 1279.553,
    "duration_seconds": 87062.2,
    "geometry": {"type": "LineString", "coordinates": [[-74.0, 40.7], [-80.2, 25.7]]}
  },
  "fuel": {
    "initial_gallons": 50.0,
    "capacity_gallons": 50.0,
    "mpg": 10.0,
    "total_gallons_purchased": 77.956,
    "total_cost": 233.59,
    "remaining_gallons": 0.001
  },
  "stops": [],
  "request_metrics": {},
  "meta": {"matched_stations_count": 0, "projected_stations_count": 0, "unmatched_stations_count": 0}
}
```

Actual successful results contain the returned stop array when stations are selected.

Error behavior:

| Condition | Status | Error code |
|---|---:|---|
| serializer validation failure | 400 | DRF validation response |
| unsupported/outside-US or other planning input error | 400 | `invalid_request` or `outside_usa` |
| no feasible route/station data | 422 | `route_infeasible` |
| invalid/missing station price | 422 | `invalid_station_data` |
| external provider failure | 502 | `upstream_service_error` |

The API views are explicitly unauthenticated (`authentication_classes=[]`, `permission_classes=[]`). Admin pages use Django Admin authentication and `admin_view`.

## 11. Django Admin

Unfold is configured in `config/settings.py` with FuelRoute branding, light theme, sidebar navigation and dashboard callback.

### Dashboard

`config/dashboard.py` calculates database station count, distinct OPIS IDs and CSV row count. `templates/admin/index.html` renders cards and quick links. No invented charts are used.

### Fuel Stations

`fuel_stations/admin.py:FuelStationAdmin` uses Unfold `ModelAdmin`:

- compact columns: name, OPIS ID, city, state, formatted retail price;
- search over name, external ID, city and state;
- state dropdown, rack text filter and retail-price numeric range filter;
- 50 rows per page;
- ordering by state, city, name;
- edit/detail fieldsets retain coordinates and timestamps.

### Route Planner

`config/site.py` exposes `/admin/route-planner/`. The form is CSRF-protected and supports text/coordinate inputs. Successful plans are saved, not left only in request memory. The shared result template renders summary metrics, stop table, request metrics, GeoJSON, Leaflet map and markers.

### Saved Routes

`routing/admin.py:SavedRouteAdmin` provides a read-only history changelist with search, route link, distance, cost, stop count and calculation date. The custom site provides detail, recalculate and delete routes. All custom routes are wrapped with `admin_view`; mutations are POST-only and CSRF-protected.

## 12. Performance and reliability

Verified mechanisms:

- geocode, OSRM, Overpass and Geoapify results use Django cache with provider-specific TTLs;
- deterministic cache keys use normalized/rounded request inputs or SHA-256 request bodies;
- Geoapify long routes use a bounded segment count rather than one request per station;
- Geoapify and Overpass discovery deduplicate candidates;
- matching prefetches all local candidates once per state and filters city/name in Python;
- projection sorts by route distance and removes near-duplicate positions;
- CSV grouping avoids repeated database writes per source row;
- importer uses `update_or_create` keyed by unique OPIS ID;
- Decimal arithmetic avoids binary floating-point price/accounting errors;
- `HttpClient` applies a 10-second default timeout and 25 seconds for slower Places/Overpass clients;
- HTTP status, timeout, request and JSON-shape failures become `ExternalAPIError`;
- route input has US bounds validation for coordinates and geocoding restricts Nominatim to `countrycodes=us`;
- Compose PostgreSQL has a healthcheck and `web` waits for `service_healthy`;
- PostgreSQL is persisted in named volume `postgres_data`;
- web startup runs migrations before Django development server;
- saved routes eliminate all external route/station calls when reopening history.

Trade-offs:

- LocMemCache is process-local and does not share cache across workers or restarts; Redis support exists but is optional and not composed locally.
- Matching loads state candidates into Python, which is simple and conservative but can become expensive with substantially larger station datasets.
- Geoapify segmentation bounds request volume but can still produce truncated corridor results when a segment reaches its result limit.
- There are timeouts but no general retry/backoff policy in `HttpClient`.
- Coordinate bounds protect intended US use but are coarse geographic validation, not a full place/address policy.
- No application-level rate limiter is implemented for the public route endpoint.

## 13. Testing

The current test run contains **93 tests**, all passing in the inspected environment.

Distribution by test area (based on files and collected test names):

- API: `api/tests/test_health.py`, `api/tests/test_routes.py` — health, valid string/coordinate requests, validation, provider errors, infeasible routes, coordinate bounds and map demo;
- importer: `fuel_stations/tests/test_import.py` — Decimal averages, duplicates, last-row non-price behavior, invalid rows, dry-run, exact-one-per-ID and repeat idempotency;
- routing clients: `routing/tests/test_clients.py` — HTTP/API parsing, cache and provider behavior;
- orchestration: `routing/tests/test_services.py`, `test_service_fuel.py`, `test_phase21.py` — fake geocoder/router/discovery and normalized output;
- matching/projection: `test_matching.py`, `test_projection.py` — normalization, conservative identity matching, route projection, distance rejection and cheaper deduplication;
- optimizer: `test_fuel_optimizer.py` — feasibility, price lookahead, capacity, rounding and invariants;
- Admin: `config/tests/test_admin_ui.py` — authentication, permissions, dashboard, station list, route saving, snapshots, recalculation, map rendering, errors and CSRF.

External HTTP calls are mocked in tests using `unittest.mock.patch` and fake clients. The top-level `conftest.py` sets SQLite for tests, clears Django cache and resets request metrics around each test.

There is a manual live smoke test in `scripts/e2e_live.py`; it is not part of pytest and requires external connectivity/configuration.

## 14. Deployment and developer workflow

Compose defines:

- `db`: PostgreSQL 16 Alpine, environment-derived database credentials, host port 5432, healthcheck, `postgres_data` volume;
- `web`: image built from `Dockerfile`, repository bind mount, host port 8000, PostgreSQL environment pointing to `db`, and `depends_on` health condition.

`Dockerfile` installs `requirements.txt`, copies the repository, exposes 8000, and runs `python manage.py migrate && python manage.py runserver 0.0.0.0:8000`.

`.env.example` documents Django, database, provider, cache and Geoapify settings. `.env` is ignored by Git. The report does not reproduce any environment value or credential.

The Makefile wraps `docker compose`:

- lifecycle: `build`, `up`, `down`, `restart`, `rebuild`, `logs`, `ps`;
- Django: `shell`, `bash`, `migrate`, `makemigrations`, `createsuperuser`, `test`, `check`;
- data: `import-fuel` with an empty-table guard and explicit `FORCE=1` override;
- destructive cleanup: `clean`, which asks for confirmation before `docker compose down -v`.

Normal `down`, restart and rebuild preserve the PostgreSQL named volume. CSV import is separate from web startup and is not repeated automatically.

## 15. Technical decisions and trade-offs

### 1. OPIS ID as the canonical station key

**Problem:** duplicate CSV rows represent observations of a station. **Choice:** unique `FuelStation.external_id` from OPIS Truckstop ID. **Alternative:** one row per observation or fuzzy station identity. **Reason:** source-provided stable identifier and deterministic upsert. **Trade-off:** source identity quality is trusted; conflicting non-price fields need a policy.

### 2. Decimal arithmetic for prices and fuel

**Problem:** floating-point currency/gallon calculations can produce binary rounding artifacts. **Choice:** Decimal in importer and optimizer, with cent/0.001-gallon quantization. **Alternative:** float or integer cents throughout. **Reason:** preserves source precision and explicit business rounding. **Trade-off:** more conversion/serialization code.

### 3. Arithmetic mean for duplicate prices

**Problem:** duplicate observations may disagree. **Choice:** mean of all valid prices. **Alternatives:** first, last, minimum, latest-by-timestamp. **Reason:** no reliable observation timestamp is present and averaging reduces single-observation bias. **Trade-off:** average may not represent the current price.

### 4. CSV-only pricing

**Problem:** discovery providers do not provide trusted project prices. **Choice:** Geoapify/Overpass provide candidate identity/location only; local CSV database supplies price. **Alternative:** accept provider price. **Reason:** consistent source-of-truth and reproducibility. **Trade-off:** discovered stations must be conservatively matched to local records.

### 5. Explicit provider selection

**Problem:** hidden fallback can double requests and obscure failures. **Choice:** configure Geoapify or Overpass explicitly/through default key presence; do not cascade at runtime. **Alternative:** automatic fallback on every failure. **Reason:** predictable request volume and clearer operational errors. **Trade-off:** one provider outage fails the route.

### 6. Bounded Geoapify segmentation

**Problem:** Places responses have a result cap and long routes exceed one corridor response. **Choice:** fixed bounded number of overlapping route segments, default four. **Alternative:** one unbounded request or one request per station/point. **Reason:** controls request count while covering long corridors. **Trade-off:** segment caps can still truncate dense areas.

### 7. Cache external reads by deterministic keys

**Problem:** repeated route calculations cause unnecessary external traffic. **Choice:** Django cache for geocoding, OSRM and station discovery. **Alternative:** no cache or persistent custom cache tables. **Reason:** small implementation and reuse of existing Django infrastructure. **Trade-off:** default LocMemCache is process-local and ephemeral.

### 8. Polyline projection instead of straight-line ordering

**Problem:** a station's Euclidean distance from origin is not its position along a road route. **Choice:** `RouteGeometry.project()` calculates along-route miles and lateral distance. **Alternative:** straight-line sorting or provider ordering. **Reason:** fuel feasibility depends on route travel distance. **Trade-off:** projection is an approximation to the road network and uses the route geometry.

### 9. Greedy full-tank lookahead optimizer

**Problem:** choose fuel quantities and stops at minimum cost on a fixed route. **Choice:** greedy nearest-strictly-cheaper lookahead plus cheapest reachable fallback. **Alternative:** dynamic programming or shortest-path state expansion. **Reason:** fixed-route fuel economics admit an optimal exchange argument and the implementation stays compact. **Trade-off:** optimality does not extend to route choice, time-varying prices or stochastic conditions.

### 10. JSON snapshot SavedRoutes

**Problem:** historical views must not change when live prices update. **Choice:** copy route geometry, totals, stops and metrics into JSON/Decimal fields; link versions separately. **Alternative:** live station relations or recompute on view. **Reason:** immutable historical rendering and zero external requests on reopen. **Trade-off:** duplicated JSON data and no relational query across historical stops.

### 11. Admin-only persistence and recalculation

**Problem:** operators need history without changing the existing API response contract. **Choice:** persistence lives in custom Unfold Admin; REST endpoint remains calculation-only. **Alternative:** change API to create saved records. **Reason:** preserves API behavior and isolates operator workflow. **Trade-off:** API clients cannot create/manage history through REST.

### 12. Confirmation-guarded destructive Make target

**Problem:** developers need volume cleanup but accidental database deletion is dangerous. **Choice:** normal `down` omits `-v`; `clean` requires typing `yes`. **Alternative:** always remove volumes or never provide cleanup. **Reason:** preserves local data by default while retaining explicit recovery tooling. **Trade-off:** automation must handle an interactive confirmation deliberately.

## 16. Known limitations and improvement opportunities

### Verified limitations

- The default external cache is process-local LocMemCache; it is not shared across web workers or durable across restarts.
- Compose does not define a Redis service even though settings support a configured Redis URL.
- `HttpClient` has timeouts but no retry/backoff/circuit-breaker policy.
- The public route endpoint has no authentication, authorization, rate limiting or quota layer.
- External provider selection does not fail over automatically.
- Geoapify corridor results can be incomplete when a segment reaches its configured result limit.
- Candidate matching requires state, city and normalized-name confidence, so stations with incomplete/inconsistent provider metadata are rejected.
- Non-price duplicate CSV fields use last-valid-row-wins, which is order-dependent.
- The optimizer assumes a fixed MPG, fixed tank capacity and deterministic route; it does not model traffic, vehicle type, fuel type, hours or price forecasts.
- The public `api/route_map.html` demo still uses the standard OpenStreetMap tile URL, while the authenticated Admin map uses Geoapify tiles.
- Docker uses Django's development `runserver`; production deployment concerns such as WSGI/ASGI worker management, TLS, static asset serving and secret management are not implemented here.
- `HttpClient` error messages include URLs and truncated response text; operational logging policy should be reviewed before production use.

### Potential improvements

- Add a Redis Compose profile and document shared-cache operation.
- Add retries with bounded exponential backoff for transient upstream failures and provider-specific rate-limit handling.
- Add endpoint throttling/authentication where public deployment requires it.
- Store import provenance/version and an explicit observation timestamp if the source later provides one; then choose a temporal price policy instead of averaging all observations.
- Add a relational SavedRouteStop table only if historical stop analytics/querying becomes important; retain snapshot semantics for rendering.
- Add provider health/circuit-breaker policy with an explicit operator-visible fallback choice.
- Use a production server and separate migration/release process rather than running migrations inside `runserver` startup.
- Add automated browser tests for Leaflet rendering and tile error UX.
- Replace the standalone demo's OSM tile layer or clearly document its separate development-only status.

### Features not currently implemented

- REST endpoints for creating/listing/recalculating/deleting saved routes;
- asynchronous job queue for long route requests;
- live traffic or time-dependent fuel prices;
- route alternatives and multi-objective optimization;
- PDF generation or portfolio export.

## 17. Verification notes

The repository's test suite was run in the existing safe SQLite test configuration during prior project work and contains 93 passing tests. Django system checks and migration checks were also previously clean. This analysis did not alter application code, production data, external provider configuration, `.env`, or credentials.
