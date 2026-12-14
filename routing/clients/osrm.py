from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.core.cache import cache

from .http import ExternalAPIError, HttpClient

logger = logging.getLogger(__name__)


METERS_PER_MILE = 1609.344


@dataclass(frozen=True)
class RouteResult:
    geometry: dict[str, Any]  # GeoJSON LineString
    distance_meters: float
    distance_miles: float
    duration_seconds: float


class OSRMClient:
    BASE_URL = "https://router.project-osrm.org/route/v1/driving"

    def __init__(self, http_client: HttpClient | None = None, *, cache_ttl_seconds: int | None = None) -> None:
        self.http = http_client or HttpClient()
        self.cache_ttl_seconds = (
            settings.ROUTE_CACHE_TTL_SECONDS if cache_ttl_seconds is None else cache_ttl_seconds
        )

    def route(self, start_lon: float, start_lat: float, end_lon: float, end_lat: float) -> RouteResult:
        # OSRM expects lon,lat;lon,lat
        coordinates = f"{start_lon},{start_lat};{end_lon},{end_lat}"
        url = f"{self.BASE_URL}/{coordinates}"
        params = {
            "overview": "full",
            "geometries": "geojson",
            "alternatives": "false",
            "steps": "false",
        }
        cache_key = self._cache_key(start_lon, start_lat, end_lon, end_lat, params)
        cached = cache.get(cache_key)
        if isinstance(cached, dict):
            _inc_metric("osrm_cache_hits")
            logger.info("osrm cache hit", extra={"start": [start_lon, start_lat], "end": [end_lon, end_lat]})
            return RouteResult(**cached)

        _inc_metric("osrm_cache_misses")
        _inc_metric("osrm_requests")
        logger.info("osrm request", extra={"start": [start_lon, start_lat], "end": [end_lon, end_lat]})
        payload = self.http.get_json(url, params=params)
        result = self._parse_response(payload)
        cache.set(cache_key, result.__dict__, self.cache_ttl_seconds)
        return result

    def _cache_key(self, start_lon: float, start_lat: float, end_lon: float, end_lat: float, params: dict[str, Any]) -> str:
        # Deterministic key based on rounded coords + routing params.
        parts = [
            f"{start_lon:.6f}",
            f"{start_lat:.6f}",
            f"{end_lon:.6f}",
            f"{end_lat:.6f}",
            "|".join(f"{k}={params[k]}" for k in sorted(params)),
        ]
        return "osrm:route:" + ":".join(parts)

    def _parse_response(self, payload: Any) -> RouteResult:
        if not isinstance(payload, dict):
            raise ExternalAPIError("Invalid OSRM response shape")
        if payload.get("code") != "Ok":
            raise ExternalAPIError(f"OSRM error: {payload.get('code')}: {payload.get('message')}")

        routes = payload.get("routes")
        if not isinstance(routes, list) or not routes:
            raise ExternalAPIError("OSRM response missing routes")

        route = routes[0]
        if not isinstance(route, dict):
            raise ExternalAPIError("Invalid OSRM route entry")

        try:
            distance_meters = float(route["distance"])
            duration_seconds = float(route["duration"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ExternalAPIError("OSRM route missing distance/duration") from exc

        geometry = route.get("geometry")
        if not isinstance(geometry, dict) or geometry.get("type") != "LineString":
            raise ExternalAPIError("OSRM route missing GeoJSON LineString geometry")
        coordinates = geometry.get("coordinates")
        if not isinstance(coordinates, list) or len(coordinates) < 2:
            raise ExternalAPIError("OSRM geometry has insufficient coordinates")

        # Basic coordinate validation
        for point in (coordinates[0], coordinates[-1]):
            if not (isinstance(point, list) and len(point) >= 2):
                raise ExternalAPIError("Invalid coordinate in OSRM geometry")

        return RouteResult(
            geometry={"type": "LineString", "coordinates": coordinates},
            distance_meters=distance_meters,
            distance_miles=distance_meters / METERS_PER_MILE,
            duration_seconds=duration_seconds,
        )


def _inc_metric(name: str) -> None:
    metrics = getattr(settings, "ROUTING_REQUEST_METRICS", None)
    if isinstance(metrics, dict) and name in metrics:
        metrics[name] = int(metrics[name]) + 1
