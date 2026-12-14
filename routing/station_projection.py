from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .fuel_optimizer import RouteStationInput
from .route_math import RouteGeometry


class StationProjectionError(ValueError):
    pass


@dataclass(frozen=True)
class ProjectedStation:
    station: RouteStationInput
    distance_from_route_miles: float


def project_matched_stations_to_route(
    matched_stations: list[dict[str, Any]],
    route_coordinates_lon_lat: list[list[float]],
    *,
    max_distance_from_route_miles: float = 1.0,
    dedupe_distance_miles: float = 0.1,
) -> list[RouteStationInput]:
    """Project matched OSM+CSV stations onto route and return sorted RouteStationInput list.

    - Uses route polyline projection (along-route distance), not straight-line from start.
    - Rejects stations too far from the route.
    - Preserves station coordinates for map markers (original lat/lon).
    - Sorts by route distance.
    - Deduplicates nearly identical route positions (keeps cheaper).
    """
    if not route_coordinates_lon_lat:
        raise StationProjectionError("Route geometry is required")

    geometry = RouteGeometry(route_coordinates_lon_lat)
    projected: list[RouteStationInput] = []

    for item in matched_stations:
        station = item.get("station") or {}
        osm = item.get("osm") or {}
        lat = _to_float(osm.get("latitude"), field="osm.latitude")
        lon = _to_float(osm.get("longitude"), field="osm.longitude")
        if lat is None or lon is None:
            # Fallback to DB coords only if present
            lat = _to_float(station.get("latitude"), field="station.latitude")
            lon = _to_float(station.get("longitude"), field="station.longitude")
        if lat is None or lon is None:
            continue

        price_raw = station.get("retail_price")
        if price_raw is None or str(price_raw).strip() == "":
            raise StationProjectionError(
                f"Missing fuel price for matched station external_id={station.get('external_id')!r}"
            )
        try:
            price = Decimal(str(price_raw))
        except Exception as exc:
            raise StationProjectionError(f"Invalid fuel price for station {station.get('name')!r}") from exc
        if price <= 0:
            raise StationProjectionError(f"Invalid fuel price for station {station.get('name')!r}: {price}")

        projection = geometry.project(lat, lon)
        if projection.distance_from_route_miles > max_distance_from_route_miles:
            continue

        projected.append(
            RouteStationInput(
                station_id=station.get("id") or station.get("external_id") or f"osm:{osm.get('osm_id')}",
                name=str(station.get("name") or osm.get("name") or "Unknown station"),
                latitude=lat,
                longitude=lon,
                route_distance_miles=projection.route_distance_miles,
                price_per_gallon=price,
                city=str(station.get("city") or ""),
                state=str(station.get("state") or ""),
                external_id=str(station.get("external_id") or ""),
                osm_id=_to_int(osm.get("osm_id")),
            )
        )

    projected.sort(key=lambda s: (s.route_distance_miles, s.price_per_gallon, str(s.station_id)))
    return _dedupe(projected, dedupe_distance_miles=dedupe_distance_miles)


def _dedupe(stations: list[RouteStationInput], *, dedupe_distance_miles: float) -> list[RouteStationInput]:
    if not stations:
        return []
    out: list[RouteStationInput] = []
    for s in stations:
        if not out:
            out.append(s)
            continue
        prev = out[-1]
        if abs(float(s.route_distance_miles) - float(prev.route_distance_miles)) <= dedupe_distance_miles:
            # keep cheaper; if equal keep the first (stable)
            if s.price_per_gallon < prev.price_per_gallon:
                out[-1] = s
            continue
        out.append(s)
    return out


def _to_float(value: Any, *, field: str) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise StationProjectionError(f"Invalid {field}: {value!r}") from exc


def _to_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
