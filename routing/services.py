from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Any

from django.conf import settings

from .clients.http import ExternalAPIError
from .clients.nominatim import GeocodedLocation, NominatimClient
from .clients.osrm import OSRMClient
from .fuel_optimizer import FuelOptimizationError, optimize_fuel_stops
from .station_discovery import StationFinder, build_station_finder
from .station_matching import match_discovered_stations
from .station_projection import StationProjectionError, project_matched_stations_to_route

logger = logging.getLogger(__name__)

# Coarse US bounds (CONUS + Alaska + Hawaii) for practical validation.
_US_BOUNDS = (
    # (min_lat, max_lat, min_lon, max_lon)
    (24.396308, 49.384358, -124.848974, -66.885444),  # CONUS
    (51.214183, 71.365162, -179.148909, -129.974167),  # Alaska
    (18.910361, 28.402123, -178.334698, -154.806773),  # Hawaii
)

LocationInput = str | tuple[float, float] | list[float] | dict[str, Any]


class RoutePlanningError(ValueError):
    """Invalid input or infeasible route/business-rule failure."""


@dataclass(frozen=True)
class RoutePlan:
    start: dict[str, Any]
    finish: dict[str, Any]
    route: dict[str, Any]
    fuel_stations: dict[str, Any]
    request_metrics: dict[str, int]


class RoutePlanningService:
    """Orchestrates geocoding, routing, station discovery and CSV matching."""

    def __init__(
        self,
        *,
        geocoder: NominatimClient | None = None,
        router: OSRMClient | None = None,
        station_finder: StationFinder | None = None,
    ) -> None:
        self.geocoder = geocoder or NominatimClient()
        self.router = router or OSRMClient()
        self.station_finder = station_finder if station_finder is not None else build_station_finder()

    def plan_route(self, start: LocationInput, finish: LocationInput) -> RoutePlan:
        metrics_before = _metrics_snapshot()
        start_loc = self._resolve_location(start, label="start")
        finish_loc = self._resolve_location(finish, label="finish")

        route = self.router.route(
            start_lon=start_loc.longitude,
            start_lat=start_loc.latitude,
            end_lon=finish_loc.longitude,
            end_lat=finish_loc.latitude,
        )

        discovered = self.station_finder.find_fuel_stations_along_route(route.geometry["coordinates"])
        match_result = match_discovered_stations(discovered)

        metrics_after = _metrics_snapshot()
        delta = _metrics_delta(metrics_before, metrics_after)
        logger.info("route plan external request metrics", extra={"metrics": delta})

        return RoutePlan(
            start=asdict(start_loc),
            finish=asdict(finish_loc),
            route={
                "geometry": route.geometry,
                "distance_meters": route.distance_meters,
                "distance_miles": round(route.distance_miles, 3),
                "duration_seconds": route.duration_seconds,
            },
            fuel_stations={
                "discovered_count": len(discovered),
                "matched_count": len(match_result.matched),
                "unmatched_count": len(match_result.unmatched),
                "matched": match_result.matched,
                "unmatched": match_result.unmatched,
            },
            request_metrics=delta,
        )

    def plan_route_with_fuel(
        self,
        start: LocationInput,
        finish: LocationInput,
        *,
        max_range_miles: float = 500,
        mpg: float = 10,
        tank_capacity_gallons: float = 50,
        initial_gallons: float = 50,
        max_station_distance_from_route_miles: float = 1.0,
    ) -> dict[str, Any]:
        """Plan route, match stations, project them onto route, and optimize fuel purchases."""
        plan = self.plan_route(start, finish)

        try:
            projected = project_matched_stations_to_route(
                plan.fuel_stations["matched"],
                plan.route["geometry"]["coordinates"],
                max_distance_from_route_miles=max_station_distance_from_route_miles,
            )
        except StationProjectionError as exc:
            raise RoutePlanningError(str(exc)) from exc

        if not projected and float(plan.route["distance_miles"]) > float(max_range_miles):
            raise RoutePlanningError(
                "No matched fuel stations with valid prices were found along the route; "
                "cannot complete a route longer than the vehicle range."
            )

        try:
            fuel_plan = optimize_fuel_stops(
                projected,
                total_route_miles=plan.route["distance_miles"],
                max_range_miles=max_range_miles,
                mpg=mpg,
                tank_capacity_gallons=tank_capacity_gallons,
                initial_gallons=initial_gallons,
            )
        except FuelOptimizationError as exc:
            raise RoutePlanningError(str(exc)) from exc

        return {
            "start": plan.start,
            "finish": plan.finish,
            "route": {
                "distance_miles": round(float(plan.route["distance_miles"]), 3),
                "duration_seconds": float(plan.route["duration_seconds"]),
                "geometry": plan.route["geometry"],
            },
            "fuel": {
                "initial_gallons": float(fuel_plan.initial_gallons),
                "capacity_gallons": float(fuel_plan.capacity_gallons),
                "mpg": float(fuel_plan.mpg),
                "total_gallons_purchased": float(fuel_plan.total_gallons_purchased),
                "total_cost": float(fuel_plan.total_cost),
                "remaining_gallons": float(fuel_plan.remaining_gallons),
            },
            "stops": [
                {
                    "name": s.name,
                    "latitude": s.latitude,
                    "longitude": s.longitude,
                    "route_distance_miles": round(float(s.route_distance_miles), 3),
                    "price_per_gallon": float(s.price_per_gallon),
                    "gallons_purchased": float(s.gallons_purchased),
                    "cost": float(s.cost),
                    "city": s.city,
                    "state": s.state,
                    "external_id": s.external_id,
                }
                for s in fuel_plan.stops
            ],
            "request_metrics": plan.request_metrics,
            # Useful debug/verification metadata (kept small; not required by schema but harmless)
            "meta": {
                "matched_stations_count": len(plan.fuel_stations["matched"]),
                "projected_stations_count": len(projected),
                "unmatched_stations_count": len(plan.fuel_stations["unmatched"]),
            },
        }

    def _resolve_location(self, value: LocationInput, *, label: str) -> GeocodedLocation:
        coords = _coerce_coordinates(value)
        if coords is not None:
            lat, lon = coords
            validate_us_coordinates(lat, lon, label=label)
            return GeocodedLocation(
                query=f"{lat:.6f},{lon:.6f}",
                latitude=lat,
                longitude=lon,
                display_name=f"{label} coordinates ({lat:.6f}, {lon:.6f})",
            )

        if not isinstance(value, str):
            raise RoutePlanningError(f"{label} must be a location string or coordinates")
        try:
            return self.geocoder.geocode_us(value)
        except ExternalAPIError:
            raise
        except ValueError as exc:
            raise RoutePlanningError(str(exc)) from exc


def _coerce_coordinates(value: Any) -> tuple[float, float] | None:
    """Return (lat, lon) when value is an explicit coordinate input, else None."""
    if isinstance(value, dict):
        lat_keys = ("lat", "latitude")
        lon_keys = ("lon", "lng", "longitude")
        lat = next((value[k] for k in lat_keys if k in value), None)
        lon = next((value[k] for k in lon_keys if k in value), None)
        if lat is None or lon is None:
            return None
        try:
            return float(lat), float(lon)
        except (TypeError, ValueError) as exc:
            raise RoutePlanningError("Coordinates must be numeric") from exc

    if isinstance(value, (tuple, list)) and len(value) == 2:
        # Treat numeric pair as (lat, lon).
        if isinstance(value[0], (int, float)) and isinstance(value[1], (int, float)):
            return float(value[0]), float(value[1])
    return None


def validate_us_coordinates(lat: float, lon: float, *, label: str = "location") -> None:
    if not (-90.0 <= lat <= 90.0):
        raise RoutePlanningError(f"{label} latitude out of range: {lat}")
    if not (-180.0 <= lon <= 180.0):
        raise RoutePlanningError(f"{label} longitude out of range: {lon}")
    if not any(min_lat <= lat <= max_lat and min_lon <= lon <= max_lon for min_lat, max_lat, min_lon, max_lon in _US_BOUNDS):
        raise RoutePlanningError(f"{label} coordinates appear outside supported US bounds: {lat},{lon}")


def get_request_metrics() -> dict[str, int]:
    """Return a copy of process-local external request/cache counters."""
    metrics = getattr(settings, "ROUTING_REQUEST_METRICS", {})
    return {k: int(v) for k, v in metrics.items()}


def reset_request_metrics() -> None:
    """Reset process-local counters (useful in tests/dev)."""
    metrics = getattr(settings, "ROUTING_REQUEST_METRICS", None)
    if isinstance(metrics, dict):
        for key in list(metrics.keys()):
            metrics[key] = 0


def _metrics_snapshot() -> dict[str, int]:
    return get_request_metrics()


def _metrics_delta(before: dict[str, int], after: dict[str, int]) -> dict[str, int]:
    keys = sorted(set(before) | set(after))
    return {k: int(after.get(k, 0)) - int(before.get(k, 0)) for k in keys}
